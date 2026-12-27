"""Tests for API failure handling, retries, quota/billing honesty, cancel/resume, and missing clip protection."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable, Dict, Optional

from tests.conftest import synthesize_structured_song
from zack_video_gen.models import ExportSettings, JobStatus, ProjectStatus, VideoStyleConfig
from zack_video_gen.pipeline.orchestrator import PipelineOrchestrator
from zack_video_gen.providers.base import (
    BillingError,
    GenerationRequest,
    GenerationResult,
    ProviderCapabilities,
    QuotaExceededError,
    RecoverableProviderError,
    VideoProviderAdapter,
)
from zack_video_gen.providers.local_demo_provider import LocalDemoProviderAdapter


class FaultInjectingProvider(VideoProviderAdapter):
    """Wraps LocalDemoProviderAdapter to simulate transient failures, quota/billing errors, and interruptions."""

    def __init__(
        self,
        fail_recoverable_once: Optional[set[int]] = None,
        fail_quota_on: Optional[int] = None,
        fail_billing_on: Optional[int] = None,
        cancel_after_scene: Optional[int] = None,
        cancel_event_ref: Optional[asyncio.Event] = None,
    ) -> None:
        self._inner = LocalDemoProviderAdapter(max_duration=10.0, prefer_gpu=False)
        self.fail_recoverable_once = set(fail_recoverable_once or ())
        self.fail_quota_on = fail_quota_on
        self.fail_billing_on = fail_billing_on
        self.cancel_after_scene = cancel_after_scene
        self.cancel_event_ref = cancel_event_ref
        self.calls_per_scene: Dict[int, int] = {}

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._inner.capabilities

    def is_configured(self) -> bool:
        return True

    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        idx = request.scene_index
        self.calls_per_scene[idx] = self.calls_per_scene.get(idx, 0) + 1

        if idx in self.fail_recoverable_once and self.calls_per_scene[idx] == 1:
            raise RecoverableProviderError(f"Simulated HTTP 503 transient failure on scene {idx + 1}")

        if self.fail_quota_on == idx:
            raise QuotaExceededError("Simulated API quota exhausted (429 RESOURCE_EXHAUSTED)")

        if self.fail_billing_on == idx:
            raise BillingError("Simulated paid credits depleted (402 Payment Required)")

        res = await self._inner.generate_scene(request, cancel_event, status_cb)

        if self.cancel_after_scene == idx and self.cancel_event_ref is not None:
            self.cancel_event_ref.set()

        return res


def test_recoverable_api_failure_retries_and_succeeds(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "retry_test_20s.wav", duration_sec=20.0, bpm=120.0)
    orch = PipelineOrchestrator(cfg, db, base_retry_delay_sec=0.05)

    proj = orch.create_project(
        audio_path=wav,
        provider_id="local_demo",
        style_config=VideoStyleConfig(strict_frame_chaining=True),
        export_settings=ExportSettings(width=320, height=180, fps=15, prefer_gpu=False, enable_audio_reactive=False),
    )

    flaky = FaultInjectingProvider(fail_recoverable_once={1})
    result = asyncio.run(orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=flaky))

    assert result.status == ProjectStatus.COMPLETED
    assert result.final_video_path and Path(result.final_video_path).exists()
    assert flaky.calls_per_scene[1] == 2  # Failed once, retried once, succeeded!
    assert flaky.calls_per_scene[0] == 1


def test_quota_and_billing_errors_reported_honestly_and_preserve_completed_clips(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "quota_test_25s.wav", duration_sec=25.0, bpm=120.0)
    orch = PipelineOrchestrator(cfg, db, base_retry_delay_sec=0.05)

    proj = orch.create_project(
        audio_path=wav,
        provider_id="local_demo",
        style_config=VideoStyleConfig(strict_frame_chaining=True),
        export_settings=ExportSettings(width=320, height=180, fps=15, prefer_gpu=False, enable_audio_reactive=False),
    )

    # Scene 0 succeeds, Scene 1 hits QuotaExceededError
    quota_provider = FaultInjectingProvider(fail_quota_on=1)
    res1 = asyncio.run(orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=quota_provider))

    # Must NEVER claim completion when clips are missing!
    assert res1.status == ProjectStatus.INCOMPLETE
    assert res1.final_video_path is None
    assert "quota" in res1.error_message.lower()

    jobs = db.get_scene_jobs(proj.project_id)
    assert jobs[0].status == JobStatus.COMPLETED
    assert jobs[0].output_clip_path and Path(jobs[0].output_clip_path).exists()
    assert jobs[1].status == JobStatus.FAILED
    assert jobs[1].error_category == "quota"

    # Now simulate billing error on retry -> still honest, still preserves scene 0!
    billing_provider = FaultInjectingProvider(fail_billing_on=1)
    res2 = asyncio.run(
        orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=billing_provider, only_retry_failed=True)
    )
    assert res2.status == ProjectStatus.INCOMPLETE
    assert "billing" in res2.error_message.lower()
    assert billing_provider.calls_per_scene.get(0, 0) == 0  # Scene 0 was NEVER regenerated!


def test_interrupted_generation_resumes_without_regenerating_completed_scenes(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "resume_test_25s.wav", duration_sec=25.0, bpm=120.0)
    orch = PipelineOrchestrator(cfg, db, base_retry_delay_sec=0.05)

    proj = orch.create_project(
        audio_path=wav,
        provider_id="local_demo",
        style_config=VideoStyleConfig(strict_frame_chaining=True),
        export_settings=ExportSettings(width=320, height=180, fps=15, prefer_gpu=False, enable_audio_reactive=False),
    )

    cancel_ev = asyncio.Event()
    p1 = FaultInjectingProvider(cancel_after_scene=0, cancel_event_ref=cancel_ev)
    res_cancel = asyncio.run(orch.run_full_production(proj.project_id, cancel_ev, provider_override=p1))

    assert res_cancel.status == ProjectStatus.CANCELLED
    assert res_cancel.completed_scenes == 1
    assert res_cancel.final_video_path is None

    # Resume with a fresh provider -> scene 0 MUST be skipped (0 calls), scenes 1..2 generated, video assembled!
    p2 = FaultInjectingProvider()
    res_done = asyncio.run(orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=p2))

    assert res_done.status == ProjectStatus.COMPLETED
    assert p2.calls_per_scene.get(0, 0) == 0  # Preserved Scene 0 without regenerating!
    assert p2.calls_per_scene.get(1, 0) == 1
    assert p2.calls_per_scene.get(2, 0) == 1
    assert res_done.final_video_path and Path(res_done.final_video_path).exists()


def test_missing_clip_detected_and_regenerated_automatically(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "missing_clip_20s.wav", duration_sec=20.0, bpm=120.0)
    orch = PipelineOrchestrator(cfg, db, base_retry_delay_sec=0.05)

    proj = orch.create_project(
        audio_path=wav,
        provider_id="local_demo",
        style_config=VideoStyleConfig(strict_frame_chaining=True),
        export_settings=ExportSettings(width=320, height=180, fps=15, prefer_gpu=False, enable_audio_reactive=False),
    )

    p_clean = FaultInjectingProvider()
    res1 = asyncio.run(orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=p_clean))
    assert res1.status == ProjectStatus.COMPLETED

    # Delete scene 1 clip from disk manually to simulate missing clip corruption
    jobs = db.get_scene_jobs(proj.project_id)
    deleted_clip = Path(jobs[1].output_clip_path or "")
    assert deleted_clip.exists()
    deleted_clip.unlink()

    # Assembler MUST refuse to assemble when clip is missing
    try:
        orch.assembler.verify_all_clips(jobs)
        assert False, "Expected AssemblyError for missing clip"
    except Exception as exc:
        assert "missing" in str(exc).lower() or "does not exist" in str(exc).lower()

    # Re-running orchestrator recovers ONLY missing scene 1, preserving scene 0!
    p_recover = FaultInjectingProvider()
    res2 = asyncio.run(orch.run_full_production(proj.project_id, asyncio.Event(), provider_override=p_recover))
    assert res2.status == ProjectStatus.COMPLETED
    assert p_recover.calls_per_scene.get(0, 0) == 0
    assert p_recover.calls_per_scene.get(1, 0) == 1
    assert deleted_clip.exists()
