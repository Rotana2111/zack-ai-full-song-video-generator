"""Provider registry and factory separating cloud API adapters and Local Demo Mode."""

from __future__ import annotations

from typing import Dict, List

from zack_video_gen.config import AppConfig
from zack_video_gen.providers.base import ProviderCapabilities, VideoProviderAdapter
from zack_video_gen.providers.custom_http_provider import CustomHTTPProviderAdapter
from zack_video_gen.providers.local_demo_provider import LocalDemoProviderAdapter
from zack_video_gen.providers.runway_provider import RunwayProviderAdapter
from zack_video_gen.providers.veo_provider import VeoProviderAdapter


class ProviderRegistry:
    """Instantiates and inspects supported video generation provider adapters."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def create(self, provider_id: str, prefer_gpu: bool = True) -> VideoProviderAdapter:
        pid = provider_id.strip().lower()
        if pid == "google_veo":
            return VeoProviderAdapter(api_key=self.config.get_secret("GEMINI_API_KEY"))
        if pid == "runway_gen4":
            return RunwayProviderAdapter(api_key=self.config.get_secret("RUNWAY_API_KEY"))
        if pid == "custom_http":
            return CustomHTTPProviderAdapter(
                base_url=self.config.get_secret("CUSTOM_VIDEO_API_URL"),
                api_key=self.config.get_secret("CUSTOM_VIDEO_API_KEY"),
            )
        if pid == "local_demo":
            return LocalDemoProviderAdapter(prefer_gpu=prefer_gpu)
        raise ValueError(f"Unknown video provider: {provider_id}")

    def list_all(self, prefer_gpu: bool = True) -> List[VideoProviderAdapter]:
        return [
            self.create("google_veo", prefer_gpu=prefer_gpu),
            self.create("runway_gen4", prefer_gpu=prefer_gpu),
            self.create("custom_http", prefer_gpu=prefer_gpu),
            self.create("local_demo", prefer_gpu=prefer_gpu),
        ]

    def get_capabilities_map(self) -> Dict[str, ProviderCapabilities]:
        return {adapter.capabilities.provider_id: adapter.capabilities for adapter in self.list_all()}
