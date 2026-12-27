"""Full-song audio analysis engine using Librosa, NumPy, SciPy, and FFprobe.

Extracts timestamped musical structure for 100% of the uploaded audio track:
- Exact duration & sample rate
- BPM (tempo), beat grid, and downbeats
- Normalized RMS energy curve & waveform preview envelope
- Structural sections (intro, verse, chorus, bridge, drop, outro)
- Drops & key musical events (peaks, transitions, breakdowns, vocal entries)
- Vocal activity intervals via harmonic-percussive separation + vocal-band ratio
- Estimated musical key & genre feel
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import librosa
import numpy as np
from scipy.ndimage import uniform_filter1d

from zack_video_gen.assembly.ffmpeg_utils import find_ffprobe
from zack_video_gen.database import ProjectDatabase
from zack_video_gen.models import (
    AudioAnalysis,
    MusicalEvent,
    MusicalSection,
    VocalInterval,
)

KEY_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def probe_exact_audio_duration(audio_path: Path) -> Optional[float]:
    """Use ffprobe to read container-accurate duration for MP3/WAV/FLAC/M4A."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            dur = float(data.get("format", {}).get("duration", 0.0))
            if dur > 0:
                return dur
    except Exception:
        pass
    return None


class AudioAnalyzer:
    """Analyzes a full audio track with optional SQLite SHA-256 result caching."""

    def __init__(self, db: Optional[ProjectDatabase] = None, target_sr: int = 22050) -> None:
        self.db = db
        self.target_sr = target_sr

    def analyze(
        self,
        audio_path: str | Path,
        force_reanalyze: bool = False,
        progress_cb: Optional[Callable[[float, str], None]] = None,
    ) -> AudioAnalysis:
        path = Path(audio_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {path}")

        if progress_cb:
            progress_cb(0.05, "Computing audio fingerprint...")

        audio_hash = compute_file_sha256(path)
        if self.db and not force_reanalyze:
            cached = self.db.get_cached_audio_analysis(audio_hash)
            if cached is not None:
                # Update path if moved
                cached.audio_path = str(path)
                if progress_cb:
                    progress_cb(1.0, "Loaded cached audio analysis.")
                return cached

        if progress_cb:
            progress_cb(0.15, "Decoding audio stream...")

        y, sr = librosa.load(str(path), sr=self.target_sr, mono=True)
        if y.size == 0:
            raise ValueError("Uploaded audio file contains no audio samples.")

        librosa_duration = float(len(y)) / float(sr)
        probed_duration = probe_exact_audio_duration(path)
        duration = probed_duration if (probed_duration and abs(probed_duration - librosa_duration) < 2.0) else librosa_duration
        duration = round(max(duration, 0.5), 3)

        hop_length = 512

        if progress_cb:
            progress_cb(0.32, "Detecting BPM, beat grid, and downbeats...")

        onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
        tempo, beat_frames = librosa.beat.beat_track(
            onset_envelope=onset_env,
            sr=sr,
            hop_length=hop_length,
            trim=False,
        )
        if isinstance(tempo, np.ndarray):
            bpm = float(tempo.item()) if tempo.size == 1 else float(tempo[0])
        else:
            bpm = float(tempo)
        if not np.isfinite(bpm) or bpm < 40.0 or bpm > 240.0:
            bpm = 120.0
        bpm = round(bpm, 2)

        beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_length).tolist()
        beat_times = [round(float(t), 3) for t in beat_times if 0.0 <= t <= duration]
        if len(beat_times) < 4:
            beat_interval = 60.0 / bpm
            beat_times = [round(t, 3) for t in np.arange(0.0, duration, beat_interval)]

        downbeats = self._extract_downbeats(beat_times, beat_frames, onset_env)

        if progress_cb:
            progress_cb(0.50, "Computing energy curve and waveform envelope...")

        rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop_length)[0]
        rms_times = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop_length)
        rms_smooth = uniform_filter1d(rms, size=max(5, int(0.4 * sr / hop_length)))
        rms_max = float(np.percentile(rms_smooth, 99)) if rms_smooth.size else 1.0
        rms_norm = np.clip(rms_smooth / max(rms_max, 1e-6), 0.0, 1.0)

        # Sample energy curve at ~2 Hz (0.5s grid) for compact storage & UI rendering
        sample_step = max(0.25, min(0.5, duration / 120.0))
        grid_times = np.arange(0.0, duration + 1e-6, sample_step)
        energy_curve = np.interp(grid_times, rms_times, rms_norm)
        energy_times_list = [round(float(t), 3) for t in grid_times]
        energy_curve_list = [round(float(e), 4) for e in energy_curve]

        waveform_preview = self._build_waveform_preview(y, num_bins=600)

        if progress_cb:
            progress_cb(0.68, "Separating harmonic/percussive layers and detecting vocals & drops...")

        stft_mag = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop_length))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)

        vocal_intervals = self._detect_vocal_intervals(stft_mag, freqs, sr, hop_length, duration)
        drops = self._detect_drops(stft_mag, freqs, rms_norm, rms_times, beat_times, downbeats, duration)

        if progress_cb:
            progress_cb(0.84, "Segmenting song structure (intro, verse, chorus, bridge, outro)...")

        sections = self._segment_structure(
            y=y,
            sr=sr,
            hop_length=hop_length,
            duration=duration,
            rms_norm=rms_norm,
            rms_times=rms_times,
            drops=drops,
            downbeats=downbeats,
        )

        musical_events = self._collect_musical_events(
            sections=sections,
            drops=drops,
            vocal_intervals=vocal_intervals,
            energy_times=energy_times_list,
            energy_curve=energy_curve_list,
        )

        key_signature = self._estimate_key(y, sr, hop_length)
        genre_feel = self._estimate_genre_feel(bpm, stft_mag, freqs, onset_env)

        analysis = AudioAnalysis(
            audio_path=str(path),
            audio_hash=audio_hash,
            duration=duration,
            sample_rate=sr,
            bpm=bpm,
            beats=beat_times,
            downbeats=downbeats,
            sections=sections,
            drops=drops,
            energy_times=energy_times_list,
            energy_curve=energy_curve_list,
            waveform_preview=waveform_preview,
            vocal_intervals=vocal_intervals,
            musical_events=musical_events,
            estimated_genre_feel=genre_feel,
            key_signature=key_signature,
        )

        if self.db:
            self.db.save_audio_analysis(analysis)

        if progress_cb:
            progress_cb(1.0, f"Audio analysis complete: {duration:.1f}s, {bpm:.1f} BPM, {len(sections)} sections.")

        return analysis

    def _extract_downbeats(
        self,
        beat_times: List[float],
        beat_frames: np.ndarray,
        onset_env: np.ndarray,
    ) -> List[float]:
        if len(beat_times) < 4:
            return list(beat_times)
        # Pick phase offset (0..3) with highest mean onset strength
        best_phase = 0
        best_score = -1.0
        if len(beat_frames) >= 4:
            for phase in range(4):
                idxs = beat_frames[phase::4]
                idxs = idxs[idxs < len(onset_env)]
                if idxs.size > 0:
                    score = float(np.mean(onset_env[idxs]))
                    if score > best_score:
                        best_score = score
                        best_phase = phase
        return [beat_times[i] for i in range(best_phase, len(beat_times), 4)]

    def _build_waveform_preview(self, y: np.ndarray, num_bins: int = 600) -> List[float]:
        if y.size == 0:
            return [0.0] * num_bins
        trimmed_len = (len(y) // num_bins) * num_bins
        if trimmed_len < num_bins:
            vals = np.abs(y)
            peak = float(np.max(vals)) or 1.0
            return [round(float(v / peak), 4) for v in vals]
        reshaped = np.abs(y[:trimmed_len]).reshape(num_bins, -1)
        peaks = np.max(reshaped, axis=1)
        max_peak = float(np.max(peaks)) or 1.0
        return [round(float(v / max_peak), 4) for v in peaks]

    def _detect_vocal_intervals(
        self,
        stft_mag: np.ndarray,
        freqs: np.ndarray,
        sr: int,
        hop_length: int,
        duration: float,
    ) -> List[VocalInterval]:
        # Harmonic component isolates vocals/melody from drums
        harm_mag, _ = librosa.decompose.hpss(stft_mag)
        vocal_mask = (freqs >= 280.0) & (freqs <= 3400.0)
        full_energy = np.mean(stft_mag, axis=0) + 1e-8
        vocal_energy = np.mean(harm_mag[vocal_mask, :], axis=0)
        ratio = vocal_energy / full_energy

        # Smooth over ~1.0 second
        win = max(5, int(1.0 * sr / hop_length))
        ratio_smooth = uniform_filter1d(ratio, size=win)
        vocal_level = uniform_filter1d(vocal_energy, size=win)

        level_thresh = float(np.percentile(vocal_level, 45))
        ratio_thresh = float(np.percentile(ratio_smooth, 55))
        active = (vocal_level > max(level_thresh, 1e-4)) & (ratio_smooth > ratio_thresh)

        times = librosa.frames_to_time(np.arange(len(active)), sr=sr, hop_length=hop_length)
        intervals: List[VocalInterval] = []
        in_seg = False
        seg_start = 0.0
        seg_scores: List[float] = []

        for idx, is_active in enumerate(active):
            t = float(times[idx])
            if is_active and not in_seg:
                in_seg = True
                seg_start = t
                seg_scores = [float(ratio_smooth[idx])]
            elif is_active and in_seg:
                seg_scores.append(float(ratio_smooth[idx]))
            elif not is_active and in_seg:
                in_seg = False
                if t - seg_start >= 1.5:
                    conf = float(np.clip(np.mean(seg_scores) / max(ratio_thresh * 1.5, 1e-4), 0.3, 0.99))
                    intervals.append(VocalInterval(round(seg_start, 2), round(min(t, duration), 2), round(conf, 2)))
        if in_seg and duration - seg_start >= 1.5:
            conf = float(np.clip(np.mean(seg_scores) / max(ratio_thresh * 1.5, 1e-4), 0.3, 0.99))
            intervals.append(VocalInterval(round(seg_start, 2), round(duration, 2), round(conf, 2)))

        # Merge intervals separated by < 1.2s
        merged: List[VocalInterval] = []
        for iv in intervals:
            if merged and iv.start_time - merged[-1].end_time < 1.2:
                merged[-1].end_time = iv.end_time
                merged[-1].confidence = round(max(merged[-1].confidence, iv.confidence), 2)
            else:
                merged.append(iv)
        return merged

    def _detect_drops(
        self,
        stft_mag: np.ndarray,
        freqs: np.ndarray,
        rms_norm: np.ndarray,
        rms_times: np.ndarray,
        beat_times: List[float],
        downbeats: List[float],
        duration: float,
    ) -> List[float]:
        if len(rms_times) < 20 or duration < 10.0:
            return []

        bass_mask = (freqs >= 30.0) & (freqs <= 160.0)
        bass_energy = np.mean(stft_mag[bass_mask, :], axis=0)
        bass_max = float(np.percentile(bass_energy, 99)) or 1.0
        bass_norm = np.clip(bass_energy / bass_max, 0.0, 1.0)

        # Combine overall RMS and sub-bass impact
        combined = 0.55 * rms_norm + 0.45 * bass_norm
        frames_per_sec = len(rms_times) / max(duration, 1.0)
        pre_win = max(4, int(2.5 * frames_per_sec))
        post_win = max(4, int(2.0 * frames_per_sec))

        novelty = np.zeros_like(combined)
        for i in range(pre_win, len(combined) - post_win):
            before = float(np.mean(combined[i - pre_win : i]))
            after = float(np.mean(combined[i : i + post_win]))
            # Strong jump into high energy
            if after > 0.55:
                novelty[i] = max(0.0, after - before)

        if float(np.max(novelty)) < 0.14:
            return []

        threshold = max(0.16, float(np.percentile(novelty[novelty > 0], 82)) if np.any(novelty > 0) else 0.25)
        min_gap_sec = max(8.0, duration * 0.12)

        candidate_idxs = np.where(novelty >= threshold)[0]
        # Sort by novelty descending for greedy non-maximum suppression
        ranked = sorted(candidate_idxs, key=lambda idx: float(novelty[idx]), reverse=True)
        drops: List[float] = []
        snap_pool = downbeats if len(downbeats) >= 2 else beat_times

        for idx in ranked:
            t = float(rms_times[idx])
            if t < 4.0 or t > duration - 4.0:
                continue
            if any(abs(t - existing) < min_gap_sec for existing in drops):
                continue
            if snap_pool:
                nearest = min(snap_pool, key=lambda b: abs(b - t))
                if abs(nearest - t) <= 1.2:
                    t = nearest
            drops.append(round(t, 3))
            if len(drops) >= 5:
                break

        return sorted(drops)

    def _segment_structure(
        self,
        y: np.ndarray,
        sr: int,
        hop_length: int,
        duration: float,
        rms_norm: np.ndarray,
        rms_times: np.ndarray,
        drops: List[float],
        downbeats: List[float],
    ) -> List[MusicalSection]:
        # Choose target number of sections based on song duration
        if duration <= 35.0:
            k_sections = 4
        elif duration <= 75.0:
            k_sections = 5
        elif duration <= 140.0:
            k_sections = 6
        else:
            k_sections = min(9, max(6, int(round(duration / 24.0))))

        # Compute chroma + MFCC stack for structural agglomerative segmentation
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop_length)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=12, hop_length=hop_length)
        feats = np.vstack([
            librosa.util.normalize(chroma, axis=1),
            librosa.util.normalize(mfcc, axis=1),
        ])

        try:
            bounds_frames = librosa.segment.agglomerative(feats, k=k_sections)
            bound_times = sorted(set(float(t) for t in librosa.frames_to_time(bounds_frames, sr=sr, hop_length=hop_length)))
        except Exception:
            bound_times = [duration * i / k_sections for i in range(k_sections)]

        # Ensure 0.0 start and duration end, filter out tiny slivers (< 3.5s)
        min_section_len = max(3.5, min(6.0, duration / (k_sections * 2.0)))
        cleaned = [0.0]
        for t in bound_times:
            if t <= 0.5 or t >= duration - min_section_len:
                continue
            # Snap boundary near downbeat if available
            if downbeats:
                nearest_db = min(downbeats, key=lambda db: abs(db - t))
                if abs(nearest_db - t) <= 1.5:
                    t = nearest_db
            if t - cleaned[-1] >= min_section_len and duration - t >= min_section_len:
                cleaned.append(round(t, 3))

        # Inject drop boundaries if not already close to an existing boundary
        for drop_t in drops:
            if all(abs(drop_t - b) > 2.5 for b in cleaned) and drop_t > min_section_len and duration - drop_t > min_section_len:
                cleaned.append(round(drop_t, 3))

        cleaned = sorted(set(cleaned))
        if cleaned[-1] < duration:
            cleaned.append(round(duration, 3))

        # Compute energy statistics for each raw segment
        raw_sections: List[Tuple[float, float, float, float]] = []
        for i in range(len(cleaned) - 1):
            st, et = cleaned[i], cleaned[i + 1]
            mask = (rms_times >= st) & (rms_times <= et)
            seg_e = rms_norm[mask] if np.any(mask) else np.array([0.5])
            avg_e = float(np.mean(seg_e))
            peak_e = float(np.max(seg_e))
            raw_sections.append((st, et, avg_e, peak_e))

        overall_avg = float(np.mean([r[2] for r in raw_sections])) if raw_sections else 0.5
        high_thresh = float(np.percentile([r[2] for r in raw_sections], 68)) if len(raw_sections) >= 3 else overall_avg

        sections: List[MusicalSection] = []
        n_sec = len(raw_sections)
        chorus_seen = 0

        for idx, (st, et, avg_e, peak_e) in enumerate(raw_sections):
            has_drop_start = any(abs(d - st) <= 1.8 for d in drops)

            if idx == 0 and (avg_e <= overall_avg * 1.05 or n_sec >= 3):
                label = "intro"
                mood = "Atmospheric opening & world-building"
            elif idx == n_sec - 1 and (avg_e <= overall_avg * 1.1 or n_sec >= 3):
                label = "outro"
                mood = "Resolving cinematic finale"
            elif has_drop_start:
                label = "drop"
                mood = "Explosive kinetic climax"
                chorus_seen += 1
            elif avg_e >= high_thresh:
                label = "chorus"
                mood = "High-energy anthem centerpiece"
                chorus_seen += 1
            elif idx == n_sec - 2 and chorus_seen >= 1 and avg_e < overall_avg * 0.95:
                label = "bridge"
                mood = "Emotional contrast & tension build"
            elif idx > n_sec // 2 and chorus_seen >= 1 and avg_e < overall_avg * 0.92:
                label = "bridge"
                mood = "Reflective breakdown & buildup"
            else:
                label = "verse"
                mood = "Narrative progression & steady groove"

            sections.append(
                MusicalSection(
                    index=idx,
                    label=label,
                    start_time=round(st, 3),
                    end_time=round(et, 3),
                    avg_energy=round(avg_e, 4),
                    peak_energy=round(peak_e, 4),
                    dominant_mood=mood,
                )
            )

        return sections

    def _collect_musical_events(
        self,
        sections: List[MusicalSection],
        drops: List[float],
        vocal_intervals: List[VocalInterval],
        energy_times: List[float],
        energy_curve: List[float],
    ) -> List[MusicalEvent]:
        events: List[MusicalEvent] = []
        for d in drops:
            events.append(
                MusicalEvent(
                    timestamp=round(d, 2),
                    event_type="drop",
                    intensity=0.95,
                    description="Major beat/bass drop — high-impact visual transition",
                )
            )
        for sec in sections:
            if sec.start_time > 0.1:
                events.append(
                    MusicalEvent(
                        timestamp=round(sec.start_time, 2),
                        event_type="transition",
                        intensity=round(sec.avg_energy, 2),
                        description=f"Section shift into {sec.label.upper()}",
                    )
                )
        for iv in vocal_intervals[:8]:
            events.append(
                MusicalEvent(
                    timestamp=round(iv.start_time, 2),
                    event_type="vocal_entry",
                    intensity=iv.confidence,
                    description="Vocal phrase enters — favor character/subject framing",
                )
            )
        if energy_curve:
            max_idx = int(np.argmax(energy_curve))
            events.append(
                MusicalEvent(
                    timestamp=round(energy_times[max_idx], 2),
                    event_type="peak",
                    intensity=round(energy_curve[max_idx], 2),
                    description="Track peak energy climax",
                )
            )

        events.sort(key=lambda e: e.timestamp)
        return events

    def _estimate_key(self, y: np.ndarray, sr: int, hop_length: int) -> str:
        try:
            chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop_length)
            chroma_mean = np.mean(chroma, axis=1)
            best_score = -1e9
            best_key = "C minor"
            for shift in range(12):
                maj_corr = float(np.corrcoef(chroma_mean, np.roll(MAJOR_PROFILE, shift))[0, 1])
                min_corr = float(np.corrcoef(chroma_mean, np.roll(MINOR_PROFILE, shift))[0, 1])
                if maj_corr > best_score:
                    best_score = maj_corr
                    best_key = f"{KEY_NAMES[shift]} major"
                if min_corr > best_score:
                    best_score = min_corr
                    best_key = f"{KEY_NAMES[shift]} minor"
            return best_key
        except Exception:
            return "C minor"

    def _estimate_genre_feel(
        self,
        bpm: float,
        stft_mag: np.ndarray,
        freqs: np.ndarray,
        onset_env: np.ndarray,
    ) -> str:
        low_energy = float(np.mean(stft_mag[(freqs >= 20) & (freqs <= 160), :]))
        high_energy = float(np.mean(stft_mag[(freqs >= 4000) & (freqs <= 10000), :]))
        bass_ratio = low_energy / max(high_energy, 1e-6)
        percussiveness = float(np.std(onset_env) / max(np.mean(onset_env), 1e-6))

        if 118 <= bpm <= 136 and percussiveness > 0.75:
            return "Electronic / EDM / House"
        if bpm < 102 and bass_ratio > 2.2:
            return "Hip-Hop / Trap / R&B"
        if bpm >= 136:
            return "High-Energy Rock / Drum & Bass"
        if bpm < 95:
            return "Cinematic Ballad / Ambient"
        return "Modern Pop / Indie Electronic"
