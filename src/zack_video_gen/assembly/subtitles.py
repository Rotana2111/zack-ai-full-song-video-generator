"""Subtitle (SRT) generation and Windows-safe FFmpeg filter path escaping."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from zack_video_gen.models import AudioAnalysis, ExportSettings, SceneJob


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    ms_total %= 3_600_000
    minutes = ms_total // 60_000
    ms_total %= 60_000
    secs = ms_total // 1000
    ms = ms_total % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a Windows or POSIX file path for FFmpeg libass/subtitles filter."""
    s = str(path.resolve()).replace("\\", "/")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    return s


def prepare_subtitle_file(
    export_settings: ExportSettings,
    analysis: AudioAnalysis,
    jobs: List[SceneJob],
    out_dir: Path,
) -> Optional[Path]:
    """Return an SRT file path if subtitles are enabled, generating one from lyrics or cues."""
    if not export_settings.enable_subtitles:
        return None

    # 1. Explicit SRT file provided by user
    if export_settings.lyrics_srt_path:
        candidate = Path(export_settings.lyrics_srt_path)
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate

    out_dir.mkdir(parents=True, exist_ok=True)
    srt_path = out_dir / "subtitles.srt"
    entries: List[str] = []

    # 2. Plain lyrics lines provided by user — distributed cleanly across vocal intervals (or full song)
    lines = [ln.strip() for ln in (export_settings.lyrics_text or "").splitlines() if ln.strip()]
    if lines:
        if analysis.vocal_intervals:
            total_vocal_time = sum(max(0.5, iv.end_time - iv.start_time) for iv in analysis.vocal_intervals)
            sec_per_line = total_vocal_time / max(len(lines), 1)
            idx = 0
            for iv in analysis.vocal_intervals:
                t = iv.start_time
                while t < iv.end_time - 0.3 and idx < len(lines):
                    end_t = min(iv.end_time, t + max(1.4, sec_per_line))
                    entries.append(
                        f"{idx + 1}\n{_format_srt_time(t)} --> {_format_srt_time(end_t)}\n{lines[idx]}\n"
                    )
                    t = end_t
                    idx += 1
            # Place any remaining lines near the end
            rem = len(lines) - idx
            if rem > 0:
                start_rem = max(0.0, analysis.duration - rem * 2.5)
                step = (analysis.duration - start_rem) / rem
                while idx < len(lines):
                    st = start_rem + (idx - (len(lines) - rem)) * step
                    et = min(analysis.duration, st + step - 0.1)
                    entries.append(
                        f"{idx + 1}\n{_format_srt_time(st)} --> {_format_srt_time(et)}\n{lines[idx]}\n"
                    )
                    idx += 1
        else:
            step = analysis.duration / len(lines)
            for idx, line in enumerate(lines):
                st = idx * step
                et = min(analysis.duration, (idx + 1) * step - 0.1)
                entries.append(
                    f"{idx + 1}\n{_format_srt_time(st)} --> {_format_srt_time(et)}\n{line}\n"
                )
    else:
        # 3. Fallback: musical section title captions
        for idx, sec in enumerate(analysis.sections):
            st = sec.start_time
            et = min(sec.end_time, st + min(3.2, sec.duration))
            label = f"{sec.label.upper()} — {sec.dominant_mood}"
            entries.append(f"{idx + 1}\n{_format_srt_time(st)} --> {_format_srt_time(et)}\n{label}\n")

    if not entries:
        return None

    srt_path.write_text("\n".join(entries), encoding="utf-8")
    return srt_path
