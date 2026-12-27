"""Modular video generation provider adapters."""

from zack_video_gen.providers.base import (
    AuthenticationError,
    BillingError,
    GenerationRequest,
    GenerationResult,
    PermanentProviderError,
    ProviderCapabilities,
    ProviderError,
    QuotaExceededError,
    RecoverableProviderError,
    VideoProviderAdapter,
)
from zack_video_gen.providers.custom_http_provider import CustomHTTPProviderAdapter
from zack_video_gen.providers.local_demo_provider import LocalDemoProviderAdapter
from zack_video_gen.providers.registry import ProviderRegistry
from zack_video_gen.providers.runway_provider import RunwayProviderAdapter
from zack_video_gen.providers.veo_provider import VeoProviderAdapter

__all__ = [
    "AuthenticationError",
    "BillingError",
    "CustomHTTPProviderAdapter",
    "GenerationRequest",
    "GenerationResult",
    "LocalDemoProviderAdapter",
    "PermanentProviderError",
    "ProviderCapabilities",
    "ProviderError",
    "ProviderRegistry",
    "QuotaExceededError",
    "RecoverableProviderError",
    "RunwayProviderAdapter",
    "VeoProviderAdapter",
    "VideoProviderAdapter",
]
