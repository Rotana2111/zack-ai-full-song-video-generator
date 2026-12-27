"""Full end-to-end automated pipeline tests (30s, 60s, 180s) + PySide6 GUI smoke test."""

from __future__ import annotations

import asyncio
import math
import os
from pathlib import Path

from tests.conftest import synthesize_structured_song
from zack_video_gen.assembly.ffmpeg_utils import probe_media
from zack_video_gen.models import ExportSettings, ProjectStatus, VideoStyleConfig
from zack_video_gen.pipeline.orchestrator import PipelineOrchestrator


def _run_e2e_song(isolated_env, filename: str, duration_sec: float, bpm: float, genre: str, width: int = 426, height: int = 240, fps: int = 18):
    cfg, db, tmp = isolated_env
    audio = synthesize_structured_song(tmp / filename, duration_sec=duration_sec, bpm=bpm, genre=genre)
    orch = PipelineOrchestrator(cfg, db, base_retry_delay_sec=0.05)

    project = orch.create_project(
        audio_path=audio,
        provider_id="local_demo",
        style_config=VideoStyleConfig(
            theme_title=f"{genre.upper()} Test Video",
            strict_frame_chaining=True,
        ),
        export_settings=ExportSettings(
            width=width,
            height=height,
            fps=fps,
            prefer_gpu=True,
            enable_transitions=True,
            enable_motion_effects=True,
            enable_audio_reactive=True,
            enable_subtitles=False,
        ),
    )

    stages_seen = set()

    def _on_prog(p):
        stages_seen.add(p.stage.value)

    result = asyncio.run(
        orch.run_full_production(
            project_id=project.project_id,
            cancel_event=asyncio.Event(),
            progress_cb=_on_prog,
        )
    )

    assert result.status == ProjectStatus.COMPLETED, f"Failed: {result.error_message}"
    assert result.final_video_path is not None
    out_path = Path(result.final_video_path)
    assert out_path.exists()

    info = probe_media(out_path)
    assert info.valid is True
    assert info.has_video is True
    assert info.has_audio is True
    assert abs(info.duration - duration_sec) <= 0.45

    jobs = db.get_scene_jobs(project.project_id)
    assert len(jobs) == result.total_scenes
    assert result.completed_scenes == result.total_scenes
    # Verify continuity frame chaining worked across scenes
    if len(jobs) >= 2:
        assert jobs[0].last_frame_path and Path(jobs[0].last_frame_path).exists()
        assert jobs[1].reference_image_path == jobs[0].last_frame_path

    return result, info, jobs


def test_e2e_30s_edm_mp3(isolated_env):
    res, info, jobs = _run_e2e_song(isolated_env, "track_30s.mp3", duration_sec=30.0, bpm=128.0, genre="edm", width=640, height=360, fps=24)
    # MP3 frame padding can make duration 30.024s -> ceil(duration / 10.0) scenes covering 100%
    expected_scenes = math.ceil(jobs[-1].end_time / 10.0)
    assert len(jobs) == expected_scenes
    assert abs(info.duration - jobs[-1].end_time) <= 0.4


def test_e2e_60s_hiphop_wav(isolated_env):
    res, info, jobs = _run_e2e_song(isolated_env, "track_60s.wav", duration_sec=60.0, bpm=92.0, genre="hiphop", width=640, height=360, fps=20)
    assert len(jobs) == 6
    assert abs(info.duration - 60.0) <= 0.4


def test_e2e_180s_full_3min_rock_wav(isolated_env):
    res, info, jobs = _run_e2e_song(isolated_env, "track_180s.wav", duration_sec=180.0, bpm=145.0, genre="rock", width=426, height=240, fps=15)
    assert len(jobs) == 18
    assert abs(info.duration - 180.0) <= 0.45


def test_pyside6_mainwindow_offscreen_smoke(isolated_env):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from zack_video_gen.ui.main_window import MainWindow

    cfg, _, tmp = isolated_env
    app = QApplication.instance() or QApplication([])
    win = MainWindow(config=cfg)
    assert win.nav_list.count() == 9
    assert win.pages.count() == 9

    # Select an audio file and verify UI updates cleanly
    wav = synthesize_structured_song(tmp / "ui_smoke.wav", duration_sec=12.0, bpm=120.0)
    win._on_audio_selected(str(wav))
    assert win.start_full_btn.isEnabled() is True
    assert win.analyze_only_btn.isEnabled() is True

    # Navigate through all 9 sections to ensure zero widget errors
    for idx in range(9):
        win.nav_list.setCurrentRow(idx)
        assert win.pages.currentIndex() == idx

    win.close()
    app.processEvents()
