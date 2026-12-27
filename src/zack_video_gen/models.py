"""Core strongly-typed domain models for the full-song video generation pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProjectStatus(str, Enum):
    CREATED = "created"
    ANALYZING = "analyzing"
    PLANNING = "planning"
    GENERATING = "generating"
    ASSEMBLING = "assembling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INCOMPLETE = "incomplete"


class JobStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class PipelineStage(str, Enum):
    IDLE = "Idle"
    AUDIO_ANALYSIS = "Analyzing Audio"
    STORYBOARDING = "Planning Storyboard & Continuity"
    SCENE_GENERATION = "Generating Video Scenes"
    CLIP_VERIFICATION = "Verifying Generated Clips"
    ASSEMBLY = "Assembling & Synchronizing Video"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


@dataclass
class MusicalSection:
    index: int
    label: str  # intro, verse, chorus, bridge, drop, outro
    start_time: float
    end_time: float
    avg_energy: float
    peak_energy: float
    dominant_mood: str = ""

    @property
    def duration(self) -> float:
        return max(0.0, self.end_time - self.start_time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MusicalSection":
        return cls(**data)


@dataclass
class MusicalEvent:
    timestamp: float
    event_type: str  # drop, peak, transition, beat_accent, vocal_entry, breakdown
    intensity: float
    description: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MusicalEvent":
        return cls(**data)


@dataclass
class VocalInterval:
    start_time: float
    end_time: float
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VocalInterval":
        return cls(**data)


@dataclass
class AudioAnalysis:
    audio_path: str
    audio_hash: str
    duration: float
    sample_rate: int
    bpm: float
    beats: List[float] = field(default_factory=list)
    downbeats: List[float] = field(default_factory=list)
    sections: List[MusicalSection] = field(default_factory=list)
    drops: List[float] = field(default_factory=list)
    energy_times: List[float] = field(default_factory=list)
    energy_curve: List[float] = field(default_factory=list)
    waveform_preview: List[float] = field(default_factory=list)
    vocal_intervals: List[VocalInterval] = field(default_factory=list)
    musical_events: List[MusicalEvent] = field(default_factory=list)
    estimated_genre_feel: str = "Modern Pop / Electronic"
    key_signature: str = "C minor"

    def energy_at(self, timestamp: float) -> float:
        if not self.energy_times or not self.energy_curve:
            return 0.5
        if timestamp <= self.energy_times[0]:
            return self.energy_curve[0]
        if timestamp >= self.energy_times[-1]:
            return self.energy_curve[-1]
        # Binary search for closest timestamp
        lo, hi = 0, len(self.energy_times) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self.energy_times[mid] < timestamp:
                lo = mid + 1
            else:
                hi = mid
        return self.energy_curve[lo]

    def section_at(self, timestamp: float) -> Optional[MusicalSection]:
        for sec in self.sections:
            if sec.start_time <= timestamp <= sec.end_time:
                return sec
        return self.sections[-1] if self.sections else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "audio_path": self.audio_path,
            "audio_hash": self.audio_hash,
            "duration": self.duration,
            "sample_rate": self.sample_rate,
            "bpm": self.bpm,
            "beats": self.beats,
            "downbeats": self.downbeats,
            "sections": [s.to_dict() for s in self.sections],
            "drops": self.drops,
            "energy_times": self.energy_times,
            "energy_curve": self.energy_curve,
            "waveform_preview": self.waveform_preview,
            "vocal_intervals": [v.to_dict() for v in self.vocal_intervals],
            "musical_events": [e.to_dict() for e in self.musical_events],
            "estimated_genre_feel": self.estimated_genre_feel,
            "key_signature": self.key_signature,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AudioAnalysis":
        return cls(
            audio_path=data["audio_path"],
            audio_hash=data["audio_hash"],
            duration=float(data["duration"]),
            sample_rate=int(data["sample_rate"]),
            bpm=float(data["bpm"]),
            beats=[float(b) for b in data.get("beats", [])],
            downbeats=[float(b) for b in data.get("downbeats", [])],
            sections=[MusicalSection.from_dict(s) for s in data.get("sections", [])],
            drops=[float(d) for d in data.get("drops", [])],
            energy_times=[float(t) for t in data.get("energy_times", [])],
            energy_curve=[float(e) for e in data.get("energy_curve", [])],
            waveform_preview=[float(w) for w in data.get("waveform_preview", [])],
            vocal_intervals=[VocalInterval.from_dict(v) for v in data.get("vocal_intervals", [])],
            musical_events=[MusicalEvent.from_dict(e) for e in data.get("musical_events", [])],
            estimated_genre_feel=data.get("estimated_genre_feel", "Modern Pop / Electronic"),
            key_signature=data.get("key_signature", "C minor"),
        )


@dataclass
class VideoStyleConfig:
    theme_title: str = "Neon Midnight Odyssey"
    visual_style: str = "Cinematic Anamorphic Neo-Noir"
    character_description: str = "A stylish solo protagonist in a dark tailored reflective jacket with subtle neon trim"
    clothing_details: str = "Matte black structured jacket, silver pendant, dark boots"
    primary_location: str = "Rain-slicked futuristic metropolis rooftops and glowing avenue tunnels"
    lighting_style: str = "Volumetric cyan and amber rim lighting with soft atmospheric haze"
    color_grading: str = "Teal and warm gold filmic LUT, deep contrast, subtle halation"
    camera_language: str = "35mm anamorphic lens, smooth gimbal tracking, dramatic push-ins on chorus"
    aspect_ratio: str = "16:9"
    creative_notes: str = ""
    reference_image_paths: List[str] = field(default_factory=list)
    strict_frame_chaining: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "VideoStyleConfig":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class ContinuityBible:
    character_sheet: str
    wardrobe_spec: str
    location_bible: str
    lighting_spec: str
    cinematic_style: str
    color_grading_lut: str
    palette_hex: List[str] = field(default_factory=lambda: ["#0B132B", "#1C2541", "#3A86FF", "#FF006E", "#FFBE0B"])
    reference_images: List[str] = field(default_factory=list)
    continuity_anchor_prompt: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContinuityBible":
        return cls(**data)


@dataclass
class ScenePlan:
    scene_index: int
    start_time: float
    end_time: float
    target_duration: float
    requested_provider_duration: float
    section_label: str
    energy_level: float
    has_drop: bool
    has_vocals: bool
    title: str
    visual_prompt: str
    camera_motion: str
    lighting_cue: str
    transition_in: str = "cut"  # cut, fade, dissolve, wipeleft, zoomin
    color_accent_hex: str = "#3A86FF"
    subtitle_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScenePlan":
        return cls(**data)


@dataclass
class SceneJob:
    job_id: str
    project_id: str
    scene_index: int
    provider_id: str
    status: JobStatus = JobStatus.PENDING
    prompt: str = ""
    start_time: float = 0.0
    end_time: float = 0.0
    target_duration: float = 5.0
    requested_duration: float = 5.0
    section_label: str = "verse"
    energy_level: float = 0.5
    camera_motion: str = "push_in"
    transition_in: str = "cut"
    color_accent_hex: str = "#3A86FF"
    subtitle_text: str = ""
    remote_job_id: Optional[str] = None
    output_clip_path: Optional[str] = None
    thumbnail_path: Optional[str] = None
    last_frame_path: Optional[str] = None
    reference_image_path: Optional[str] = None
    attempts: int = 0
    max_attempts: int = 4
    error_message: str = ""
    error_category: str = ""  # recoverable, quota, billing, auth, permanent
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SceneJob":
        copied = dict(data)
        copied["status"] = JobStatus(copied["status"])
        return cls(**copied)


@dataclass
class ExportSettings:
    width: int = 1280
    height: int = 720
    fps: int = 30
    video_bitrate: str = "8M"
    audio_bitrate: str = "320k"
    prefer_gpu: bool = True
    enable_transitions: bool = True
    transition_duration: float = 0.35
    enable_motion_effects: bool = True
    enable_audio_reactive: bool = True
    enable_subtitles: bool = False
    lyrics_text: str = ""
    lyrics_srt_path: str = ""
    demo_watermark: bool = True
    output_filename: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ExportSettings":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class ProjectRecord:
    project_id: str
    name: str
    audio_path: str
    audio_hash: str
    provider_id: str
    status: ProjectStatus = ProjectStatus.CREATED
    style_config: VideoStyleConfig = field(default_factory=VideoStyleConfig)
    export_settings: ExportSettings = field(default_factory=ExportSettings)
    continuity_bible: Optional[ContinuityBible] = None
    final_video_path: Optional[str] = None
    total_scenes: int = 0
    completed_scenes: int = 0
    failed_scenes: int = 0
    error_message: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass
class PipelineProgress:
    project_id: str
    stage: PipelineStage
    overall_percent: float
    total_scenes: int
    completed_scenes: int
    failed_scenes: int
    pending_scenes: int
    running_scenes: int
    message: str
    current_scene_index: Optional[int] = None
    is_demo_mode: bool = False
