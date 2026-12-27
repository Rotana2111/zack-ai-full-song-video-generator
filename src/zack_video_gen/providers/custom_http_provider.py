"""Generic configurable REST adapter for custom or self-hosted video APIs."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import Callable, Optional

import httpx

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


class CustomHTTPProviderAdapter(VideoProviderAdapter):
    """Connects to any compatible REST endpoint accepting JSON generation payloads.

    Expected endpoint contract:
    - POST `{base_url}/generate` -> returns `{"video_url": "..."}` OR `{"job_id": "...", "status_url": "..."}`
    - GET `{status_url}` -> returns `{"status": "completed", "video_url": "..."}`
    """

    def __init__(
        self,
        base_url: str = "",
        api_key: str = "",
        max_duration: float = 10.0,
        poll_interval_sec: float = 4.0,
        timeout_sec: float = 600.0,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.api_key = api_key.strip()
        self.poll_interval_sec = poll_interval_sec
        self.timeout_sec = timeout_sec
        self._caps = ProviderCapabilities(
            provider_id="custom_http",
            display_name="Custom Video API (REST)",
            description="Connect your own compatible video generation API or local GPU server (ComfyUI/Wan/Sora proxy).",
            max_duration=max_duration,
            min_duration=4.0,
            supported_durations=[5.0, 8.0, 10.0],
            max_concurrency=2,
            supports_image_to_video=True,
            supports_reference_images=True,
            requires_api_key=True,
            api_key_env_name="CUSTOM_VIDEO_API_URL",
            requires_paid_credits=False,
            is_demo_mode=False,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._caps

    def is_configured(self) -> bool:
        return bool(self.base_url)

    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        if not self.base_url:
            raise AuthenticationError(
                "CUSTOM_VIDEO_API_URL is not configured. Set your endpoint URL in settings or select Local / Demo Mode."
            )

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "prompt": request.prompt,
            "duration": request.duration,
            "width": request.width,
            "height": request.height,
            "fps": request.fps,
            "aspect_ratio": request.aspect_ratio,
        }
        if request.reference_image_path and Path(request.reference_image_path).exists():
            payload["reference_image_b64"] = base64.b64encode(
                Path(request.reference_image_path).read_bytes()
            ).decode("ascii")

        async with httpx.AsyncClient(timeout=60.0) as client:
            if status_cb:
                status_cb(f"Submitting Scene {request.scene_index + 1} to Custom API...")
            try:
                resp = await client.post(f"{self.base_url}/generate", headers=headers, json=payload)
            except httpx.HTTPError as exc:
                raise RecoverableProviderError(f"Custom API network error: {exc}") from exc

            if resp.status_code in (401, 403):
                raise AuthenticationError(f"Custom API authentication failed ({resp.status_code}).")
            if resp.status_code == 402:
                raise BillingError(f"Custom API billing error (402): {resp.text[:300]}")
            if resp.status_code == 429:
                raise QuotaExceededError(f"Custom API quota/rate exceeded (429): {resp.text[:300]}")
            if resp.status_code >= 500:
                raise RecoverableProviderError(f"Custom API server error ({resp.status_code}).")
            if resp.status_code >= 400:
                raise PermanentProviderError(f"Custom API error ({resp.status_code}): {resp.text[:300]}")

            data = resp.json()
            remote_id = data.get("job_id")
            video_url = data.get("video_url")
            status_url = data.get("status_url") or (f"{self.base_url}/jobs/{remote_id}" if remote_id else None)

            elapsed = 0.0
            while not video_url:
                if cancel_event.is_set():
                    raise asyncio.CancelledError("Custom API generation cancelled.")
                if not status_url:
                    raise PermanentProviderError("Custom API response missing both video_url and job_id/status_url.")
                if elapsed >= self.timeout_sec:
                    raise RecoverableProviderError(f"Custom API job timed out after {self.timeout_sec:.0f}s.")
                await asyncio.sleep(self.poll_interval_sec)
                elapsed += self.poll_interval_sec
                try:
                    poll = await client.get(status_url, headers=headers)
                except httpx.HTTPError as exc:
                    raise RecoverableProviderError(f"Custom API poll network error: {exc}") from exc
                if poll.status_code >= 500:
                    raise RecoverableProviderError(f"Custom API poll server error ({poll.status_code}).")
                pdata = poll.json()
                st = str(pdata.get("status", "")).lower()
                if st in ("completed", "succeeded", "done"):
                    video_url = pdata.get("video_url")
                elif st in ("failed", "error"):
                    raise PermanentProviderError(f"Custom API job failed: {pdata.get('error', 'unknown')}")

            request.output_path.parent.mkdir(parents=True, exist_ok=True)
            dl = await client.get(video_url, follow_redirects=True, timeout=120.0)
            dl.raise_for_status()
            request.output_path.write_bytes(dl.content)

        info = probe_media(request.output_path)
        if not info.valid or not info.has_video:
            raise RecoverableProviderError(f"Downloaded clip failed verification: {info.error}")

        return GenerationResult(
            clip_path=request.output_path,
            remote_job_id=str(remote_id) if remote_id else None,
            actual_duration=info.duration,
            metadata={"provider": self._caps.provider_id},
        )
