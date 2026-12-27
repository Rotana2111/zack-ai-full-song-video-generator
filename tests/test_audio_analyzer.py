"""Tests for full-song Librosa AudioAnalyzer across 30s, 60s, 180s, genres, BPMs, and MP3/WAV."""

from __future__ import annotations

from pathlib import Path

from tests.conftest import synthesize_structured_song
from zack_video_gen.audio.analyzer import AudioAnalyzer


def test_analyze_30s_edm_mp3(isolated_env):
    cfg, db, tmp = isolated_env
    mp3_path = synthesize_structured_song(tmp / "edm_30s.mp3", duration_sec=30.0, bpm=128.0, genre="edm")

    analyzer = AudioAnalyzer(db=db)
    analysis = analyzer.analyze(mp3_path)

    assert abs(analysis.duration - 30.0) <= 0.3
    assert 60.0 <= analysis.bpm <= 190.0
    assert len(analysis.beats) >= 20
    assert len(analysis.downbeats) >= 5
    assert len(analysis.sections) >= 3
    assert analysis.sections[0].start_time == 0.0
    assert abs(analysis.sections[-1].end_time - analysis.duration) <= 0.05
    assert len(analysis.energy_curve) > 20
    assert len(analysis.waveform_preview) >= 100
    assert len(analysis.musical_events) >= 2

    # Second call hits SQLite cache cleanly
    cached = analyzer.analyze(mp3_path)
    assert cached.audio_hash == analysis.audio_hash
    assert cached.bpm == analysis.bpm
    assert len(cached.sections) == len(analysis.sections)


def test_analyze_60s_hiphop_wav(isolated_env):
    cfg, db, tmp = isolated_env
    wav_path = synthesize_structured_song(tmp / "hiphop_60s.wav", duration_sec=60.0, bpm=92.0, genre="hiphop")

    analyzer = AudioAnalyzer(db=db)
    analysis = analyzer.analyze(wav_path)

    assert abs(analysis.duration - 60.0) <= 0.15
    assert 60.0 <= analysis.bpm <= 195.0
    assert len(analysis.beats) >= 40
    assert len(analysis.sections) >= 4
    assert len(analysis.vocal_intervals) >= 1
    assert len(analysis.drops) >= 1
    # Verify contiguous 100% section coverage
    for i in range(len(analysis.sections) - 1):
        assert abs(analysis.sections[i].end_time - analysis.sections[i + 1].start_time) < 0.01


def test_analyze_180s_rock_wav(isolated_env):
    cfg, db, tmp = isolated_env
    wav_path = synthesize_structured_song(tmp / "rock_180s.wav", duration_sec=180.0, bpm=145.0, genre="rock")

    analyzer = AudioAnalyzer(db=db)
    analysis = analyzer.analyze(wav_path)

    assert abs(analysis.duration - 180.0) <= 0.15
    assert len(analysis.beats) >= 150
    assert len(analysis.sections) >= 6
    assert analysis.sections[0].label == "intro"
    assert analysis.sections[-1].label == "outro"
    assert any(s.label in ("chorus", "drop") for s in analysis.sections)
    assert abs(analysis.sections[-1].end_time - analysis.duration) <= 0.05
