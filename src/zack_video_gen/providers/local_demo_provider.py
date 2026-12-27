"""Clearly labeled Local / Demo Mode procedural cinematic video generator.

Used when the user has no paid cloud API keys configured or wants to run offline.
Generates real, smooth, beat-synchronized, continuity-chained MP4 clips using
NumPy, OpenCV, and FFmpeg — with zero fake placeholders and honest Demo labeling.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import subprocess
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from zack_video_gen.assembly.ffmpeg_utils import (
    detect_best_h264_encoder,
    find_ffmpeg,
    probe_media,
    subprocess_creation_flags,
)
from zack_video_gen.providers.base import (
    GenerationRequest,
    GenerationResult,
    PermanentProviderError,
    ProviderCapabilities,
    VideoProviderAdapter,
)


def _hex_to_bgr(hex_str: str) -> Tuple[int, int, int]:
    cleaned = hex_str.strip().lstrip("#")
    if len(cleaned) != 6:
        return (255, 134, 58)
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    return (b, g, r)


class LocalDemoProviderAdapter(VideoProviderAdapter):
    """Offline procedural cinematic generator for Local / Demo Mode."""

    def __init__(self, max_duration: float = 10.0, prefer_gpu: bool = True) -> None:
        self.prefer_gpu = prefer_gpu
        self._caps = ProviderCapabilities(
            provider_id="local_demo",
            display_name="Local / Demo Mode (Offline Procedural Engine)",
            description=(
                "Runs 100% locally without API keys or paid credits. Synthesizes smooth, beat-reactive, "
                "continuity-chained cinematic MP4 scenes via OpenCV + FFmpeg."
            ),
            max_duration=max_duration,
            min_duration=4.0,
            supported_durations=[4.0, 6.0, 8.0, 10.0],
            max_concurrency=3,
            supports_image_to_video=True,
            supports_reference_images=True,
            requires_api_key=False,
            api_key_env_name="",
            requires_paid_credits=False,
            is_demo_mode=True,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._caps

    def is_configured(self) -> bool:
        return find_ffmpeg() is not None

    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        if cancel_event.is_set():
            raise asyncio.CancelledError("Local demo generation cancelled.")

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise PermanentProviderError("FFmpeg binary is required for Local / Demo Mode.")

        if status_cb:
            status_cb(
                f"[LOCAL DEMO MODE] Rendering Scene {request.scene_index + 1} "
                f"({request.section_label.upper()}, {request.duration:.1f}s)..."
            )

        await asyncio.to_thread(self._render_scene_sync, request, cancel_event, ffmpeg)

        if cancel_event.is_set():
            raise asyncio.CancelledError("Local demo generation cancelled.")

        info = probe_media(request.output_path)
        if not info.valid or not info.has_video:
            raise PermanentProviderError(f"Local demo render verification failed: {info.error}")

        return GenerationResult(
            clip_path=request.output_path,
            remote_job_id=f"local-demo-s{request.scene_index:04d}",
            actual_duration=info.duration,
            metadata={"provider": self._caps.provider_id, "demo_mode": True},
        )

    def _render_scene_sync(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        ffmpeg: str,
    ) -> None:
        w = max(320, int(request.width))
        h = max(180, int(request.height))
        # Ensure even dimensions for YUV420p
        w -= w % 2
        h -= h % 2
        fps = max(12, int(request.fps))
        duration = max(1.0, float(request.duration))
        total_frames = max(1, int(round(duration * fps)))

        # Seed deterministically per scene for reproducible cinematic visuals
        seed_bytes = hashlib.sha256(f"{request.scene_index}:{request.prompt[:120]}".encode("utf-8")).digest()
        seed = int.from_bytes(seed_bytes[:4], "little")
        rng = np.random.default_rng(seed)

        palette = [_hex_to_bgr(c) for c in (request.palette_hex or ["#0B132B", "#1C2541", "#3A86FF", "#FF006E", "#FFBE0B"])]
        bg_dark = np.array(palette[0], dtype=np.float32)
        bg_mid = np.array(palette[1 % len(palette)], dtype=np.float32)
        accent_a = np.array(_hex_to_bgr(request.color_accent_hex), dtype=np.float32)
        accent_b = np.array(palette[(request.scene_index + 3) % len(palette)], dtype=np.float32)

        # Load optional previous-scene last frame for genuine cross-scene visual continuity
        prev_frame = None
        if request.reference_image_path and Path(request.reference_image_path).exists():
            loaded = cv2.imread(str(request.reference_image_path))
            if loaded is not None and loaded.size > 0:
                prev_frame = cv2.resize(loaded, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)

        # Precompute normalized coordinate grids (vectorized for fast rendering)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        xn = xx / float(w)
        yn = yy / float(h)

        # Precompute bokeh particles
        num_particles = int(28 + request.energy_level * 45)
        p_x = rng.uniform(0.0, 1.0, num_particles)
        p_y = rng.uniform(0.05, 0.92, num_particles)
        p_vx = rng.uniform(-0.04, 0.04, num_particles) * (0.6 + request.energy_level)
        p_vy = rng.uniform(-0.05, -0.01, num_particles) * (0.6 + request.energy_level)
        p_rad = rng.integers(max(2, w // 220), max(5, w // 65), num_particles)
        p_phase = rng.uniform(0.0, 2 * math.pi, num_particles)

        # Precompute futuristic skyline / horizon silhouette heights (consistent per scene)
        n_bars = 28
        bar_heights = rng.uniform(0.08, 0.34, n_bars)
        bar_w = max(1, w // n_bars)

        # Base vignette mask
        dist_center = np.sqrt((xn - 0.5) ** 2 + (yn - 0.5) ** 2)
        vignette = np.clip(1.08 - dist_center * 0.95, 0.35, 1.0)[..., None]

        # Pipe raw BGR frames directly into FFmpeg for fast, memory-efficient H.264 MP4 output
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        encoder = detect_best_h264_encoder(prefer_gpu=self.prefer_gpu)
        enc_args = (
            ["-c:v", "h264_nvenc", "-preset", "p3", "-cq", "22", "-pix_fmt", "yuv420p"]
            if encoder == "h264_nvenc"
            else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "21", "-pix_fmt", "yuv420p"]
        )

        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps),
            "-i",
            "-",
            *enc_args,
            "-movflags",
            "+faststart",
            str(request.output_path),
        ]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=subprocess_creation_flags(),
        )

        beats = sorted(request.beat_times) if request.beat_times else []
        beat_period = 60.0 / max(request.bpm, 60.0)
        energy = float(np.clip(request.energy_level, 0.15, 1.0))

        try:
            assert proc.stdin is not None
            for f_idx in range(total_frames):
                if cancel_event.is_set():
                    proc.kill()
                    return

                t = f_idx / float(fps)
                prog = f_idx / float(max(total_frames - 1, 1))

                # Compute beat pulse [0..1]
                if beats:
                    min_dist = min(abs(t - b) for b in beats)
                    pulse = math.exp(-min_dist * 11.0)
                else:
                    phase = (t % beat_period) / beat_period
                    pulse = math.exp(-phase * 7.0)
                pulse *= (0.45 + 0.55 * energy)

                # Smooth animated atmospheric background gradient + moving volumetric glow
                cx = 0.5 + 0.24 * math.sin(t * 0.55 + request.scene_index * 1.1)
                cy = 0.42 + 0.14 * math.cos(t * 0.42 + request.scene_index * 0.7)
                if "tracking_right" in request.camera_motion:
                    cx = 0.25 + 0.5 * prog
                elif "tracking_left" in request.camera_motion:
                    cx = 0.75 - 0.5 * prog
                elif "crane" in request.camera_motion:
                    cy = 0.60 - 0.28 * prog

                glow = np.exp(-(((xn - cx) ** 2) * 3.8 + ((yn - cy) ** 2) * 5.2))
                glow2 = np.exp(-(((xn - (1.0 - cx)) ** 2) * 5.0 + ((yn - 0.62) ** 2) * 6.5))

                # Compose base RGB canvas
                frame = (
                    bg_dark * (1.0 - yn[..., None])
                    + bg_mid * yn[..., None]
                    + accent_a * (glow[..., None] * (0.55 + 0.42 * pulse))
                    + accent_b * (glow2[..., None] * (0.35 + 0.30 * energy))
                )

                # Perspective ground horizon grid (subtle neon avenue floor)
                horizon_y = int(h * 0.64)
                frame = np.clip(frame, 0, 255).astype(np.uint8)

                # Draw stylized skyline silhouettes above horizon
                shift_px = int((prog * 60.0 * (1 if request.scene_index % 2 == 0 else -1)))
                for b_idx, bh in enumerate(bar_heights):
                    bx1 = (b_idx * bar_w + shift_px) % (w + bar_w) - bar_w
                    bx2 = bx1 + bar_w - 3
                    top_y = int(horizon_y - bh * h * (0.85 + 0.2 * pulse))
                    cv2.rectangle(frame, (bx1, top_y), (bx2, horizon_y), (14, 16, 28), -1)
                    # Subtle lit rim on top of buildings
                    rim_color = tuple(int(min(255, c * (0.65 + 0.35 * pulse))) for c in accent_a)
                    cv2.line(frame, (bx1, top_y), (bx2, top_y), rim_color, 1, cv2.LINE_AA)

                # Draw protagonist silhouette in center-foreground (visual continuity anchor!)
                subj_scale = 1.0 + (0.14 * prog if "dolly" in request.camera_motion or "push" in request.camera_motion else -0.06 * prog)
                sx = int(w * (0.5 + 0.04 * math.sin(t * 1.2)))
                sy = int(horizon_y + h * 0.08)
                head_r = max(8, int(h * 0.036 * subj_scale))
                torso_w = max(16, int(h * 0.075 * subj_scale))
                torso_h = max(36, int(h * 0.22 * subj_scale))
                rim_col = tuple(int(min(255, c * (0.75 + 0.25 * pulse))) for c in accent_a)
                # Jacket shoulders & silhouette
                pts = np.array(
                    [
                        [sx - torso_w, sy + torso_h],
                        [sx - int(torso_w * 0.85), sy],
                        [sx + int(torso_w * 0.85), sy],
                        [sx + torso_w, sy + torso_h],
                    ],
                    dtype=np.int32,
                )
                cv2.fillPoly(frame, [pts], (12, 14, 22))
                cv2.polylines(frame, [pts], True, rim_col, 2, cv2.LINE_AA)
                cv2.circle(frame, (sx, sy - int(head_r * 1.15)), head_r, (12, 14, 22), -1, cv2.LINE_AA)
                cv2.circle(frame, (sx, sy - int(head_r * 1.15)), head_r, rim_col, 2, cv2.LINE_AA)

                # Beat-reactive perspective floor lines
                grid_col = tuple(int(min(255, c * (0.35 + 0.45 * pulse))) for c in accent_b)
                cv2.line(frame, (0, horizon_y), (w, horizon_y), rim_col, 2, cv2.LINE_AA)
                for row in range(1, 7):
                    frac = ((row / 6.0) + (t * (0.35 + 0.4 * energy)) % (1.0 / 6.0))
                    gy = int(horizon_y + (h - horizon_y) * (frac ** 1.65))
                    if horizon_y < gy < h:
                        cv2.line(frame, (0, gy), (w, gy), grid_col, 1, cv2.LINE_AA)

                # Concentric audio-reactive light ring behind subject on high energy / chorus / drop
                ring_r = int(min(w, h) * (0.14 + 0.10 * energy + 0.05 * pulse))
                cv2.circle(frame, (sx, int(horizon_y * 0.72)), ring_r, rim_col, 2, cv2.LINE_AA)
                if request.section_label in ("chorus", "drop"):
                    cv2.circle(frame, (sx, int(horizon_y * 0.72)), int(ring_r * 1.25), grid_col, 1, cv2.LINE_AA)

                # Floating bokeh particles
                for p_i in range(num_particles):
                    px = int(((p_x[p_i] + p_vx[p_i] * t) % 1.0) * w)
                    py = int(((p_y[p_i] + p_vy[p_i] * t) % 1.0) * h)
                    twinkle = 0.55 + 0.45 * math.sin(t * 3.5 + p_phase[p_i])
                    col = accent_a if (p_i % 2 == 0) else accent_b
                    c_bgr = tuple(int(min(255, c * twinkle)) for c in col)
                    cv2.circle(frame, (px, py), int(p_rad[p_i]), c_bgr, -1, cv2.LINE_AA)

                # Apply subtle cinematic vignette
                frame = np.clip(frame.astype(np.float32) * vignette, 0, 255)

                # Smooth continuity cross-blend from previous scene's final frame over first 0.25s
                if prev_frame is not None and t < 0.25:
                    alpha = t / 0.25
                    frame = prev_frame * (1.0 - alpha) + frame * alpha

                frame_u8 = frame.astype(np.uint8)

                # Honest, clearly labeled Local / Demo Mode watermark badge when enabled
                if request.demo_watermark:
                    badge_text = f"LOCAL DEMO MODE | S{request.scene_index + 1:02d} [{request.section_label.upper()}]"
                    cv2.rectangle(frame_u8, (16, 14), (365, 44), (10, 12, 20), -1)
                    cv2.rectangle(frame_u8, (16, 14), (365, 44), rim_col, 1)
                    cv2.putText(
                        frame_u8,
                        badge_text,
                        (26, 35),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.52,
                        (235, 240, 250),
                        1,
                        cv2.LINE_AA,
                    )

                proc.stdin.write(frame_u8.tobytes())

            proc.stdin.close()
            stderr_bytes = proc.stderr.read() if proc.stderr else b""
            rc = proc.wait(timeout=30)
            if rc != 0:
                raise PermanentProviderError(
                    f"FFmpeg exited with code {rc} during local demo render: {stderr_bytes.decode('utf-8', errors='ignore')[:300]}"
                )
        finally:
            if proc.poll() is None:
                proc.kill()
