"""Google Veo (Gemini API) video-generation provider adapter.

Uses the official `google-genai` SDK (`client.models.generate_videos`).
Requires a valid `GEMINI_API_KEY` with Veo access & billing enabled on Google AI Studio / Vertex.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable, Optional

from zack_video_gen.assembly.ffmpeg_utils import probe_media
from zack_video_gen.providers.base import (
    AuthenticationError,
    BillingError,
    GenerationRequest,
    GenerationResult,
    PermanentProviderError,
    ProviderCapabilities,
    QuotaExceededError,
    RecoverableProviderError,
    VideoProviderAdapter,
)


def _classify_google_error(exc: Exception) -> Exception:
    msg = str(exc)
    low = msg.lower()
    if any(k in low for k in ("api_key_invalid", "api key not valid", "unauthenticated", "401", "permission_denied", "403")):
        return AuthenticationError(f"Google Veo authentication/permission failed: {msg}")
    if any(k in low for k in ("billing", "payment", "paid tier", "enable billing", "credits")):
        return BillingError(f"Google Veo requires an active paid billing plan: {msg}")
    if any(k in low for k in ("quota", "resource_exhausted", "daily limit", "exceeded your current quota")):
        return QuotaExceededError(f"Google Veo API quota exhausted: {msg}")
    if any(k in low for k in ("429", "rate limit", "unavailable", "503", "500", "504", "timeout", "connection")):
        return RecoverableProviderError(f"Google Veo transient API error: {msg}")
    return PermanentProviderError(f"Google Veo generation error: {msg}")


class VeoProviderAdapter(VideoProviderAdapter):
    """Adapter for Google Veo 2 / Veo 3 via the Gemini API (`google-genai`)."""

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "veo-2.0-generate-001",
        poll_interval_sec: float = 8.0,
        timeout_sec: float = 600.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.poll_interval_sec = poll_interval_sec
        self.timeout_sec = timeout_sec
        self._caps = ProviderCapabilities(
            provider_id="google_veo",
            display_name="Google Veo (Gemini API)",
            description="Cloud cinematic AI video generation via Google Veo (requires GEMINI_API_KEY with paid Veo access).",
            max_duration=8.0,
            min_duration=5.0,
            supported_durations=[5.0, 6.0, 7.0, 8.0],
            max_concurrency=2,
            supports_image_to_video=True,
            supports_reference_images=True,
            requires_api_key=True,
            api_key_env_name="GEMINI_API_KEY",
            requires_paid_credits=True,
            is_demo_mode=False,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._caps

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        if not self.api_key:
            raise AuthenticationError(
                "GEMINI_API_KEY is not configured. Add your Gemini API key in settings or switch to Local / Demo Mode."
            )

        if cancel_event.is_set():
            raise asyncio.CancelledError("Generation cancelled before starting.")

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise PermanentProviderError(f"google-genai SDK is not installed: {exc}") from exc

        client = genai.Client(api_key=self.api_key)
        duration_int = int(round(max(self._caps.min_duration, min(self._caps.max_duration, request.duration))))

        config_kwargs = {
            "aspect_ratio": request.aspect_ratio or "16:9",
            "duration_seconds": duration_int,
            "number_of_videos": 1,
        }
        video_config = types.GenerateVideosConfig(**config_kwargs)

        image_input = None
        if request.reference_image_path and Path(request.reference_image_path).exists():
            try:
                image_input = types.Image.from_file(location=str(request.reference_image_path))
            except Exception:
                image_input = None

        if status_cb:
            status_cb(f"Submitting Scene {request.scene_index + 1} to Google Veo ({duration_int}s)...")

        def _submit():
            kwargs = {
                "model": self.model_name,
                "prompt": request.prompt,
                "config": video_config,
            }
            if image_input is not None:
                kwargs["image"] = image_input
            return client.models.generate_videos(**kwargs)

        try:
            operation = await asyncio.to_thread(_submit)
        except Exception as exc:
            raise _classify_google_error(exc) from exc

        op_name = getattr(operation, "name", None)
        elapsed = 0.0

        while not getattr(operation, "done", False):
            if cancel_event.is_set():
                raise asyncio.CancelledError("Google Veo generation cancelled by user.")
            if elapsed >= self.timeout_sec:
                raise RecoverableProviderError(
                    f"Google Veo job {op_name} timed out after {self.timeout_sec:.0f}s."
                )
            if status_cb:
                status_cb(f"Waiting for Google Veo Scene {request.scene_index + 1} ({elapsed:.0f}s elapsed)...")
            await asyncio.sleep(self.poll_interval_sec)
            elapsed += self.poll_interval_sec
            try:
                operation = await asyncio.to_thread(client.operations.get, operation)
            except Exception as exc:
                raise _classify_google_error(exc) from exc

        if getattr(operation, "error", None):
            raise _classify_google_error(RuntimeError(str(operation.error)))

        response = getattr(operation, "response", None) or getattr(operation, "result", None)
        generated_videos = getattr(response, "generated_videos", None) if response else None
        if not generated_videos:
            raise PermanentProviderError("Google Veo completed without returning a video asset (possible safety filter).")

        video_obj = generated_videos[0].video
        request.output_path.parent.mkdir(parents=True, exist_ok=True)

        if status_cb:
            status_cb(f"Downloading Google Veo Scene {request.scene_index + 1}...")

        def _download():
            client.files.download(file=video_obj)
            video_obj.save(str(request.output_path))

        try:
            await asyncio.to_thread(_download)
        except Exception as exc:
            raise RecoverableProviderError(f"Failed downloading Google Veo video: {exc}") from exc

        info = probe_media(request.output_path)
        if not info.valid or not info.has_video:
            raise RecoverableProviderError(f"Downloaded Google Veo clip failed verification: {info.error}")

        return GenerationResult(
            clip_path=request.output_path,
            remote_job_id=op_name,
            actual_duration=info.duration,
            metadata={"provider": self._caps.provider_id, "model": self.model_name},
        )
