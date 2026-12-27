"""Automated FFmpeg video assembly, beat synchronization, and master audio muxing.

Features:
- Strictly verifies every scene clip exists and is valid before assembly
- Trims/scales/normalizes all clips to exact target resolution, FPS, and beat-aligned duration
- Applies optional subtle Ken Burns / smooth camera motion effects
- Applies beat-aware crossfade/dissolve transitions (or hard cuts on beat drops) in memory-bounded batches
- Optional audio-reactive waveform overlay driven directly by the original master audio
- Optional SRT subtitle burn-in
- Restores the original uploaded audio as the unmodified master soundtrack covering 100% of duration
- Auto-detects GPU acceleration (NVENC/AMF/QSV) with seamless libx264 fallback
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from zack_video_gen.assembly.ffmpeg_utils import (
    detect_best_h264_encoder,
    encoder_quality_args,
    find_ffmpeg,
    probe_media,
    subprocess_creation_flags,
)
from zack_video_gen.assembly.subtitles import escape_ffmpeg_filter_path, prepare_subtitle_file
from zack_video_gen.models import AudioAnalysis, ExportSettings, SceneJob


class AssemblyError(Exception):
    """Raised when assembly cannot proceed (e.g., missing clips or FFmpeg failure)."""


@dataclass
class AssemblyResult:
    output_path: Path
    video_duration: float
    audio_duration: float
    sync_delta_seconds: float
    encoder_used: str
    clip_count: int


class VideoAssembler:
    """Assembles all verified scene clips with the original master audio into one final MP4."""

    BATCH_SIZE = 6  # Keeps peak FFmpeg filtergraph RAM bounded even for 30+ scene songs

    def _run_ffmpeg(self, cmd: List[str], step_label: str) -> None:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            creationflags=subprocess_creation_flags(),
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise AssemblyError(f"FFmpeg failed during {step_label} (exit {proc.returncode}): {err[-600:]}")

    def verify_all_clips(self, jobs: List[SceneJob]) -> List[SceneJob]:
        """Ensure 100% of scenes have existing, decodable video clips. Never allow missing clips."""
        if not jobs:
            raise AssemblyError("No scenes available to assemble.")

        ordered = sorted(jobs, key=lambda j: j.scene_index)
        missing: List[str] = []
        for job in ordered:
            if not job.output_clip_path:
                missing.append(f"Scene {job.scene_index + 1} (no file path)")
                continue
            info = probe_media(job.output_clip_path)
            if not info.valid or not info.has_video or info.duration < 0.2:
                missing.append(f"Scene {job.scene_index + 1} ({info.error or 'invalid clip'})")

        if missing:
            raise AssemblyError(
                f"Cannot assemble final video: {len(missing)} of {len(ordered)} scenes are missing or invalid: "
                + ", ".join(missing[:8])
                + ("..." if len(missing) > 8 else "")
            )
        return ordered

    def assemble(
        self,
        jobs: List[SceneJob],
        analysis: AudioAnalysis,
        audio_path: str | Path,
        export_settings: ExportSettings,
        work_dir: str | Path,
        output_path: str | Path,
        progress_cb: Optional[Callable[[float, str], None]] = None,
    ) -> AssemblyResult:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise AssemblyError("FFmpeg executable not found. Please install FFmpeg or use the bundled package.")

        ordered_jobs = self.verify_all_clips(jobs)
        audio_p = Path(audio_path).resolve()
        if not audio_p.exists():
            raise AssemblyError(f"Master audio file not found: {audio_p}")

        audio_info = probe_media(audio_p)
        target_audio_duration = audio_info.duration if (audio_info.valid and audio_info.duration > 0) else analysis.duration

        w = max(320, int(export_settings.width))
        h = max(180, int(export_settings.height))
        w -= w % 2
        h -= h % 2
        fps = max(15, int(export_settings.fps))

        temp_dir = Path(work_dir) / "assembly_tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        out_p = Path(output_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)

        encoder = detect_best_h264_encoder(prefer_gpu=export_settings.prefer_gpu)
        if progress_cb:
            progress_cb(0.05, f"Verified all {len(ordered_jobs)} clips. Encoder: {encoder}.")

        # Decide transition overlap durations between consecutive scenes
        n = len(ordered_jobs)
        trans_after: List[float] = [0.0] * n
        if export_settings.enable_transitions and n > 1:
            base_td = max(0.15, min(0.8, float(export_settings.transition_duration)))
            for i in range(n - 1):
                next_job = ordered_jobs[i + 1]
                # Preserve punchy hard cuts on beat drops / explicit cut transitions
                if next_job.transition_in != "cut":
                    safe_td = min(base_td, ordered_jobs[i].target_duration * 0.25, next_job.target_duration * 0.25)
                    if safe_td >= 0.12:
                        trans_after[i] = round(safe_td, 3)

        # Step 1: Normalize each scene clip to exact resolution, FPS, motion, and conformed duration
        norm_paths: List[Path] = []
        norm_durs: List[float] = []

        for idx, job in enumerate(ordered_jobs):
            if progress_cb:
                frac = 0.08 + 0.45 * (idx / max(n, 1))
                progress_cb(frac, f"Conforming scene {idx + 1}/{n} ({job.section_label.upper()})...")

            # Only overlap within the same batch; at batch boundaries use clean cut to avoid drift
            is_batch_end = ((idx + 1) % self.BATCH_SIZE == 0) or (idx == n - 1)
            extra_td = 0.0 if is_batch_end else trans_after[idx]
            if is_batch_end:
                trans_after[idx] = 0.0

            conformed_dur = round(job.target_duration + extra_td, 3)
            src_info = probe_media(job.output_clip_path or "")
            pad_needed = max(0.0, conformed_dur - src_info.duration + 0.15)

            vf_parts: List[str] = []
            if export_settings.enable_motion_effects:
                # Subtle 6% smooth Ken Burns pan/zoom without timestamp jitter
                sw = int(round(w * 1.06))
                sh = int(round(h * 1.06))
                sw += sw % 2
                sh += sh % 2
                if "tracking_left" in job.camera_motion:
                    crop_x = f"(iw-ow)*(1-min(t/{max(conformed_dur, 0.5):.3f},1))"
                    crop_y = "(ih-oh)/2"
                elif "tracking_right" in job.camera_motion:
                    crop_x = f"(iw-ow)*min(t/{max(conformed_dur, 0.5):.3f},1)"
                    crop_y = "(ih-oh)/2"
                elif "crane" in job.camera_motion:
                    crop_x = "(iw-ow)/2"
                    crop_y = f"(ih-oh)*(1-min(t/{max(conformed_dur, 0.5):.3f},1))"
                else:
                    crop_x = f"(iw-ow)/2+(iw-ow)*0.25*sin(t*0.8)"
                    crop_y = f"(ih-oh)/2+(ih-oh)*0.25*cos(t*0.6)"
                vf_parts.append(
                    f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
                    f"crop={w}:{h}:'{crop_x}':'{crop_y}'"
                )
            else:
                vf_parts.append(f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}")

            vf_parts.append(f"fps={fps}")
            vf_parts.append("setsar=1")
            if pad_needed > 0.01:
                vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_needed:.3f}")
            vf_parts.append(f"trim=duration={conformed_dur:.3f}")
            vf_parts.append("setpts=PTS-STARTPTS")
            vf_parts.append("format=yuv420p")

            norm_out = temp_dir / f"norm_{idx:04d}.mp4"
            enc_args = (
                ["-c:v", "h264_nvenc", "-preset", "p3", "-cq", "19", "-pix_fmt", "yuv420p"]
                if encoder == "h264_nvenc"
                else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
            )
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(job.output_clip_path),
                "-an",
                "-vf",
                ",".join(vf_parts),
                *enc_args,
                "-r",
                str(fps),
                str(norm_out),
            ]
            self._run_ffmpeg(cmd, f"normalizing scene {idx + 1}")
            norm_paths.append(norm_out)
            norm_durs.append(conformed_dur)

        # Step 2: Join clips in memory-safe batches (with xfade transitions where configured)
        batch_outputs: List[Path] = []
        total_batches = (n + self.BATCH_SIZE - 1) // self.BATCH_SIZE

        for b_idx in range(total_batches):
            start_i = b_idx * self.BATCH_SIZE
            end_i = min(n, start_i + self.BATCH_SIZE)
            if progress_cb:
                frac = 0.55 + 0.22 * (b_idx / max(total_batches, 1))
                progress_cb(frac, f"Joining scene batch {b_idx + 1}/{total_batches} with beat transitions...")

            batch_paths = norm_paths[start_i:end_i]
            batch_jobs = ordered_jobs[start_i:end_i]
            batch_tds = trans_after[start_i:end_i]
            batch_out = temp_dir / f"batch_{b_idx:03d}.mp4"

            if len(batch_paths) == 1:
                batch_outputs.append(batch_paths[0])
                continue

            has_any_xfade = any(td > 0.0 for td in batch_tds[:-1])
            if not has_any_xfade:
                list_file = temp_dir / f"batch_{b_idx:03d}.txt"
                list_file.write_text(
                    "\n".join(f"file '{p.resolve().as_posix()}'" for p in batch_paths),
                    encoding="utf-8",
                )
                self._run_ffmpeg(
                    [
                        ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(list_file),
                        "-c",
                        "copy",
                        str(batch_out),
                    ],
                    f"concatenating batch {b_idx + 1}",
                )
                batch_outputs.append(batch_out)
            else:
                # Build exact xfade chain for this small batch
                cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
                for bp in batch_paths:
                    cmd.extend(["-i", str(bp)])

                filter_lines: List[str] = []
                for k in range(len(batch_paths)):
                    # Put settb=AVTB AFTER fps so every input enters concat/xfade with identical timebase
                    filter_lines.append(f"[{k}:v]fps={fps},setsar=1,format=yuv420p,settb=AVTB[v{k}]")

                prev_label = "v0"
                # Track exact accumulated timeline duration
                accum = batch_jobs[0].target_duration + batch_tds[0]
                for k in range(1, len(batch_paths)):
                    td = batch_tds[k - 1]
                    next_label = f"v{k}"
                    is_last = k == len(batch_paths) - 1
                    out_label = "vout" if is_last else f"xf{k}"

                    if td > 0.0:
                        offset = max(0.0, round(accum - td, 3))
                        xf_name = "fade" if batch_jobs[k].transition_in == "fade" else "dissolve"
                        filter_lines.append(
                            f"[{prev_label}][{next_label}]xfade=transition={xf_name}:duration={td:.3f}:offset={offset:.3f},"
                            f"fps={fps},setsar=1,format=yuv420p,settb=AVTB[{out_label}]"
                        )
                        accum = offset + batch_jobs[k].target_duration + batch_tds[k]
                    else:
                        filter_lines.append(
                            f"[{prev_label}][{next_label}]concat=n=2:v=1:a=0,"
                            f"fps={fps},setsar=1,format=yuv420p,settb=AVTB[{out_label}]"
                        )
                        accum += batch_jobs[k].target_duration + batch_tds[k]
                    prev_label = out_label

                enc_args = (
                    ["-c:v", "h264_nvenc", "-preset", "p3", "-cq", "19", "-pix_fmt", "yuv420p"]
                    if encoder == "h264_nvenc"
                    else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
                )
                cmd.extend(
                    [
                        "-filter_complex",
                        ";".join(filter_lines),
                        "-map",
                        "[vout]",
                        *enc_args,
                        str(batch_out),
                    ]
                )
                self._run_ffmpeg(cmd, f"applying transitions to batch {b_idx + 1}")
                batch_outputs.append(batch_out)

        # Step 3: Concatenate all batches into one continuous silent video timeline
        joined_video = temp_dir / "joined_video.mp4"
        if len(batch_outputs) == 1:
            joined_video = batch_outputs[0]
        else:
            concat_txt = temp_dir / "batches_concat.txt"
            concat_txt.write_text(
                "\n".join(f"file '{p.resolve().as_posix()}'" for p in batch_outputs),
                encoding="utf-8",
            )
            self._run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_txt),
                    "-c",
                    "copy",
                    str(joined_video),
                ],
                "concatenating all scene batches",
            )

        # Step 4: Final mastering pass — audio-reactive overlay, subtitles, exact sync, original audio muxing
        if progress_cb:
            progress_cb(0.80, "Mastering final MP4 with original soundtrack & overlays...")

        joined_info = probe_media(joined_video)
        extra_pad = max(0.0, target_audio_duration - joined_info.duration + 0.2)

        subtitle_path = prepare_subtitle_file(export_settings, analysis, ordered_jobs, temp_dir)

        filter_chains: List[str] = []
        base_v = ["setpts=PTS-STARTPTS", f"fps={fps}"]
        if extra_pad > 0.02:
            base_v.append(f"tpad=stop_mode=clone:stop_duration={extra_pad:.3f}")
        base_v.append(f"trim=duration={target_audio_duration:.3f}")
        base_v.append("format=yuv420p")
        filter_chains.append(f"[0:v]{','.join(base_v)}[vbase]")

        current_v = "vbase"
        if export_settings.enable_audio_reactive:
            wave_h = max(48, int(h * 0.095))
            wave_y = h - wave_h - max(10, int(h * 0.015))
            filter_chains.append(
                f"[1:a]showwaves=s={w}x{wave_h}:mode=cline:rate={fps}:colors=0x00D4FF@0.72|0xFF2A85@0.58,"
                f"format=rgba[waves]"
            )
            filter_chains.append(f"[{current_v}][waves]overlay=0:{wave_y}:shortest=1[vreact]")
            current_v = "vreact"

        if subtitle_path is not None:
            escaped = escape_ffmpeg_filter_path(subtitle_path)
            style_str = "FontName=Arial,FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Shadow=1,MarginV=36"
            filter_chains.append(f"[{current_v}]subtitles='{escaped}':force_style='{style_str}'[vsub]")
            current_v = "vsub"

        filter_chains.append(f"[{current_v}]format=yuv420p[vfinal]")

        # Preserve original audio untouched when already AAC in MP4-friendly container; otherwise high-bitrate 320k AAC
        audio_ext = audio_p.suffix.lower()
        if audio_ext in (".m4a", ".aac") and audio_info.audio_codec == "aac":
            audio_args = ["-c:a", "copy"]
        else:
            audio_args = ["-c:a", "aac", "-b:a", export_settings.audio_bitrate]

        final_enc_args = encoder_quality_args(encoder, bitrate=export_settings.video_bitrate)

        master_cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(joined_video),
            "-i",
            str(audio_p),
            "-filter_complex",
            ";".join(filter_chains),
            "-map",
            "[vfinal]",
            "-map",
            "1:a:0",
            *final_enc_args,
            *audio_args,
            "-t",
            f"{target_audio_duration:.3f}",
            "-movflags",
            "+faststart",
            str(out_p),
        ]

        try:
            self._run_ffmpeg(master_cmd, "mastering final video")
        except AssemblyError:
            if encoder != "libx264":
                # Automatic clean fallback to CPU libx264 if GPU fails at runtime
                encoder = "libx264"
                fallback_enc = encoder_quality_args("libx264", bitrate=export_settings.video_bitrate)
                master_cmd = [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(joined_video),
                    "-i",
                    str(audio_p),
                    "-filter_complex",
                    ";".join(filter_chains),
                    "-map",
                    "[vfinal]",
                    "-map",
                    "1:a:0",
                    *fallback_enc,
                    *audio_args,
                    "-t",
                    f"{target_audio_duration:.3f}",
                    "-movflags",
                    "+faststart",
                    str(out_p),
                ]
                self._run_ffmpeg(master_cmd, "mastering final video (libx264 fallback)")
            else:
                raise

        # Step 5: Verify final exported MP4 integrity & audio/video sync
        final_info = probe_media(out_p)
        if not final_info.valid or not final_info.has_video or not final_info.has_audio:
            raise AssemblyError(
                f"Final exported video failed verification: valid={final_info.valid}, "
                f"has_video={final_info.has_video}, has_audio={final_info.has_audio}, err={final_info.error}"
            )

        sync_delta = abs(final_info.duration - target_audio_duration)
        if progress_cb:
            progress_cb(
                1.0,
                f"Export verified: {final_info.duration:.2f}s MP4 (sync delta {sync_delta:.3f}s, {encoder}).",
            )

        return AssemblyResult(
            output_path=out_p,
            video_duration=final_info.duration,
            audio_duration=target_audio_duration,
            sync_delta_seconds=round(sync_delta, 4),
            encoder_used=encoder,
            clip_count=len(ordered_jobs),
        )
