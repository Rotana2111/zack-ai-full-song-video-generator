"""Full automated end-to-end audio-to-music-video pipeline orchestrator.

Converts ONE uploaded audio file into ONE complete synchronized MP4 video
automatically with zero manual "Next" clicks:
1. Audio Analysis (cached in SQLite by SHA-256)
2. Continuity Bible & 100%-coverage Storyboard Planning (Gemini API + deterministic fallback)
3. Automatic Scene Generation Queue (retries, concurrency limits, frame chaining)
4. Strict Clip Verification (never claims completion if any clip is missing)
5. FFmpeg Beat-Synced Assembly & Original Master Audio Synchronization
"""

from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path
from typing import Callable, List, Optional

from zack_video_gen.assembly.assembler import AssemblyError, VideoAssembler
from zack_video_gen.audio.analyzer import AudioAnalyzer, compute_file_sha256
from zack_video_gen.config import AppConfig
from zack_video_gen.database import ProjectDatabase
from zack_video_gen.models import (
    AudioAnalysis,
    ExportSettings,
    JobStatus,
    PipelineProgress,
    PipelineStage,
    ProjectRecord,
    ProjectStatus,
    SceneJob,
    VideoStyleConfig,
)
from zack_video_gen.planning.continuity import ContinuityEngine
from zack_video_gen.planning.storyboard import StoryboardPlanner
from zack_video_gen.pipeline.queue_manager import SceneQueueManager
from zack_video_gen.providers.base import VideoProviderAdapter
from zack_video_gen.providers.registry import ProviderRegistry


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "music_video"


class PipelineOrchestrator:
    """Drives the complete automated production pipeline and resumable recovery."""

    def __init__(
        self,
        config: AppConfig,
        db: ProjectDatabase,
        registry: Optional[ProviderRegistry] = None,
        base_retry_delay_sec: float = 2.0,
    ) -> None:
        self.config = config
        self.db = db
        self.registry = registry or ProviderRegistry(config)
        self.analyzer = AudioAnalyzer(db=db)
        self.continuity = ContinuityEngine()
        self.queue_manager = SceneQueueManager(
            db=db,
            continuity=self.continuity,
            base_retry_delay_sec=base_retry_delay_sec,
        )
        self.assembler = VideoAssembler()

    def _emit(
        self,
        progress_cb: Optional[Callable[[PipelineProgress], None]],
        project_id: str,
        stage: PipelineStage,
        percent: float,
        message: str,
        current_scene_index: Optional[int] = None,
        is_demo_mode: bool = False,
    ) -> None:
        if not progress_cb:
            return
        counts = self.db.get_job_counts(project_id)
        progress_cb(
            PipelineProgress(
                project_id=project_id,
                stage=stage,
                overall_percent=round(max(0.0, min(100.0, percent)), 1),
                total_scenes=counts["total"],
                completed_scenes=counts["completed"],
                failed_scenes=counts["failed"],
                pending_scenes=counts["pending"] + counts["cancelled"],
                running_scenes=counts["running"],
                message=message,
                current_scene_index=current_scene_index,
                is_demo_mode=is_demo_mode,
            )
        )

    def create_project(
        self,
        audio_path: str | Path,
        provider_id: str,
        style_config: VideoStyleConfig,
        export_settings: ExportSettings,
        project_name: Optional[str] = None,
    ) -> ProjectRecord:
        ap = Path(audio_path).resolve()
        if not ap.exists():
            raise FileNotFoundError(f"Uploaded audio file does not exist: {ap}")

        audio_hash = compute_file_sha256(ap)
        pid = uuid.uuid4().hex[:12]
        name = (project_name or ap.stem).strip() or f"Project_{pid}"

        project = ProjectRecord(
            project_id=pid,
            name=name,
            audio_path=str(ap),
            audio_hash=audio_hash,
            provider_id=provider_id,
            status=ProjectStatus.CREATED,
            style_config=style_config,
            export_settings=export_settings,
        )
        self.db.create_project(project)
        self.config.project_dir(pid)
        self.db.add_log(pid, "INFO", f"Project created for audio '{ap.name}' using provider '{provider_id}'.")
        return project

    async def run_full_production(
        self,
        project_id: str,
        cancel_event: asyncio.Event,
        progress_cb: Optional[Callable[[PipelineProgress], None]] = None,
        provider_override: Optional[VideoProviderAdapter] = None,
        analysis_override: Optional[AudioAnalysis] = None,
        only_retry_failed: bool = False,
    ) -> ProjectRecord:
        """Execute the complete automated pipeline (or resume an existing project cleanly)."""
        project = self.db.get_project(project_id)
        if not project:
            raise ValueError(f"Project not found: {project_id}")

        provider = provider_override or self.registry.create(
            project.provider_id,
            prefer_gpu=project.export_settings.prefer_gpu,
        )
        is_demo = provider.capabilities.is_demo_mode
        project_dir = self.config.project_dir(project_id)

        try:
            # 1. AUDIO ANALYSIS (0% -> 15%)
            project.status = ProjectStatus.ANALYZING
            project.error_message = ""
            self.db.update_project(project)
            self._emit(progress_cb, project_id, PipelineStage.AUDIO_ANALYSIS, 2.0, "Analyzing full audio track...", is_demo_mode=is_demo)

            if analysis_override is not None:
                analysis = analysis_override
                self.db.save_audio_analysis(analysis)
            else:
                def _audio_prog(frac: float, msg: str) -> None:
                    self._emit(progress_cb, project_id, PipelineStage.AUDIO_ANALYSIS, 2.0 + frac * 13.0, msg, is_demo_mode=is_demo)

                analysis = await asyncio.to_thread(
                    self.analyzer.analyze,
                    project.audio_path,
                    False,
                    _audio_prog,
                )

            if cancel_event.is_set():
                return self._mark_cancelled(project, progress_cb, is_demo)

            self.db.add_log(
                project_id,
                "INFO",
                f"Audio analyzed: {analysis.duration:.2f}s, {analysis.bpm:.1f} BPM, "
                f"{len(analysis.sections)} sections, {len(analysis.drops)} drops.",
            )

            # 2. STORYBOARD & CONTINUITY PLAN (15% -> 22%)
            existing_jobs = self.db.get_scene_jobs(project_id)
            if not existing_jobs or project.continuity_bible is None:
                project.status = ProjectStatus.PLANNING
                self.db.update_project(project)
                self._emit(
                    progress_cb,
                    project_id,
                    PipelineStage.STORYBOARDING,
                    16.0,
                    "Building Visual Continuity Bible & 100%-coverage storyboard...",
                    is_demo_mode=is_demo,
                )

                bible = self.continuity.build_continuity_bible(project.style_config, analysis)
                project.continuity_bible = bible

                planner = StoryboardPlanner(gemini_api_key=self.config.get_secret("GEMINI_API_KEY"))

                def _plan_log(msg: str) -> None:
                    self.db.add_log(project_id, "INFO", msg)
                    self._emit(progress_cb, project_id, PipelineStage.STORYBOARDING, 19.0, msg, is_demo_mode=is_demo)

                scene_plans = await asyncio.to_thread(
                    planner.create_storyboard,
                    analysis,
                    project.style_config,
                    bible,
                    provider.capabilities,
                    _plan_log,
                )

                jobs: List[SceneJob] = []
                for sp in scene_plans:
                    full_prompt = self.continuity.build_scene_generation_prompt(sp, bible)
                    jobs.append(
                        SceneJob(
                            job_id=f"{project_id}_s{sp.scene_index:04d}",
                            project_id=project_id,
                            scene_index=sp.scene_index,
                            provider_id=provider.capabilities.provider_id,
                            status=JobStatus.PENDING,
                            prompt=full_prompt,
                            start_time=sp.start_time,
                            end_time=sp.end_time,
                            target_duration=sp.target_duration,
                            requested_duration=sp.requested_provider_duration,
                            section_label=sp.section_label,
                            energy_level=sp.energy_level,
                            camera_motion=sp.camera_motion,
                            transition_in=sp.transition_in,
                            color_accent_hex=sp.color_accent_hex,
                            subtitle_text=sp.subtitle_text,
                        )
                    )

                self.db.upsert_scene_jobs(jobs)
                project.total_scenes = len(jobs)
                self.db.update_project(project)
                self.db.add_log(
                    project_id,
                    "INFO",
                    f"Planned {len(jobs)} scenes covering 100% of {analysis.duration:.2f}s "
                    f"(provider max clip duration: {provider.capabilities.max_duration:.1f}s).",
                )
            else:
                bible = project.continuity_bible
                if only_retry_failed:
                    reset_count = self.db.reset_failed_or_incomplete_jobs(project_id)
                    self.db.add_log(
                        project_id,
                        "INFO",
                        f"Retrying {reset_count} failed/incomplete scenes while preserving completed clips.",
                    )
                else:
                    # Resuming: reset cancelled/running/failed back to pending while keeping completed clips untouched
                    self.db.reset_failed_or_incomplete_jobs(project_id)
                    self.db.add_log(
                        project_id,
                        "INFO",
                        f"Resuming project with {len(existing_jobs)} planned scenes (preserving completed clips).",
                    )
                jobs = self.db.get_scene_jobs(project_id)

            if cancel_event.is_set():
                return self._mark_cancelled(project, progress_cb, is_demo)

            # 3. AUTOMATIC SCENE GENERATION (22% -> 82%)
            project.status = ProjectStatus.GENERATING
            self.db.update_project(project)
            self._emit(
                progress_cb,
                project_id,
                PipelineStage.SCENE_GENERATION,
                22.0,
                f"Starting automated generation of {len(jobs)} scenes...",
                is_demo_mode=is_demo,
            )

            def _on_job_update(job: SceneJob, msg: str) -> None:
                counts = self.db.get_job_counts(project_id)
                total = max(counts["total"], 1)
                pct = 22.0 + 60.0 * (counts["completed"] / total)
                project.completed_scenes = counts["completed"]
                project.failed_scenes = counts["failed"]
                self.db.update_project(project)
                self._emit(
                    progress_cb,
                    project_id,
                    PipelineStage.SCENE_GENERATION,
                    pct,
                    msg,
                    current_scene_index=job.scene_index,
                    is_demo_mode=is_demo,
                )

            summary = await self.queue_manager.execute_queue(
                project_id=project_id,
                jobs=jobs,
                provider=provider,
                analysis=analysis,
                style=project.style_config,
                bible=bible,
                export_settings=project.export_settings,
                project_dir=project_dir,
                cancel_event=cancel_event,
                on_job_update=_on_job_update,
            )

            project.completed_scenes = summary.completed
            project.failed_scenes = summary.failed
            project.total_scenes = summary.total

            if cancel_event.is_set():
                return self._mark_cancelled(project, progress_cb, is_demo)

            # NEVER claim completion if clips are missing or any scene failed!
            if not summary.all_completed:
                if summary.fatal_error:
                    err = (
                        f"Production paused ({summary.fatal_category.upper()}): {summary.fatal_error} "
                        f"({summary.completed}/{summary.total} scenes preserved; resume after resolving.)"
                    )
                else:
                    err = (
                        f"Incomplete scene generation: {summary.completed}/{summary.total} scenes completed, "
                        f"{summary.failed} failed. Completed clips are preserved — click 'Retry Failed' or 'Resume'."
                    )
                project.status = ProjectStatus.INCOMPLETE if summary.completed > 0 else ProjectStatus.FAILED
                project.error_message = err
                self.db.update_project(project)
                self.db.add_log(project_id, "ERROR", err)
                self._emit(progress_cb, project_id, PipelineStage.FAILED, 22.0 + 60.0 * (summary.completed / max(summary.total, 1)), err, is_demo_mode=is_demo)
                return project

            # 4. CLIP VERIFICATION & AUTOMATIC FFMPEG ASSEMBLY (82% -> 100%)
            project.status = ProjectStatus.ASSEMBLING
            self.db.update_project(project)
            self._emit(
                progress_cb,
                project_id,
                PipelineStage.CLIP_VERIFICATION,
                83.0,
                f"All {summary.total} scenes generated. Verifying clips & starting FFmpeg assembly...",
                is_demo_mode=is_demo,
            )

            all_jobs = self.db.get_scene_jobs(project_id)
            out_name = project.export_settings.output_filename.strip()
            if not out_name:
                out_name = f"{_safe_filename(project.name)}_music_video.mp4"
            if not out_name.lower().endswith(".mp4"):
                out_name += ".mp4"
            final_output = project_dir / "exports" / out_name

            def _asm_prog(frac: float, msg: str) -> None:
                self._emit(
                    progress_cb,
                    project_id,
                    PipelineStage.ASSEMBLY,
                    84.0 + frac * 15.0,
                    msg,
                    is_demo_mode=is_demo,
                )

            asm_result = await asyncio.to_thread(
                self.assembler.assemble,
                all_jobs,
                analysis,
                project.audio_path,
                project.export_settings,
                project_dir / "temp",
                final_output,
                _asm_prog,
            )

            project.final_video_path = str(asm_result.output_path)
            project.status = ProjectStatus.COMPLETED
            project.error_message = ""
            self.db.update_project(project)

            mode_tag = " [LOCAL DEMO MODE]" if is_demo else ""
            done_msg = (
                f"Production complete{mode_tag}! Exported {asm_result.output_path.name} "
                f"({asm_result.video_duration:.2f}s, {asm_result.clip_count} scenes, "
                f"sync delta {asm_result.sync_delta_seconds:.3f}s, encoder {asm_result.encoder_used})."
            )
            self.db.add_log(project_id, "INFO", done_msg)
            self._emit(progress_cb, project_id, PipelineStage.COMPLETED, 100.0, done_msg, is_demo_mode=is_demo)
            return project

        except AssemblyError as exc:
            project.status = ProjectStatus.FAILED
            project.error_message = str(exc)
            self.db.update_project(project)
            self.db.add_log(project_id, "ERROR", f"Assembly error: {exc}")
            self._emit(progress_cb, project_id, PipelineStage.FAILED, 85.0, str(exc), is_demo_mode=is_demo)
            return project
        except Exception as exc:
            project.status = ProjectStatus.FAILED
            project.error_message = str(exc)
            self.db.update_project(project)
            self.db.add_log(project_id, "ERROR", f"Pipeline error: {exc}")
            self._emit(progress_cb, project_id, PipelineStage.FAILED, 0.0, f"Pipeline error: {exc}", is_demo_mode=is_demo)
            return project

    def _mark_cancelled(
        self,
        project: ProjectRecord,
        progress_cb: Optional[Callable[[PipelineProgress], None]],
        is_demo: bool,
    ) -> ProjectRecord:
        counts = self.db.get_job_counts(project.project_id)
        project.status = ProjectStatus.CANCELLED
        project.completed_scenes = counts["completed"]
        project.failed_scenes = counts["failed"]
        project.error_message = (
            f"Cancelled by user ({counts['completed']}/{counts['total']} scenes preserved; click Resume anytime)."
        )
        self.db.update_project(project)
        self.db.add_log(project.project_id, "WARNING", project.error_message)
        self._emit(progress_cb, project.project_id, PipelineStage.CANCELLED, 0.0, project.error_message, is_demo_mode=is_demo)
        return project
