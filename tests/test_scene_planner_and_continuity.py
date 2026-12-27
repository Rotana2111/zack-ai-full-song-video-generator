"""Tests for 100%-coverage scene planner duration calculation and OpenCV visual continuity."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tests.conftest import synthesize_structured_song
from zack_video_gen.audio.analyzer import AudioAnalyzer
from zack_video_gen.models import AudioAnalysis, MusicalSection, VideoStyleConfig
from zack_video_gen.planning.continuity import ContinuityEngine
from zack_video_gen.planning.storyboard import StoryboardPlanner
from zack_video_gen.providers.base import GenerationRequest, ProviderCapabilities
from zack_video_gen.providers.local_demo_provider import LocalDemoProviderAdapter


def _make_dummy_analysis(duration: float) -> AudioAnalysis:
    return AudioAnalysis(
        audio_path="dummy.wav",
        audio_hash="abc123",
        duration=duration,
        sample_rate=22050,
        bpm=120.0,
        beats=[float(i) * 0.5 for i in range(int(duration * 2))],
        downbeats=[float(i) * 2.0 for i in range(int(duration / 2))],
        sections=[
            MusicalSection(0, "intro", 0.0, duration * 0.15, 0.3, 0.4, "Intro"),
            MusicalSection(1, "verse", duration * 0.15, duration * 0.45, 0.55, 0.7, "Verse"),
            MusicalSection(2, "chorus", duration * 0.45, duration * 0.80, 0.9, 1.0, "Chorus"),
            MusicalSection(3, "outro", duration * 0.80, duration, 0.3, 0.45, "Outro"),
        ],
        drops=[round(duration * 0.45, 2)],
        energy_times=[0.0, duration * 0.5, duration],
        energy_curve=[0.3, 0.9, 0.3],
    )


def test_180s_song_10s_provider_generates_18_scenes_covering_100_percent():
    analysis = _make_dummy_analysis(180.0)
    caps_10s = ProviderCapabilities(
        provider_id="test_10s",
        display_name="Test 10s",
        description="10s max clip provider",
        max_duration=10.0,
        min_duration=5.0,
        supported_durations=[5.0, 10.0],
        max_concurrency=2,
        supports_image_to_video=True,
        supports_reference_images=True,
        requires_api_key=False,
    )
    planner = StoryboardPlanner(gemini_api_key="")
    continuity = ContinuityEngine()
    style = VideoStyleConfig()
    bible = continuity.build_continuity_bible(style, analysis)

    scenes = planner.create_storyboard(analysis, style, bible, caps_10s)
    assert len(scenes) == 18
    assert scenes[0].start_time == 0.0
    assert abs(scenes[-1].end_time - 180.0) < 0.01
    total_target = sum(s.target_duration for s in scenes)
    assert abs(total_target - 180.0) < 0.02
    for s in scenes:
        assert s.target_duration <= 10.0 + 1e-3
        assert s.requested_provider_duration in (5.0, 10.0)


def test_180s_song_8s_veo_provider_generates_23_scenes_covering_100_percent():
    analysis = _make_dummy_analysis(180.0)
    caps_8s = ProviderCapabilities(
        provider_id="google_veo",
        display_name="Google Veo",
        description="8s max clip provider",
        max_duration=8.0,
        min_duration=5.0,
        supported_durations=[5.0, 6.0, 7.0, 8.0],
        max_concurrency=2,
        supports_image_to_video=True,
        supports_reference_images=True,
        requires_api_key=True,
    )
    planner = StoryboardPlanner(gemini_api_key="")
    continuity = ContinuityEngine()
    style = VideoStyleConfig()
    bible = continuity.build_continuity_bible(style, analysis)

    scenes = planner.create_storyboard(analysis, style, bible, caps_8s)
    assert len(scenes) == 23
    assert scenes[0].start_time == 0.0
    assert abs(scenes[-1].end_time - 180.0) < 0.01
    for i in range(len(scenes) - 1):
        assert abs(scenes[i].end_time - scenes[i + 1].start_time) < 0.01
        assert scenes[i].target_duration <= 8.0 + 1e-3


def test_continuity_opencv_frame_extraction(tmp_path: Path):
    provider = LocalDemoProviderAdapter(prefer_gpu=False)
    clip_path = tmp_path / "scene_0.mp4"
    req = GenerationRequest(
        scene_index=0,
        prompt="Neon cyberpunk avenue",
        duration=2.0,
        width=320,
        height=180,
        fps=15,
        aspect_ratio="16:9",
        output_path=clip_path,
        section_label="chorus",
        energy_level=0.85,
        bpm=128.0,
    )
    asyncio.run(provider.generate_scene(req, asyncio.Event()))

    continuity = ContinuityEngine()
    insp, thumb, last_frame = continuity.inspect_clip_and_extract_frames(clip_path, tmp_path / "frames", 0)
    assert insp.valid is True
    assert insp.width == 320
    assert insp.height == 180
    assert insp.frame_count >= 24
    assert insp.is_mostly_blank is False
    assert thumb is not None and thumb.exists()
    assert last_frame is not None and last_frame.exists()
