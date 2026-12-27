"""Shared test fixtures & realistic multi-genre musical track synthesizer (WAV & MP3)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from zack_video_gen.assembly.ffmpeg_utils import find_ffmpeg
from zack_video_gen.config import AppConfig
from zack_video_gen.database import ProjectDatabase


def synthesize_structured_song(
    out_path: Path,
    duration_sec: float,
    bpm: float = 128.0,
    genre: str = "edm",
    sr: int = 22050,
) -> Path:
    """Generate a realistic structured musical track with kick/snare beats, bass drops,
    harmonic chords, vocal-band lead melodies, and distinct intro/verse/drop/chorus/outro dynamics.
    """
    n_samples = int(round(duration_sec * sr))
    t = np.arange(n_samples, dtype=np.float32) / float(sr)
    signal = np.zeros(n_samples, dtype=np.float32)

    beat_sec = 60.0 / bpm
    # Section normalized breakpoints: intro (0-15%), verse (15-40%), buildup (40-48%),
    # drop/chorus (48-75%), bridge (75-86%), outro (86-100%)
    rel = t / max(duration_sec, 1.0)

    # Energy envelope per section
    env = np.full_like(t, 0.45)
    env[rel < 0.15] = 0.22 + 0.15 * (rel[rel < 0.15] / 0.15)  # Intro
    env[(rel >= 0.15) & (rel < 0.40)] = 0.52  # Verse
    env[(rel >= 0.40) & (rel < 0.48)] = 0.30  # Pre-drop dip/tension
    env[(rel >= 0.48) & (rel < 0.75)] = 0.96  # Drop / Chorus high energy
    env[(rel >= 0.75) & (rel < 0.86)] = 0.42  # Bridge
    env[rel >= 0.86] = 0.30 * (1.0 - 0.65 * ((rel[rel >= 0.86] - 0.86) / 0.14))  # Outro

    # Base harmonic pad / chord progression
    base_freq = 110.0 if genre == "rock" else (98.0 if genre == "hiphop" else 130.81)
    chord_idx = ((t / (beat_sec * 4.0)).astype(np.int32)) % 4
    chord_ratios = np.array([1.0, 1.189, 1.335, 1.498], dtype=np.float32)
    root_f = base_freq * chord_ratios[chord_idx]
    phase = np.cumsum(2.0 * np.pi * root_f / sr)
    pad = 0.22 * np.sin(phase) + 0.14 * np.sin(phase * 1.5) + 0.08 * np.sin(phase * 2.0)
    signal += pad * env

    # Vocal-band harmonic melody during verse & chorus (440 Hz - 980 Hz)
    vocal_mask = ((rel >= 0.17) & (rel < 0.38)) | ((rel >= 0.50) & (rel < 0.73))
    mel_note = 440.0 * (1.0 + 0.25 * np.sin(2.0 * np.pi * (t / (beat_sec * 2.0))))
    mel_phase = np.cumsum(2.0 * np.pi * mel_note / sr)
    vocal_synth = (0.20 * np.sin(mel_phase) + 0.12 * np.sin(mel_phase * 2.0)) * vocal_mask.astype(np.float32)
    signal += vocal_synth * (0.65 + 0.35 * env)

    # Punchy kick drum on every beat + sub-bass boost on chorus/drop
    beat_phase = np.mod(t, beat_sec)
    kick_env = np.exp(-beat_phase * 28.0)
    kick_freq = 55.0 + 95.0 * np.exp(-beat_phase * 45.0)
    kick = np.sin(2.0 * np.pi * kick_freq * beat_phase) * kick_env

    # Snare on beats 2 & 4
    bar_beat = np.mod(np.floor(t / beat_sec), 4)
    is_snare = ((bar_beat == 1) | (bar_beat == 3)).astype(np.float32)
    rng = np.random.default_rng(42)
    noise = rng.normal(0.0, 1.0, n_samples).astype(np.float32)
    snare = noise * np.exp(-beat_phase * 32.0) * is_snare * 0.28

    drum_gain = np.where(rel < 0.14, 0.25, np.where((rel >= 0.48) & (rel < 0.75), 0.95, 0.55))
    if genre == "hiphop":
        drum_gain *= 1.1
    elif genre == "rock":
        # Add bright overdriven harmonics
        signal += 0.12 * np.tanh(3.0 * np.sin(phase * 3.0)) * env

    signal += (0.55 * kick + snare) * drum_gain

    # Normalize cleanly to -1 dBFS
    peak = float(np.max(np.abs(signal))) or 1.0
    signal = (signal / peak) * 0.88

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() == ".mp3":
        wav_tmp = out_path.with_suffix(".tmp.wav")
        sf.write(str(wav_tmp), signal, sr, subtype="PCM_16")
        ffmpeg = find_ffmpeg()
        assert ffmpeg, "FFmpeg must be installed to generate MP3 fixture"
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav_tmp), "-b:a", "192k", str(out_path)],
            check=True,
        )
        wav_tmp.unlink(missing_ok=True)
    else:
        sf.write(str(out_path), signal, sr, subtype="PCM_16")

    return out_path


@pytest.fixture
def isolated_env(tmp_path: Path):
    """Return an isolated AppConfig and ProjectDatabase inside tmp_path."""
    cfg = AppConfig(data_dir=tmp_path / "app_data")
    db = ProjectDatabase(cfg.db_path)
    return cfg, db, tmp_path
