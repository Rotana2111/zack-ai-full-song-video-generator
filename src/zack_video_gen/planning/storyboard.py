"""Storyboard & 100%-coverage scene planner with Gemini API + deterministic fallback.

Automatically computes the exact number of video segments required to cover 100%
of the uploaded audio duration based on the selected provider's true max duration.
"""

from __future__ import annotations

import json
import math
from typing import Callable, List, Optional, Tuple

from zack_video_gen.models import (
    AudioAnalysis,
    ContinuityBible,
    ScenePlan,
    VideoStyleConfig,
)
from zack_video_gen.providers.base import ProviderCapabilities


SECTION_VISUAL_TEMPLATES = {
    "intro": {
        "title": "Atmospheric Overture",
        "camera": "slow_dolly_in",
        "transition": "fade",
        "lighting": "soft volumetric rim light emerging through mist",
        "action": "Wide establishing shot revealing the environment and protagonist silhouette in anticipation",
    },
    "verse": {
        "title": "Narrative Groove",
        "camera": "smooth_tracking_right",
        "transition": "dissolve",
        "lighting": "balanced moody key light with subtle reflections",
        "action": "Medium tracking shot following the protagonist moving rhythmically through the setting",
    },
    "chorus": {
        "title": "Anthem Crescendo",
        "camera": "dynamic_orbit_push",
        "transition": "cut",
        "lighting": "high-contrast vibrant glow with energetic light beams",
        "action": "Heroic kinetic sequence with sweeping camera energy, expressive performance, and luminous atmosphere",
    },
    "drop": {
        "title": "Kinetic Beat Drop",
        "camera": "whip_push_zoom",
        "transition": "cut",
        "lighting": "strobing neon accents and dramatic rim highlights",
        "action": "Explosive high-motion visual climax synced to the bass drop with swirling particles and dynamic motion",
    },
    "bridge": {
        "title": "Reflective Interlude",
        "camera": "slow_crane_tilt",
        "transition": "dissolve",
        "lighting": "intimate warm-cool split lighting with soft bokeh",
        "action": "Intimate close-up and contemplative wide framing building emotional tension toward the final chorus",
    },
    "outro": {
        "title": "Cinematic Resolution",
        "camera": "slow_pull_back",
        "transition": "fade",
        "lighting": "fading horizon glow with serene ambient haze",
        "action": "Graceful pullback shot as the protagonist looks toward the glowing skyline while the music resolves",
    },
}


class StoryboardPlanner:
    """Calculates 100% song-covering segment boundaries and generates rich scene prompts."""

    def __init__(self, gemini_api_key: str = "", gemini_model: str = "gemini-2.5-flash") -> None:
        self.gemini_api_key = gemini_api_key.strip()
        self.gemini_model = gemini_model

    def compute_segments(
        self,
        analysis: AudioAnalysis,
        capabilities: ProviderCapabilities,
    ) -> List[Tuple[float, float, float]]:
        """Partition [0, analysis.duration] into contiguous segments covering 100% of audio.

        Every segment satisfies `target_duration <= capabilities.max_duration`.
        Returns list of `(start_time, end_time, requested_provider_duration)`.
        Example: 180.0s song with max_duration=10.0s -> 18 segments.
        """
        total = round(max(analysis.duration, 0.5), 3)
        max_dur = float(capabilities.max_duration)
        min_dur = min(float(capabilities.min_duration), max_dur)

        if max_dur <= 0:
            raise ValueError("Provider max_duration must be positive.")

        num_segments = max(1, int(math.ceil(total / max_dur)))
        base_len = total / num_segments

        # Build ideal evenly-distributed boundaries first
        boundaries = [round(i * base_len, 3) for i in range(num_segments)] + [total]

        # Optionally align internal cuts to nearby musical boundaries (drops / sections / downbeats)
        # while strictly maintaining segment_len <= max_dur and >= safe minimum.
        safe_min = max(1.5, min(min_dur, base_len * 0.65))
        snap_candidates = sorted(set(
            [d for d in analysis.drops]
            + [s.start_time for s in analysis.sections if s.start_time > 0]
            + list(analysis.downbeats)
        ))

        if snap_candidates and num_segments > 1:
            for i in range(1, num_segments):
                ideal = boundaries[i]
                prev_b = boundaries[i - 1]
                next_ideal = boundaries[i + 1]
                # Only snap if total duration isn't an exact clean multiple where snapping would violate max_dur
                window = min(1.0, base_len * 0.18)
                nearest = min(snap_candidates, key=lambda t: abs(t - ideal))
                if abs(nearest - ideal) <= window:
                    left_len = nearest - prev_b
                    right_len = next_ideal - nearest
                    if safe_min <= left_len <= max_dur and safe_min <= right_len <= max_dur:
                        boundaries[i] = round(nearest, 3)

        # Final invariant enforcement: strictly contiguous, exact [0.0 .. total], each <= max_dur
        boundaries[0] = 0.0
        boundaries[-1] = total
        segments: List[Tuple[float, float, float]] = []
        for i in range(len(boundaries) - 1):
            st = boundaries[i]
            et = boundaries[i + 1]
            dur = round(et - st, 3)
            if dur <= 0:
                continue
            if dur > max_dur + 1e-3:
                # Split safely if rounding pushed over
                mid = round(st + dur / 2.0, 3)
                for sub_s, sub_e in ((st, mid), (mid, et)):
                    sub_d = round(sub_e - sub_s, 3)
                    req = self._choose_provider_duration(sub_d, capabilities)
                    segments.append((sub_s, sub_e, req))
            else:
                req = self._choose_provider_duration(dur, capabilities)
                segments.append((st, et, req))

        return segments

    def _choose_provider_duration(self, target_duration: float, capabilities: ProviderCapabilities) -> float:
        supported = sorted(capabilities.supported_durations) if capabilities.supported_durations else []
        if not supported:
            return round(min(capabilities.max_duration, max(capabilities.min_duration, target_duration)), 2)
        for d in supported:
            if d + 1e-3 >= target_duration:
                return float(d)
        return float(supported[-1])

    def create_storyboard(
        self,
        analysis: AudioAnalysis,
        style: VideoStyleConfig,
        bible: ContinuityBible,
        capabilities: ProviderCapabilities,
        log_cb: Optional[Callable[[str], None]] = None,
    ) -> List[ScenePlan]:
        segments = self.compute_segments(analysis, capabilities)
        base_scenes = self._build_deterministic_storyboard(analysis, style, bible, segments)

        if not self.gemini_api_key:
            if log_cb:
                log_cb(
                    f"Gemini API key not configured — created music-aware deterministic storyboard "
                    f"({len(base_scenes)} scenes covering 100% of {analysis.duration:.1f}s)."
                )
            return base_scenes

        try:
            if log_cb:
                log_cb(f"Requesting creative storyboard from Gemini ({self.gemini_model}) for {len(base_scenes)} scenes...")
            enhanced = self._enhance_with_gemini(analysis, style, bible, base_scenes)
            if log_cb:
                log_cb(f"Gemini storyboard generated successfully ({len(enhanced)} scenes).")
            return enhanced
        except Exception as exc:
            if log_cb:
                log_cb(f"Gemini storyboard unavailable ({exc}); falling back to deterministic music-aware storyboard.")
            return base_scenes

    def _build_deterministic_storyboard(
        self,
        analysis: AudioAnalysis,
        style: VideoStyleConfig,
        bible: ContinuityBible,
        segments: List[Tuple[float, float, float]],
    ) -> List[ScenePlan]:
        scenes: List[ScenePlan] = []
        palette = bible.palette_hex or ["#3A86FF", "#FF006E", "#FFBE0B"]
        camera_variants = [
            "slow_dolly_in",
            "smooth_tracking_right",
            "smooth_tracking_left",
            "dynamic_orbit_push",
            "slow_crane_tilt",
            "whip_push_zoom",
            "slow_pull_back",
        ]

        for idx, (st, et, req_dur) in enumerate(segments):
            mid = (st + et) / 2.0
            sec = analysis.section_at(mid)
            sec_label = sec.label if sec else "verse"
            energy = analysis.energy_at(mid)
            has_drop = any(st - 0.35 <= d <= et + 0.35 for d in analysis.drops)
            has_vocals = any(not (iv.end_time < st or iv.start_time > et) for iv in analysis.vocal_intervals)

            tpl = SECTION_VISUAL_TEMPLATES.get(sec_label, SECTION_VISUAL_TEMPLATES["verse"])
            camera = tpl["camera"] if idx % 2 == 0 else camera_variants[(idx + int(energy * 5)) % len(camera_variants)]
            accent = palette[(idx + (2 if sec_label in ("chorus", "drop") else 0)) % len(palette)]
            transition = "cut" if (has_drop or energy > 0.72) else tpl["transition"]

            vocal_note = "Protagonist delivers expressive emotional presence synchronized with the vocal line." if has_vocals else "Instrumental visual choreography focusing on motion, light, and environment."
            drop_note = " High-impact energy burst on the musical drop." if has_drop else ""

            prompt = (
                f"{tpl['action']} set in {style.primary_location}. "
                f"Featuring {style.character_description} wearing {style.clothing_details}. "
                f"{vocal_note}{drop_note} "
                f"Shot in {style.visual_style} style with {style.lighting_style} and {style.color_grading}."
            )

            scenes.append(
                ScenePlan(
                    scene_index=idx,
                    start_time=round(st, 3),
                    end_time=round(et, 3),
                    target_duration=round(et - st, 3),
                    requested_provider_duration=round(req_dur, 2),
                    section_label=sec_label,
                    energy_level=round(energy, 3),
                    has_drop=has_drop,
                    has_vocals=has_vocals,
                    title=f"{tpl['title']} #{idx + 1}",
                    visual_prompt=prompt,
                    camera_motion=camera,
                    lighting_cue=tpl["lighting"],
                    transition_in=transition,
                    color_accent_hex=accent,
                    subtitle_text="",
                )
            )
        return scenes

    def _enhance_with_gemini(
        self,
        analysis: AudioAnalysis,
        style: VideoStyleConfig,
        bible: ContinuityBible,
        base_scenes: List[ScenePlan],
    ) -> List[ScenePlan]:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.gemini_api_key)

        scene_skeleton = [
            {
                "scene_index": s.scene_index,
                "start_time": s.start_time,
                "end_time": s.end_time,
                "duration": s.target_duration,
                "section": s.section_label,
                "energy": s.energy_level,
                "has_drop": s.has_drop,
                "has_vocals": s.has_vocals,
            }
            for s in base_scenes
        ]

        prompt = (
            "You are an elite music-video director and cinematographer.\n"
            "Return ONLY a JSON array matching the exact number of scenes provided below.\n"
            "Maintain STRICT visual continuity across every scene using the Continuity Bible.\n\n"
            f"SONG INFO: duration={analysis.duration:.2f}s, BPM={analysis.bpm:.1f}, "
            f"key={analysis.key_signature}, genre_feel={analysis.estimated_genre_feel}, "
            f"drops={analysis.drops}\n"
            f"CONTINUITY BIBLE:\n{json.dumps(bible.to_dict(), indent=2)}\n"
            f"THEME: {style.theme_title}\n"
            f"SCENES TO DIRECT ({len(base_scenes)} total):\n{json.dumps(scene_skeleton)}\n\n"
            "For each scene_index, return an object with keys:\n"
            "- scene_index (int)\n"
            "- title (short 2-5 word title)\n"
            "- visual_prompt (rich, concrete, filmable video generation prompt preserving character, wardrobe, location, lighting, color grading)\n"
            "- camera_motion (one of: slow_dolly_in, smooth_tracking_right, smooth_tracking_left, dynamic_orbit_push, slow_crane_tilt, whip_push_zoom, slow_pull_back)\n"
            "- lighting_cue (short lighting direction)\n"
            "- transition_in (one of: cut, fade, dissolve)\n"
            "- color_accent_hex (valid #RRGGBB hex string matching the palette)\n"
        )

        response = client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.7,
            ),
        )
        raw_text = (response.text or "").strip()
        if raw_text.startswith("```"):
            raw_text = raw_text.strip("`").replace("json", "", 1).strip()

        parsed = json.loads(raw_text)
        if not isinstance(parsed, list):
            raise ValueError("Gemini did not return a JSON list of scenes.")

        by_idx = {int(item["scene_index"]): item for item in parsed if isinstance(item, dict) and "scene_index" in item}
        updated: List[ScenePlan] = []
        for s in base_scenes:
            item = by_idx.get(s.scene_index)
            if item:
                accent = str(item.get("color_accent_hex", s.color_accent_hex)).strip()
                if not (accent.startswith("#") and len(accent) == 7):
                    accent = s.color_accent_hex
                updated.append(
                    ScenePlan(
                        scene_index=s.scene_index,
                        start_time=s.start_time,
                        end_time=s.end_time,
                        target_duration=s.target_duration,
                        requested_provider_duration=s.requested_provider_duration,
                        section_label=s.section_label,
                        energy_level=s.energy_level,
                        has_drop=s.has_drop,
                        has_vocals=s.has_vocals,
                        title=str(item.get("title", s.title))[:80],
                        visual_prompt=str(item.get("visual_prompt", s.visual_prompt)).strip() or s.visual_prompt,
                        camera_motion=str(item.get("camera_motion", s.camera_motion)),
                        lighting_cue=str(item.get("lighting_cue", s.lighting_cue)),
                        transition_in=str(item.get("transition_in", s.transition_in)),
                        color_accent_hex=accent,
                        subtitle_text=s.subtitle_text,
                    )
                )
            else:
                updated.append(s)
        return updated
