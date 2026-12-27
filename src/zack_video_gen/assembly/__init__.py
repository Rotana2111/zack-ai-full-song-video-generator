"""FFmpeg utilities, subtitle generation, and automated video assembly."""

from zack_video_gen.assembly.assembler import AssemblyError, AssemblyResult, VideoAssembler
from zack_video_gen.assembly.ffmpeg_utils import (
    MediaProbeInfo,
    detect_best_h264_encoder,
    find_ffmpeg,
    find_ffprobe,
    probe_media,
)
from zack_video_gen.assembly.subtitles import prepare_subtitle_file

__all__ = [
    "AssemblyError",
    "AssemblyResult",
    "MediaProbeInfo",
    "VideoAssembler",
    "detect_best_h264_encoder",
    "find_ffmpeg",
    "find_ffprobe",
    "prepare_subtitle_file",
    "probe_media",
]
