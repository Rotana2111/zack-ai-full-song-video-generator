"""Tests for FFmpeg assembly, transitions, subtitles, audio-reactive overlay, and exact A/V sync."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from tests.conftest import synthesize_structured_song
from zack_video_gen.assembly.assembler import AssemblyError, VideoAssembler
from zack_video_gen.assembly.ffmpeg_utils import probe_media
from zack_video_gen.audio.analyzer import AudioAnalyzer
from zack_video_gen.models import ExportSettings, JobStatus, SceneJob
from zack_video_gen.providers.base import GenerationRequest
from zack_video_gen.providers.local_demo_provider import LocalDemoProviderAdapter


def test_assembly_transitions_subtitles_audio_reactive_and_exact_sync(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "sync_18s.wav", duration_sec=18.0, bpm=128.0, genre="edm")
    analysis = AudioAnalyzer(db=db).analyze(wav)

    provider = LocalDemoProviderAdapter(prefer_gpu=False)
    jobs = []
    for idx, (st, et, tr) in enumerate([(0.0, 6.0, "fade"), (6.0, 12.0, "cut"), (12.0, 18.0, "dissolve")]):
        clip = tmp / f"clip_{idx}.mp4"
        req = GenerationRequest(
            scene_index=idx,
            prompt=f"Scene {idx + 1}",
            duration=6.0,
            width=426,
            height=240,
            fps=20,
            aspect_ratio="16:9",
            output_path=clip,
            section_label="chorus" if idx == 1 else "verse",
            energy_level=0.8 if idx == 1 else 0.45,
        )
        asyncio.run(provider.generate_scene(req, asyncio.Event()))
        jobs.append(
            SceneJob(
                job_id=f"j{idx}",
                project_id="p_sync",
                scene_index=idx,
                provider_id="local_demo",
                status=JobStatus.COMPLETED,
                prompt=f"Scene {idx + 1}",
                start_time=st,
                end_time=et,
                target_duration=et - st,
                requested_duration=6.0,
                section_label="chorus" if idx == 1 else "verse",
                energy_level=0.8 if idx == 1 else 0.45,
                camera_motion="smooth_tracking_right" if idx == 1 else "slow_dolly_in",
                transition_in=tr,
                output_clip_path=str(clip),
            )
        )

    export_settings = ExportSettings(
        width=426,
        height=240,
        fps=20,
        prefer_gpu=True,
        enable_transitions=True,
        transition_duration=0.35,
        enable_motion_effects=True,
        enable_audio_reactive=True,
        enable_subtitles=True,
        lyrics_text="Neon skyline wakes tonight\nFeel the rhythm burning bright\nDancing till the morning light",
    )

    out_mp4 = tmp / "final_synced.mp4"
    assembler = VideoAssembler()
    res = assembler.assemble(
        jobs=jobs,
        analysis=analysis,
        audio_path=wav,
        export_settings=export_settings,
        work_dir=tmp / "work",
        output_path=out_mp4,
    )

    assert out_mp4.exists()
    info = probe_media(out_mp4)
    assert info.valid is True
    assert info.has_video is True
    assert info.has_audio is True
    assert info.width == 426
    assert info.height == 240
    assert res.sync_delta_seconds <= 0.35
    assert abs(info.duration - 18.0) <= 0.35


def test_assembler_rejects_missing_clip_honestly(isolated_env):
    cfg, db, tmp = isolated_env
    wav = synthesize_structured_song(tmp / "missing_10s.wav", duration_sec=10.0)
    analysis = AudioAnalyzer(db=db).analyze(wav)

    bad_job = SceneJob(
        job_id="bad",
        project_id="p_bad",
        scene_index=0,
        provider_id="local_demo",
        status=JobStatus.COMPLETED,
        output_clip_path=str(tmp / "nonexistent_clip.mp4"),
    )

    assembler = VideoAssembler()
    with pytest.raises(AssemblyError):
        assembler.assemble(
            jobs=[bad_job],
            analysis=analysis,
            audio_path=wav,
            export_settings=ExportSettings(width=320, height=180, fps=15),
            work_dir=tmp / "w",
            output_path=tmp / "out.mp4",
        )
