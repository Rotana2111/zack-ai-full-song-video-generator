"""Asynchronous scene generation queue with retries, concurrency limits, and resume safety.

Key guarantees:
- Respects provider `max_concurrency` limits
- Automatically runs sequentially when `strict_frame_chaining` is active so Scene N
  receives Scene N-1's OpenCV-extracted final frame
- Preserves already-completed valid clips (never regenerates unnecessarily on resume)
- Detects missing/corrupt clips on disk and regenerates only affected scenes
- Retries ONLY recoverable errors with exponential backoff
- Reports quota, billing, and authentication errors honestly without faking success
- Never claims completion if any scene clip is missing or failed
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from zack_video_gen.assembly.ffmpeg_utils import probe_media
from zack_video_gen.database import ProjectDatabase
from zack_video_gen.models import (
    AudioAnalysis,
    ContinuityBible,
    ExportSettings,
    JobStatus,
    SceneJob,
    VideoStyleConfig,
)
from zack_video_gen.planning.continuity import ContinuityEngine, FrameInspection
from zack_video_gen.providers.base import (
    AuthenticationError,
    BillingError,
    GenerationRequest,
    ProviderError,
    QuotaExceededError,
    RecoverableProviderError,
    VideoProviderAdapter,
)


@dataclass
class QueueRunSummary:
    total: int
    completed: int
    failed: int
    cancelled: int
    all_completed: bool
    fatal_error: str = ""
    fatal_category: str = ""


class SceneQueueManager:
    """Executes scene generation jobs asynchronously with SQLite checkpointing."""

    def __init__(
        self,
        db: ProjectDatabase,
        continuity: ContinuityEngine,
        base_retry_delay_sec: float = 2.0,
    ) -> None:
        self.db = db
        self.continuity = continuity
        self.base_retry_delay_sec = base_retry_delay_sec

    def _is_valid_completed_clip(self, job: SceneJob) -> bool:
        if job.status != JobStatus.COMPLETED or not job.output_clip_path:
            return False
        info = probe_media(job.output_clip_path)
        return bool(info.valid and info.has_video and info.duration >= 0.2)

    async def execute_queue(
        self,
        project_id: str,
        jobs: List[SceneJob],
        provider: VideoProviderAdapter,
        analysis: AudioAnalysis,
        style: VideoStyleConfig,
        bible: ContinuityBible,
        export_settings: ExportSettings,
        project_dir: Path,
        cancel_event: asyncio.Event,
        on_job_update: Optional[Callable[[SceneJob, str], None]] = None,
        only_scene_indices: Optional[List[int]] = None,
    ) -> QueueRunSummary:
        clips_dir = project_dir / "clips"
        frames_dir = project_dir / "frames"
        clips_dir.mkdir(parents=True, exist_ok=True)
        frames_dir.mkdir(parents=True, exist_ok=True)

        ordered = sorted(jobs, key=lambda j: j.scene_index)
        target_set = set(only_scene_indices) if only_scene_indices is not None else None

        # Validate previously completed clips; preserve valid ones, mark missing ones pending
        for job in ordered:
            if target_set is not None and job.scene_index not in target_set:
                continue
            if job.status == JobStatus.COMPLETED:
                if self._is_valid_completed_clip(job):
                    # Ensure thumbnail and last frame exist for continuity
                    if not job.last_frame_path or not Path(job.last_frame_path).exists():
                        _, thumb_p, last_p = self.continuity.inspect_clip_and_extract_frames(
                            job.output_clip_path or "", frames_dir, job.scene_index
                        )
                        if thumb_p:
                            job.thumbnail_path = str(thumb_p)
                        if last_p:
                            job.last_frame_path = str(last_p)
                        self.db.update_scene_job(job)
                    continue
                else:
                    # Clip missing or corrupted on disk -> reset cleanly to pending
                    job.status = JobStatus.PENDING
                    job.output_clip_path = None
                    job.error_message = "Previously completed clip missing on disk; queued for regeneration."
                    self.db.update_scene_job(job)
                    self.db.add_log(
                        project_id,
                        "WARNING",
                        f"Scene {job.scene_index + 1} clip missing on disk; re-queued automatically.",
                    )

        caps = provider.capabilities
        use_chaining = bool(style.strict_frame_chaining and caps.supports_image_to_video and target_set is None)
        effective_concurrency = 1 if use_chaining else max(1, caps.max_concurrency)
        sem = asyncio.Semaphore(effective_concurrency)

        fatal_abort_event = asyncio.Event()
        fatal_info = {"message": "", "category": ""}
        last_metrics_by_scene: dict[int, FrameInspection] = {}

        # Pre-populate reference frame metrics from already completed clips
        for job in ordered:
            if self._is_valid_completed_clip(job) and job.last_frame_path and Path(job.last_frame_path).exists():
                insp, _, _ = self.continuity.inspect_clip_and_extract_frames(
                    job.output_clip_path or "", frames_dir, job.scene_index
                )
                if insp.valid:
                    last_metrics_by_scene[job.scene_index] = insp

        async def _run_one(job: SceneJob) -> None:
            if target_set is not None and job.scene_index not in target_set:
                return
            if self._is_valid_completed_clip(job):
                return
            if cancel_event.is_set() or fatal_abort_event.is_set():
                if job.status in (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RETRYING):
                    job.status = JobStatus.CANCELLED if cancel_event.is_set() else JobStatus.PENDING
                    self.db.update_scene_job(job)
                return

            async with sem:
                if cancel_event.is_set() or fatal_abort_event.is_set():
                    if cancel_event.is_set():
                        job.status = JobStatus.CANCELLED
                        self.db.update_scene_job(job)
                    return

                # Pick continuity reference image: previous scene's last frame (if chaining) else user reference
                ref_img: Optional[Path] = None
                if use_chaining and job.scene_index > 0:
                    prev_job = next((j for j in ordered if j.scene_index == job.scene_index - 1), None)
                    if prev_job and prev_job.last_frame_path and Path(prev_job.last_frame_path).exists():
                        ref_img = Path(prev_job.last_frame_path)
                if ref_img is None and bible.reference_images:
                    cand = Path(bible.reference_images[0])
                    if cand.exists():
                        ref_img = cand

                job.reference_image_path = str(ref_img) if ref_img else None
                out_clip = clips_dir / f"scene_{job.scene_index:04d}.mp4"

                scene_beats = [
                    round(b - job.start_time, 3)
                    for b in analysis.beats
                    if job.start_time <= b <= job.end_time
                ]

                prompt_text = job.prompt
                prev_metrics = last_metrics_by_scene.get(job.scene_index - 1)
                if prev_metrics and prev_metrics.valid and "Continue seamlessly" not in prompt_text:
                    r, g, b = prev_metrics.dominant_rgb
                    prompt_text = (
                        f"{prompt_text} Continue seamlessly from previous shot lighting "
                        f"(brightness {prev_metrics.mean_brightness:.0f}/255, tone rgb({r},{g},{b}))."
                    )

                request = GenerationRequest(
                    scene_index=job.scene_index,
                    prompt=prompt_text,
                    duration=job.requested_duration,
                    width=export_settings.width,
                    height=export_settings.height,
                    fps=export_settings.fps,
                    aspect_ratio=style.aspect_ratio,
                    output_path=out_clip,
                    reference_image_path=ref_img,
                    style_reference_paths=[Path(p) for p in bible.reference_images if Path(p).exists()],
                    section_label=job.section_label,
                    energy_level=job.energy_level,
                    bpm=analysis.bpm,
                    beat_times=scene_beats,
                    camera_motion=job.camera_motion,
                    color_accent_hex=job.color_accent_hex,
                    palette_hex=bible.palette_hex,
                    scene_title=f"Scene {job.scene_index + 1}",
                    demo_watermark=export_settings.demo_watermark,
                )

                max_attempts = max(1, job.max_attempts)
                for attempt in range(1, max_attempts + 1):
                    if cancel_event.is_set() or fatal_abort_event.is_set():
                        if cancel_event.is_set():
                            job.status = JobStatus.CANCELLED
                            self.db.update_scene_job(job)
                        return

                    job.attempts = attempt
                    job.status = JobStatus.RUNNING if attempt == 1 else JobStatus.RETRYING
                    job.error_message = ""
                    job.error_category = ""
                    self.db.update_scene_job(job)
                    if on_job_update:
                        on_job_update(job, f"Generating scene {job.scene_index + 1} (attempt {attempt}/{max_attempts})...")

                    try:
                        def _status_hook(msg: str) -> None:
                            if on_job_update:
                                on_job_update(job, msg)

                        result = await provider.generate_scene(
                            request=request,
                            cancel_event=cancel_event,
                            status_cb=_status_hook,
                        )

                        # Inspect generated clip via OpenCV & FFprobe before marking complete
                        insp, thumb_p, last_p = await asyncio.to_thread(
                            self.continuity.inspect_clip_and_extract_frames,
                            result.clip_path,
                            frames_dir,
                            job.scene_index,
                        )
                        probe = probe_media(result.clip_path)
                        if not insp.valid or not probe.valid or not probe.has_video:
                            raise RecoverableProviderError(
                                f"Generated clip failed integrity check: {insp.error or probe.error}"
                            )

                        job.status = JobStatus.COMPLETED
                        job.remote_job_id = result.remote_job_id
                        job.output_clip_path = str(result.clip_path)
                        job.thumbnail_path = str(thumb_p) if thumb_p else None
                        job.last_frame_path = str(last_p) if last_p else None
                        job.error_message = ""
                        job.error_category = ""
                        self.db.update_scene_job(job)
                        last_metrics_by_scene[job.scene_index] = insp

                        self.db.add_log(
                            project_id,
                            "INFO",
                            f"Scene {job.scene_index + 1}/{len(ordered)} completed ({probe.duration:.2f}s, {probe.width}x{probe.height}).",
                        )
                        if on_job_update:
                            on_job_update(job, f"Scene {job.scene_index + 1} completed.")
                        return

                    except asyncio.CancelledError:
                        job.status = JobStatus.CANCELLED
                        job.error_message = "Cancelled by user."
                        self.db.update_scene_job(job)
                        if on_job_update:
                            on_job_update(job, f"Scene {job.scene_index + 1} cancelled.")
                        return

                    except (QuotaExceededError, BillingError, AuthenticationError) as exc:
                        job.status = JobStatus.FAILED
                        job.error_message = str(exc)
                        job.error_category = exc.category
                        self.db.update_scene_job(job)
                        self.db.add_log(
                            project_id,
                            "ERROR",
                            f"Scene {job.scene_index + 1} halted ({exc.category.upper()}): {exc}",
                        )
                        fatal_info["message"] = str(exc)
                        fatal_info["category"] = exc.category
                        fatal_abort_event.set()
                        if on_job_update:
                            on_job_update(job, f"API {exc.category} error: {exc}")
                        return

                    except RecoverableProviderError as exc:
                        job.error_message = str(exc)
                        job.error_category = "recoverable"
                        if attempt < max_attempts and not cancel_event.is_set():
                            job.status = JobStatus.RETRYING
                            self.db.update_scene_job(job)
                            delay = self.base_retry_delay_sec * (2 ** (attempt - 1))
                            self.db.add_log(
                                project_id,
                                "WARNING",
                                f"Scene {job.scene_index + 1} attempt {attempt} failed (recoverable): {exc}. Retrying in {delay:.1f}s...",
                            )
                            if on_job_update:
                                on_job_update(
                                    job,
                                    f"Scene {job.scene_index + 1} transient error — retrying in {delay:.1f}s...",
                                )
                            try:
                                await asyncio.wait_for(cancel_event.wait(), timeout=delay)
                                job.status = JobStatus.CANCELLED
                                self.db.update_scene_job(job)
                                return
                            except asyncio.TimeoutError:
                                continue
                        else:
                            job.status = JobStatus.FAILED
                            self.db.update_scene_job(job)
                            self.db.add_log(
                                project_id,
                                "ERROR",
                                f"Scene {job.scene_index + 1} failed after {attempt} attempts: {exc}",
                            )
                            if on_job_update:
                                on_job_update(job, f"Scene {job.scene_index + 1} failed: {exc}")
                            return

                    except ProviderError as exc:
                        job.status = JobStatus.FAILED
                        job.error_message = str(exc)
                        job.error_category = exc.category
                        self.db.update_scene_job(job)
                        self.db.add_log(project_id, "ERROR", f"Scene {job.scene_index + 1} failed: {exc}")
                        if on_job_update:
                            on_job_update(job, f"Scene {job.scene_index + 1} failed: {exc}")
                        return

                    except Exception as exc:
                        job.status = JobStatus.FAILED
                        job.error_message = f"Unexpected error: {exc}"
                        job.error_category = "permanent"
                        self.db.update_scene_job(job)
                        self.db.add_log(project_id, "ERROR", f"Scene {job.scene_index + 1} unexpected error: {exc}")
                        if on_job_update:
                            on_job_update(job, f"Scene {job.scene_index + 1} error: {exc}")
                        return

        if use_chaining:
            for job in ordered:
                if cancel_event.is_set() or fatal_abort_event.is_set():
                    break
                await _run_one(job)
        else:
            tasks = [asyncio.create_task(_run_one(job)) for job in ordered]
            await asyncio.gather(*tasks, return_exceptions=False)

        # Final honest count verification against disk
        refreshed = self.db.get_scene_jobs(project_id)
        completed = 0
        failed = 0
        cancelled = 0
        for job in refreshed:
            if job.status == JobStatus.COMPLETED and self._is_valid_completed_clip(job):
                completed += 1
            elif job.status == JobStatus.COMPLETED:
                # Clip disappeared right after generation -> refuse to count as completed
                job.status = JobStatus.FAILED
                job.error_message = "Clip file missing during final verification."
                job.error_category = "missing_clip"
                self.db.update_scene_job(job)
                failed += 1
            elif job.status == JobStatus.FAILED:
                failed += 1
            elif job.status == JobStatus.CANCELLED:
                cancelled += 1

        all_done = (len(refreshed) > 0 and completed == len(refreshed) and failed == 0 and cancelled == 0)
        return QueueRunSummary(
            total=len(refreshed),
            completed=completed,
            failed=failed,
            cancelled=cancelled,
            all_completed=all_done,
            fatal_error=fatal_info["message"],
            fatal_category=fatal_info["category"],
        )
