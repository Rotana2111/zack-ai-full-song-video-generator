"""Runway Gen-3 / Gen-4 compatible REST video-generation adapter.

Requires `RUNWAY_API_KEY` with paid Runway API credits.
"""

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


class RunwayProviderAdapter(VideoProviderAdapter):
    """Async REST adapter for Runway Gen-3/Gen-4 video generation API."""

    BASE_URL = "https://api.dev.runwayml.com/v1"

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "gen4_turbo",
        poll_interval_sec: float = 5.0,
        timeout_sec: float = 600.0,
    ) -> None:
        self.api_key = api_key.strip()
        self.model_name = model_name
        self.poll_interval_sec = poll_interval_sec
        self.timeout_sec = timeout_sec
        self._caps = ProviderCapabilities(
            provider_id="runway_gen4",
            display_name="Runway Gen-4 / Gen-3 API",
            description="Cloud AI video generation via Runway API (5s & 10s clips; requires RUNWAY_API_KEY and paid credits).",
            max_duration=10.0,
            min_duration=5.0,
            supported_durations=[5.0, 10.0],
            max_concurrency=2,
            supports_image_to_video=True,
            supports_reference_images=True,
            requires_api_key=True,
            api_key_env_name="RUNWAY_API_KEY",
            requires_paid_credits=True,
            is_demo_mode=False,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._caps

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _raise_for_http_status(self, resp: httpx.Response) -> None:
        if resp.status_code < 400:
            return
        body = resp.text[:400]
        if resp.status_code in (401, 403):
            raise AuthenticationError(f"Runway authentication failed ({resp.status_code}): {body}")
        if resp.status_code == 402 or "credit" in body.lower() or "billing" in body.lower():
            raise BillingError(f"Runway insufficient credits / billing error ({resp.status_code}): {body}")
        if resp.status_code == 429:
            if "quota" in body.lower():
                raise QuotaExceededError(f"Runway API quota exceeded: {body}")
            raise RecoverableProviderError(f"Runway rate limited (429): {body}")
        if resp.status_code >= 500:
            raise RecoverableProviderError(f"Runway server error ({resp.status_code}): {body}")
        raise PermanentProviderError(f"Runway request rejected ({resp.status_code}): {body}")

    def _encode_image_data_uri(self, path: Path) -> str:
        ext = path.suffix.lower().lstrip(".")
        mime = "image/png" if ext == "png" else "image/jpeg"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"

    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        if not self.api_key:
            raise AuthenticationError(
                "RUNWAY_API_KEY is not configured. Add your Runway API key in settings or switch to Local / Demo Mode."
            )

        duration_val = 10 if request.duration > 5.5 else 5
        ratio = "1280:720" if request.aspect_ratio == "16:9" else "720:1280"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Runway-Version": "2024-11-06",
            "Content-Type": "application/json",
        }

        use_i2v = bool(request.reference_image_path and Path(request.reference_image_path).exists())
        endpoint = f"{self.BASE_URL}/image_to_video" if use_i2v else f"{self.BASE_URL}/text_to_video"
        payload = {
            "model": self.model_name,
            "promptText": request.prompt[:950],
            "duration": duration_val,
            "ratio": ratio,
        }
        if use_i2v and request.reference_image_path:
            payload["promptImage"] = self._encode_image_data_uri(Path(request.reference_image_path))

        async with httpx.AsyncClient(timeout=60.0) as client:
            if status_cb:
                status_cb(f"Submitting Scene {request.scene_index + 1} to Runway ({duration_val}s)...")
            try:
                resp = await client.post(endpoint, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                raise RecoverableProviderError(f"Network error contacting Runway: {exc}") from exc

            self._raise_for_http_status(resp)
            task_id = resp.json().get("id")
            if not task_id:
                raise PermanentProviderError("Runway API did not return a task ID.")

            elapsed = 0.0
            output_url = None
            while True:
                if cancel_event.is_set():
                    raise asyncio.CancelledError("Runway generation cancelled.")
                if elapsed >= self.timeout_sec:
                    raise RecoverableProviderError(f"Runway task {task_id} timed out after {self.timeout_sec:.0f}s.")

                await asyncio.sleep(self.poll_interval_sec)
                elapsed += self.poll_interval_sec

                try:
                    poll_resp = await client.get(f"{self.BASE_URL}/tasks/{task_id}", headers=headers)
                except httpx.HTTPError as exc:
                    raise RecoverableProviderError(f"Network error polling Runway task: {exc}") from exc

                self._raise_for_http_status(poll_resp)
                data = poll_resp.json()
                status = str(data.get("status", "")).upper()

                if status_cb:
                    status_cb(f"Runway Scene {request.scene_index + 1}: {status} ({elapsed:.0f}s)...")

                if status == "SUCCEEDED":
                    outputs = data.get("output") or []
                    if not outputs:
                        raise PermanentProviderError("Runway task succeeded but returned no video URL.")
                    output_url = outputs[0]
                    break
                if status in ("FAILED", "CANCELLED"):
                    reason = data.get("failure") or data.get("failureCode") or "Unknown Runway error"
                    raise PermanentProviderError(f"Runway task {task_id} {status}: {reason}")

            # Download final MP4
            request.output_path.parent.mkdir(parents=True, exist_ok=True)
            if status_cb:
                status_cb(f"Downloading Runway Scene {request.scene_index + 1}...")
            try:
                dl = await client.get(output_url, follow_redirects=True, timeout=120.0)
                dl.raise_for_status()
                request.output_path.write_bytes(dl.content)
            except Exception as exc:
                raise RecoverableProviderError(f"Failed downloading Runway clip: {exc}") from exc

        info = probe_media(request.output_path)
        if not info.valid or not info.has_video:
            raise RecoverableProviderError(f"Downloaded Runway clip failed verification: {info.error}")

        return GenerationResult(
            clip_path=request.output_path,
            remote_job_id=task_id,
            actual_duration=info.duration,
            metadata={"provider": self._caps.provider_id, "model": self.model_name},
        )
