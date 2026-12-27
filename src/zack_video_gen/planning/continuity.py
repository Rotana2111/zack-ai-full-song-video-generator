"""Visual Continuity Engine backed by OpenCV frame inspection & reference propagation.

Maintains consistent characters, wardrobe, locations, lighting, cinematic style,
and color grading across every generated scene in the full song.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from zack_video_gen.models import AudioAnalysis, ContinuityBible, ScenePlan, VideoStyleConfig


STYLE_PALETTES = {
    "neo-noir": ["#0B132B", "#1C2541", "#00D4FF", "#FF2A85", "#FFB703"],
    "cyberpunk": ["#090B1A", "#1B1438", "#00F5D4", "#F15BB5", "#FEE440"],
    "golden": ["#1A120B", "#3C2A21", "#D5CEA3", "#E07A5F", "#F2CC8F"],
    "dreamy": ["#141E30", "#243B55", "#7F7FD5", "#86A8E7", "#91EAE4"],
    "monochrome": ["#0D0D0D", "#262626", "#595959", "#A6A6A6", "#F2F2F2"],
    "fire": ["#140A0A", "#3D1308", "#E63946", "#F77F00", "#FCBF49"],
}


@dataclass
class FrameInspection:
    valid: bool
    frame_count: int
    width: int
    height: int
    fps: float
    duration: float
    mean_brightness: float
    dominant_rgb: Tuple[int, int, int]
    is_mostly_blank: bool
    error: str = ""


class ContinuityEngine:
    """Constructs the Continuity Bible and uses OpenCV for inter-scene frame chaining."""

    def build_continuity_bible(
        self,
        style: VideoStyleConfig,
        analysis: AudioAnalysis,
    ) -> ContinuityBible:
        palette = self._select_palette(style)
        valid_refs = [str(Path(p).resolve()) for p in style.reference_image_paths if p and Path(p).exists()]

        anchor = (
            f"VISUAL CONTINUITY LOCK — "
            f"Style: {style.visual_style}. "
            f"Main Subject: {style.character_description}. "
            f"Wardrobe (unchanged across all shots): {style.clothing_details}. "
            f"World/Location: {style.primary_location}. "
            f"Lighting: {style.lighting_style}. "
            f"Color Grading: {style.color_grading}. "
            f"Camera Language: {style.camera_language}. "
            f"Musical Feel: {analysis.estimated_genre_feel} ({analysis.bpm:.0f} BPM, {analysis.key_signature})."
        )
        if style.creative_notes.strip():
            anchor += f" Director Notes: {style.creative_notes.strip()}."

        return ContinuityBible(
            character_sheet=style.character_description,
            wardrobe_spec=style.clothing_details,
            location_bible=style.primary_location,
            lighting_spec=style.lighting_style,
            cinematic_style=style.visual_style,
            color_grading_lut=style.color_grading,
            palette_hex=palette,
            reference_images=valid_refs,
            continuity_anchor_prompt=anchor,
        )

    def _select_palette(self, style: VideoStyleConfig) -> List[str]:
        blob = f"{style.visual_style} {style.lighting_style} {style.color_grading}".lower()
        if any(k in blob for k in ("cyber", "synth", "vapor", "neon")):
            return list(STYLE_PALETTES["cyberpunk"])
        if any(k in blob for k in ("gold", "sunset", "desert", "warm", "vintage")):
            return list(STYLE_PALETTES["golden"])
        if any(k in blob for k in ("dream", "pastel", "ethereal", "ocean")):
            return list(STYLE_PALETTES["dreamy"])
        if any(k in blob for k in ("noir", "black and white", "monochrome", "bw")):
            return list(STYLE_PALETTES["monochrome"])
        if any(k in blob for k in ("fire", "rock", "crimson", "volcano", "lava")):
            return list(STYLE_PALETTES["fire"])
        return list(STYLE_PALETTES["neo-noir"])

    def build_scene_generation_prompt(
        self,
        scene: ScenePlan,
        bible: ContinuityBible,
        previous_frame_metrics: Optional[FrameInspection] = None,
    ) -> str:
        """Assemble the full continuity-locked prompt sent to the video provider."""
        parts = [
            bible.continuity_anchor_prompt,
            f"Scene {scene.scene_index + 1} [{scene.section_label.upper()} | {scene.start_time:.1f}s-{scene.end_time:.1f}s]: {scene.title}.",
            scene.visual_prompt,
            f"Camera motion: {scene.camera_motion}.",
            f"Lighting cue: {scene.lighting_cue}.",
            f"Energy intensity: {int(scene.energy_level * 100)}%.",
        ]
        if scene.has_drop:
            parts.append("Synchronize dramatic kinetic burst and lighting impact on the beat drop.")
        if scene.has_vocals:
            parts.append("Keep protagonist clearly visible and expressive during vocal delivery.")
        if previous_frame_metrics and previous_frame_metrics.valid:
            r, g, b = previous_frame_metrics.dominant_rgb
            parts.append(
                f"Continue seamlessly from previous shot exposure (brightness {previous_frame_metrics.mean_brightness:.0f}/255, "
                f"ambient tone rgb({r},{g},{b})). Maintain identical character identity and wardrobe."
            )
        return " ".join(parts)

    def inspect_clip_and_extract_frames(
        self,
        video_path: str | Path,
        frames_dir: str | Path,
        scene_index: int,
    ) -> Tuple[FrameInspection, Optional[Path], Optional[Path]]:
        """Inspect a generated video clip with OpenCV and extract thumbnail + final frame."""
        vpath = Path(video_path)
        out_dir = Path(frames_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        if not vpath.exists() or vpath.stat().st_size < 1024:
            return (
                FrameInspection(
                    valid=False,
                    frame_count=0,
                    width=0,
                    height=0,
                    fps=0.0,
                    duration=0.0,
                    mean_brightness=0.0,
                    dominant_rgb=(0, 0, 0),
                    is_mostly_blank=True,
                    error=f"Clip missing or too small: {vpath}",
                ),
                None,
                None,
            )

        cap = cv2.VideoCapture(str(vpath))
        if not cap.isOpened():
            return (
                FrameInspection(
                    valid=False,
                    frame_count=0,
                    width=0,
                    height=0,
                    fps=0.0,
                    duration=0.0,
                    mean_brightness=0.0,
                    dominant_rgb=(0, 0, 0),
                    is_mostly_blank=True,
                    error=f"OpenCV failed to open clip: {vpath}",
                ),
                None,
                None,
            )

        try:
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

            mid_idx = max(0, frame_count // 2)
            last_idx = max(0, frame_count - 1)

            mid_frame = self._read_frame_at(cap, mid_idx)
            last_frame = self._read_frame_at(cap, last_idx)

            if last_frame is None and frame_count > 2:
                last_frame = self._read_frame_at(cap, max(0, frame_count - 3))
            if mid_frame is None:
                mid_frame = self._read_frame_at(cap, 0)
            if last_frame is None:
                last_frame = mid_frame

            if mid_frame is None or last_frame is None:
                return (
                    FrameInspection(
                        valid=False,
                        frame_count=frame_count,
                        width=width,
                        height=height,
                        fps=fps,
                        duration=0.0,
                        mean_brightness=0.0,
                        dominant_rgb=(0, 0, 0),
                        is_mostly_blank=True,
                        error="Could not decode video frames.",
                    ),
                    None,
                    None,
                )

            if width == 0 or height == 0:
                height, width = mid_frame.shape[:2]

            duration = (frame_count / fps) if (fps > 0 and frame_count > 0) else 0.0

            gray = cv2.cvtColor(last_frame, cv2.COLOR_BGR2GRAY)
            mean_brightness = float(np.mean(gray))
            std_brightness = float(np.std(gray))
            is_mostly_blank = (mean_brightness < 3.0 and std_brightness < 2.0)

            mean_bgr = np.mean(last_frame.reshape(-1, 3), axis=0)
            dominant_rgb = (int(mean_bgr[2]), int(mean_bgr[1]), int(mean_bgr[0]))

            thumb_path = out_dir / f"scene_{scene_index:04d}_thumb.jpg"
            last_frame_path = out_dir / f"scene_{scene_index:04d}_last.png"

            # Resize thumbnail cleanly for lightweight UI display
            thumb_h = 180
            thumb_w = max(1, int(round(width * (thumb_h / max(height, 1)))))
            thumb_img = cv2.resize(mid_frame, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(thumb_path), thumb_img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
            cv2.imwrite(str(last_frame_path), last_frame)

            return (
                FrameInspection(
                    valid=True,
                    frame_count=frame_count,
                    width=width,
                    height=height,
                    fps=fps,
                    duration=round(duration, 3),
                    mean_brightness=round(mean_brightness, 2),
                    dominant_rgb=dominant_rgb,
                    is_mostly_blank=is_mostly_blank,
                ),
                thumb_path,
                last_frame_path,
            )
        finally:
            cap.release()

    def _read_frame_at(self, cap: cv2.VideoCapture, frame_idx: int) -> Optional[np.ndarray]:
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, frame_idx))
        ok, frame = cap.read()
        if ok and frame is not None and frame.size > 0:
            return frame
        return None
