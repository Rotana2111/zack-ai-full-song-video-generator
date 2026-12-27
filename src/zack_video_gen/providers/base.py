"""Abstract interface, capabilities, and typed errors for video generation providers."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class ProviderError(Exception):
    """Base exception for video-generation provider errors."""

    category: str = "permanent"
    retryable: bool = False

    def __init__(self, message: str, *, category: Optional[str] = None, retryable: Optional[bool] = None) -> None:
        super().__init__(message)
        if category is not None:
            self.category = category
        if retryable is not None:
            self.retryable = retryable


class RecoverableProviderError(ProviderError):
    category = "recoverable"
    retryable = True


class QuotaExceededError(ProviderError):
    category = "quota"
    retryable = False


class BillingError(ProviderError):
    category = "billing"
    retryable = False


class AuthenticationError(ProviderError):
    category = "auth"
    retryable = False


class PermanentProviderError(ProviderError):
    category = "permanent"
    retryable = False


@dataclass(frozen=True)
class ProviderCapabilities:
    provider_id: str
    display_name: str
    description: str
    max_duration: float
    min_duration: float
    supported_durations: List[float]
    max_concurrency: int
    supports_image_to_video: bool
    supports_reference_images: bool
    requires_api_key: bool
    api_key_env_name: str = ""
    requires_paid_credits: bool = True
    is_demo_mode: bool = False


@dataclass
class GenerationRequest:
    scene_index: int
    prompt: str
    duration: float
    width: int
    height: int
    fps: int
    aspect_ratio: str
    output_path: Path
    reference_image_path: Optional[Path] = None
    style_reference_paths: List[Path] = field(default_factory=list)
    section_label: str = "verse"
    energy_level: float = 0.5
    bpm: float = 120.0
    beat_times: List[float] = field(default_factory=list)
    camera_motion: str = "slow_dolly_in"
    color_accent_hex: str = "#3A86FF"
    palette_hex: List[str] = field(default_factory=lambda: ["#0B132B", "#1C2541", "#3A86FF", "#FF006E", "#FFBE0B"])
    scene_title: str = ""
    demo_watermark: bool = True


@dataclass
class GenerationResult:
    clip_path: Path
    remote_job_id: Optional[str] = None
    actual_duration: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


class VideoProviderAdapter(ABC):
    """Base contract for every video generation provider integration."""

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Return exact duration, concurrency, and feature limits of this provider."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required credentials/endpoints are present."""

    def configuration_help(self) -> str:
        cap = self.capabilities
        if not cap.requires_api_key:
            return "Ready to run locally with no API key required."
        return (
            f"Requires {cap.api_key_env_name} "
            f"({'paid API credits required' if cap.requires_paid_credits else 'API key required'})."
        )

    @abstractmethod
    async def generate_scene(
        self,
        request: GenerationRequest,
        cancel_event: asyncio.Event,
        status_cb: Optional[Callable[[str], None]] = None,
    ) -> GenerationResult:
        """Generate one video scene asynchronously and save the MP4 clip to request.output_path."""
