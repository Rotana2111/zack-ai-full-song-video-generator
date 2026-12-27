"""FFmpeg/FFprobe discovery, GPU hardware encoder probing, and media inspection."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class MediaProbeInfo:
    valid: bool
    duration: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    video_codec: str = ""
    audio_codec: str = ""
    file_size: int = 0
    error: str = ""


def _candidate_bin_dirs() -> List[Path]:
    dirs: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs.extend([exe_dir, exe_dir / "ffmpeg", exe_dir / "bin"])
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            mp = Path(meipass)
            dirs.extend([mp, mp / "ffmpeg", mp / "bin"])
    root = Path(__file__).resolve().parents[3]
    dirs.extend([root / "bin", root / "ffmpeg", root / "vendor" / "ffmpeg"])
    return dirs


@lru_cache(maxsize=4)
def find_ffmpeg() -> Optional[str]:
    env_path = os.environ.get("FFMPEG_BINARY", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for d in _candidate_bin_dirs():
        candidate = d / exe_name
        if candidate.exists():
            return str(candidate)
    return shutil.which("ffmpeg")


@lru_cache(maxsize=4)
def find_ffprobe() -> Optional[str]:
    env_path = os.environ.get("FFPROBE_BINARY", "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    exe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
    for d in _candidate_bin_dirs():
        candidate = d / exe_name
        if candidate.exists():
            return str(candidate)
    return shutil.which("ffprobe")


@lru_cache(maxsize=2)
def detect_best_h264_encoder(prefer_gpu: bool = True) -> str:
    """Detect working hardware H.264 encoder (NVENC/AMF/QSV) with safe libx264 fallback."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not prefer_gpu:
        return "libx264"

    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        encoders_out = proc.stdout or ""
    except Exception:
        return "libx264"

    for candidate in ("h264_nvenc", "h264_amf", "h264_qsv"):
        if candidate not in encoders_out:
            continue
        # Verify the GPU encoder actually initializes on this machine
        try:
            test_proc = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=256x256:d=0.2:r=24",
                    "-c:v",
                    candidate,
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=12,
                check=False,
            )
            if test_proc.returncode == 0:
                return candidate
        except Exception:
            continue

    return "libx264"


def encoder_quality_args(encoder: str, bitrate: str = "8M") -> List[str]:
    """Return balanced high-quality encoding flags for the chosen H.264 encoder."""
    if encoder == "h264_nvenc":
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-rc",
            "vbr",
            "-cq",
            "20",
            "-b:v",
            bitrate,
            "-maxrate",
            bitrate,
            "-bufsize",
            "16M",
            "-pix_fmt",
            "yuv420p",
        ]
    if encoder == "h264_amf":
        return [
            "-c:v",
            "h264_amf",
            "-quality",
            "balanced",
            "-b:v",
            bitrate,
            "-pix_fmt",
            "yuv420p",
        ]
    if encoder == "h264_qsv":
        return [
            "-c:v",
            "h264_qsv",
            "-preset",
            "medium",
            "-b:v",
            bitrate,
            "-pix_fmt",
            "yuv420p",
        ]
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-b:v",
        bitrate,
        "-maxrate",
        bitrate,
        "-bufsize",
        "16M",
        "-pix_fmt",
        "yuv420p",
    ]


def probe_media(path: str | Path) -> MediaProbeInfo:
    """Inspect any video or audio file via ffprobe."""
    p = Path(path)
    if not p.exists():
        return MediaProbeInfo(valid=False, error=f"File does not exist: {p}")
    size = p.stat().st_size
    if size < 512:
        return MediaProbeInfo(valid=False, file_size=size, error=f"File too small ({size} bytes): {p}")

    ffprobe = find_ffprobe()
    if not ffprobe:
        return MediaProbeInfo(valid=False, file_size=size, error="ffprobe binary not found.")

    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                str(p),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0:
            return MediaProbeInfo(valid=False, file_size=size, error=proc.stderr.strip() or "ffprobe failed")

        data = json.loads(proc.stdout or "{}")
        fmt = data.get("format", {})
        streams = data.get("streams", [])

        duration = float(fmt.get("duration") or 0.0)
        info = MediaProbeInfo(valid=True, duration=duration, file_size=size)

        for stream in streams:
            stype = stream.get("codec_type")
            if stype == "video" and not info.has_video:
                info.has_video = True
                info.width = int(stream.get("width") or 0)
                info.height = int(stream.get("height") or 0)
                info.video_codec = str(stream.get("codec_name") or "")
                fps_raw = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1")
                if "/" in fps_raw:
                    num, den = fps_raw.split("/", 1)
                    try:
                        info.fps = round(float(num) / max(float(den), 1.0), 3)
                    except Exception:
                        info.fps = 0.0
                if info.duration <= 0 and stream.get("duration"):
                    info.duration = float(stream["duration"])
            elif stype == "audio" and not info.has_audio:
                info.has_audio = True
                info.audio_codec = str(stream.get("codec_name") or "")
                if info.duration <= 0 and stream.get("duration"):
                    info.duration = float(stream["duration"])

        if info.duration <= 0:
            info.valid = False
            info.error = "Media has zero duration."
        return info
    except Exception as exc:
        return MediaProbeInfo(valid=False, file_size=size, error=str(exc))


def subprocess_creation_flags() -> int:
    """Prevent console windows from flashing on Windows GUI builds."""
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0
