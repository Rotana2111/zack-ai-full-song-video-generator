"""Main PySide6 desktop studio window for ZACK AI FULL SONG VIDEO GENERATOR.

Provides all 9 required studio sections with non-blocking background execution
and a single-action automated audio-to-complete-music-video pipeline.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from zack_video_gen import __app_name__, __version__
from zack_video_gen.assembly.ffmpeg_utils import detect_best_h264_encoder, find_ffmpeg, probe_media
from zack_video_gen.audio.analyzer import AudioAnalyzer
from zack_video_gen.config import AppConfig
from zack_video_gen.database import ProjectDatabase
from zack_video_gen.models import (
    AudioAnalysis,
    ExportSettings,
    JobStatus,
    PipelineProgress,
    PipelineStage,
    ProjectRecord,
    ProjectStatus,
    SceneJob,
    VideoStyleConfig,
)
from zack_video_gen.pipeline.orchestrator import PipelineOrchestrator
from zack_video_gen.providers.registry import ProviderRegistry
from zack_video_gen.ui.theme import STUDIO_DARK_QSS
from zack_video_gen.ui.widgets import TimelineWidget, VideoPlayerWidget, WaveformWidget
from zack_video_gen.ui.worker import AudioAnalysisWorker, PipelineWorker

STYLE_PRESETS: Dict[str, Dict[str, str]] = {
    "Neon Midnight Odyssey (Neo-Noir)": {
        "visual_style": "Cinematic Anamorphic Neo-Noir",
        "character": "A stylish solo protagonist in a dark tailored reflective jacket with subtle neon trim",
        "clothing": "Matte black structured jacket, silver pendant, dark boots",
        "location": "Rain-slicked futuristic metropolis rooftops and glowing avenue tunnels",
        "lighting": "Volumetric cyan and amber rim lighting with soft atmospheric haze",
        "grading": "Teal and warm gold filmic LUT, deep contrast, subtle halation",
        "camera": "35mm anamorphic lens, smooth gimbal tracking, dramatic push-ins on chorus",
    },
    "Cyberpunk Synthwave Highway": {
        "visual_style": "Hyper-detailed Cyberpunk Synthwave Cinema",
        "character": "A charismatic synth-rider wearing sleek visor shades and a glowing cyber-jacket",
        "clothing": "Deep indigo leather moto jacket with magenta fiber-optic seams",
        "location": "Elevated neon highway winding through towering holographic skyscrapers at night",
        "lighting": "Electric magenta, turquoise laser beams, wet asphalt specular reflections",
        "grading": "High-saturation cyberpunk purple-cyan film grade, crisp blacks",
        "camera": "Low-angle tracking drone shots, kinetic whip pans on beat drops",
    },
    "Golden Hour Desert Horizon": {
        "visual_style": "35mm Kodak Vision3 Warm Cinematic Film",
        "character": "An expressive indie artist walking across sunlit dunes at dusk",
        "clothing": "Flowing sand-toned linen coat over dark minimal attire",
        "location": "Vast golden desert ridges, salt flats, and warm twilight skies",
        "lighting": "Natural backlit golden-hour sun flare with soft dust motes",
        "grading": "Warm amber highlights, rich sepia shadows, fine organic film grain",
        "camera": "Steadicam sweeping arcs, intimate shallow depth-of-field close-ups",
    },
    "Dreamy Ethereal Ocean Mist": {
        "visual_style": "Surreal Dreamcore Fine-Art Cinematography",
        "character": "A serene figure drifting along a glowing bioluminescent shoreline",
        "clothing": "Iridescent pale silver overcoat catching ocean breeze",
        "location": "Moonlit misty cliffs and mirror-calm reflective ocean waters",
        "lighting": "Soft moonlight, pastel violet and aqua ambient glow",
        "grading": "Soft dreamy contrast, pastel teal and lavender color harmony",
        "camera": "Floating slow-motion crane glides and gentle dolly push-ins",
    },
    "Arena Rock Crimson Fire": {
        "visual_style": "High-Impact Concert Film & Gritty Music Video",
        "character": "An energetic performer silhouetted against towering stage lighting rigs",
        "clothing": "Distressed black leather jacket, dark denim, metallic rings",
        "location": "Industrial warehouse stage with atmospheric smoke and fiery sparks",
        "lighting": "Intense crimson backlights, strobe flashes, warm tungsten beams",
        "grading": "High-contrast crimson and ember orange grade with gritty texture",
        "camera": "Dynamic handheld energy, fast orbit pushes synced to drum hits",
    },
}


class AudioDropZone(QFrame):
    """Drag-and-drop card for uploading a single MP3/WAV audio file."""

    def __init__(self, on_file_selected, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.on_file_selected = on_file_selected
        self.setAcceptDrops(True)
        self.setObjectName("Card")
        self.setMinimumHeight(145)
        self.setStyleSheet(
            "QFrame#Card { border: 2px dashed #2E4570; border-radius: 12px; background-color: #11192B; }"
            "QFrame#Card:hover { border-color: #00D4FF; background-color: #152138; }"
        )

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(8)

        self.title_lbl = QLabel("Drop ONE Audio File Here (MP3 / WAV / FLAC / M4A)")
        self.title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #F0F6FF;")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title_lbl)

        self.sub_lbl = QLabel("No manual 'Next' steps — upload once and produce the complete synchronized MP4 automatically.")
        self.sub_lbl.setStyleSheet("color: #8EA1C2; font-size: 12px;")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.sub_lbl)

        self.browse_btn = QPushButton("Browse Audio File...")
        self.browse_btn.setFixedWidth(210)
        self.browse_btn.clicked.connect(self._browse)
        layout.addWidget(self.browse_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    def _browse(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Song Audio File",
            "",
            "Audio Files (*.mp3 *.wav *.flac *.m4a *.ogg);;All Files (*.*)",
        )
        if file_path:
            self.on_file_selected(file_path)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        if urls:
            local = urls[0].toLocalFile()
            if local and Path(local).is_file():
                self.on_file_selected(local)


class MainWindow(QMainWindow):
    """Primary desktop window hosting all 9 production sections."""

    NAV_ITEMS = [
        "1. Upload Audio",
        "2. Audio Analysis",
        "3. Video Style",
        "4. Scene Generation",
        "5. Production Progress",
        "6. Timeline Preview",
        "7. Final Video Preview",
        "8. Export Settings",
        "9. Project History",
    ]

    def __init__(self, config: Optional[AppConfig] = None) -> None:
        super().__init__()
        self.config = config or AppConfig()
        self.db = ProjectDatabase(self.config.db_path)
        self.registry = ProviderRegistry(self.config)
        self.orchestrator = PipelineOrchestrator(self.config, self.db, self.registry)
        self.analyzer = AudioAnalyzer(db=self.db)

        self.current_audio_path: Optional[str] = None
        self.current_analysis: Optional[AudioAnalysis] = None
        self.current_project_id: Optional[str] = None
        self._analysis_worker: Optional[AudioAnalysisWorker] = None
        self._pipeline_worker: Optional[PipelineWorker] = None

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1380, 860)
        self.setMinimumSize(1100, 720)
        self.setStyleSheet(STUDIO_DARK_QSS)

        self._build_ui()
        self._load_saved_secrets_into_ui()
        self._refresh_provider_info()
        self._refresh_history_table()

    # =========================================================================
    # UI CONSTRUCTION
    # =========================================================================

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---- Left Navigation Sidebar ----
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(250)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 16)
        sb_layout.setSpacing(10)

        app_title = QLabel("ZACK AI STUDIO")
        app_title.setObjectName("AppTitle")
        sb_layout.addWidget(app_title)

        app_sub = QLabel(f"Full Song Video Generator v{__version__}")
        app_sub.setObjectName("AppSubtitle")
        sb_layout.addWidget(app_sub)

        self.nav_list = QListWidget()
        self.nav_list.setObjectName("NavList")
        for label in self.NAV_ITEMS:
            self.nav_list.addItem(QListWidgetItem(label))
        self.nav_list.setCurrentRow(0)
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        sb_layout.addWidget(self.nav_list, stretch=1)

        # Quick status card in sidebar
        sb_status = QFrame()
        sb_status.setObjectName("Card")
        sbs_layout = QVBoxLayout(sb_status)
        sbs_layout.setContentsMargins(10, 10, 10, 10)
        sbs_layout.setSpacing(4)

        self.sidebar_stage_lbl = QLabel("Stage: Idle")
        self.sidebar_stage_lbl.setStyleSheet("font-weight: 700; color: #00D4FF; font-size: 12px;")
        self.sidebar_stage_lbl.setWordWrap(True)
        sbs_layout.addWidget(self.sidebar_stage_lbl)

        self.sidebar_progress = QProgressBar()
        self.sidebar_progress.setRange(0, 100)
        self.sidebar_progress.setValue(0)
        self.sidebar_progress.setFixedHeight(18)
        sbs_layout.addWidget(self.sidebar_progress)

        encoder = detect_best_h264_encoder(prefer_gpu=True)
        ffmpeg_ok = find_ffmpeg() is not None
        hw_lbl = QLabel(f"FFmpeg: {'Ready' if ffmpeg_ok else 'Missing'} | Enc: {encoder}")
        hw_lbl.setStyleSheet("color: #7E90B0; font-size: 11px;")
        sbs_layout.addWidget(hw_lbl)

        sb_layout.addWidget(sb_status)
        root_layout.addWidget(sidebar)

        # ---- Main Stacked Pages ----
        self.pages = QStackedWidget()
        root_layout.addWidget(self.pages, stretch=1)

        self.pages.addWidget(self._build_page_upload())
        self.pages.addWidget(self._build_page_analysis())
        self.pages.addWidget(self._build_page_style())
        self.pages.addWidget(self._build_page_generation())
        self.pages.addWidget(self._build_page_progress())
        self.pages.addWidget(self._build_page_timeline())
        self.pages.addWidget(self._build_page_final_preview())
        self.pages.addWidget(self._build_page_export())
        self.pages.addWidget(self._build_page_history())

    def _wrap_scroll(self, widget: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def _make_metric_card(self, title: str, initial: str = "—") -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("MetricTitle")
        v = QLabel(initial)
        v.setObjectName("MetricValue")
        lay.addWidget(t)
        lay.addWidget(v)
        return card, v

    # ---------------- 1. Upload Audio ----------------
    def _build_page_upload(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)

        hdr = QLabel("Upload Audio & Launch Full Auto Production")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        sub = QLabel(
            "Upload one MP3 or WAV track. Clicking Start Full Auto Production runs the entire pipeline "
            "end-to-end automatically: Audio Analysis → Storyboard → Scene Generation → Verification → FFmpeg Assembly → Final MP4."
        )
        sub.setObjectName("MutedText")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self.upload_demo_banner = QLabel(
            "LOCAL / DEMO MODE ACTIVE — No cloud video API key configured yet. "
            "You can generate a full beat-synced offline demo music video right now, or enter Gemini/Runway API keys in '4. Scene Generation'."
        )
        self.upload_demo_banner.setObjectName("DemoBanner")
        self.upload_demo_banner.setWordWrap(True)
        layout.addWidget(self.upload_demo_banner)

        self.drop_zone = AudioDropZone(self._on_audio_selected)
        layout.addWidget(self.drop_zone)

        # Uploaded audio summary card
        info_card = QGroupBox("Selected Audio Track")
        grid = QGridLayout(info_card)
        self.upload_file_lbl = QLabel("No file selected")
        self.upload_file_lbl.setStyleSheet("font-weight: 700; color: #FFFFFF;")
        self.upload_dur_lbl = QLabel("—")
        self.upload_codec_lbl = QLabel("—")
        self.upload_project_name = QLineEdit()
        self.upload_project_name.setPlaceholderText("Project name (defaults to audio filename)")

        grid.addWidget(QLabel("File:"), 0, 0)
        grid.addWidget(self.upload_file_lbl, 0, 1, 1, 3)
        grid.addWidget(QLabel("Duration:"), 1, 0)
        grid.addWidget(self.upload_dur_lbl, 1, 1)
        grid.addWidget(QLabel("Format:"), 1, 2)
        grid.addWidget(self.upload_codec_lbl, 1, 3)
        grid.addWidget(QLabel("Project Name:"), 2, 0)
        grid.addWidget(self.upload_project_name, 2, 1, 1, 3)
        layout.addWidget(info_card)

        # Quick provider selection right on landing page too
        quick_box = QGroupBox("Quick Pipeline Mode")
        qlay = QHBoxLayout(quick_box)
        qlay.addWidget(QLabel("Video Provider:"))
        self.quick_provider_combo = QComboBox()
        self.quick_provider_combo.addItem("Local / Demo Mode (Offline Procedural Engine)", "local_demo")
        self.quick_provider_combo.addItem("Google Veo (Gemini API — Paid Credits)", "google_veo")
        self.quick_provider_combo.addItem("Runway Gen-4 / Gen-3 API (Paid Credits)", "runway_gen4")
        self.quick_provider_combo.addItem("Custom Video API (REST)", "custom_http")
        self.quick_provider_combo.currentIndexChanged.connect(self._sync_provider_from_quick)
        qlay.addWidget(self.quick_provider_combo, stretch=1)

        self.analyze_only_btn = QPushButton("Analyze Audio Preview")
        self.analyze_only_btn.setEnabled(False)
        self.analyze_only_btn.clicked.connect(self._run_audio_analysis_only)
        qlay.addWidget(self.analyze_only_btn)
        layout.addWidget(quick_box)

        # Single HERO button — zero manual Next steps!
        self.start_full_btn = QPushButton("START FULL AUTO PRODUCTION (AUDIO → COMPLETE MP4)")
        self.start_full_btn.setObjectName("PrimaryHeroButton")
        self.start_full_btn.setEnabled(False)
        self.start_full_btn.clicked.connect(self._start_full_auto_production)
        layout.addWidget(self.start_full_btn)

        layout.addStretch()
        return self._wrap_scroll(page)

    # ---------------- 2. Audio Analysis ----------------
    def _build_page_analysis(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Audio Analysis & Musical Structure")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        kpi_row = QHBoxLayout()
        c1, self.ana_dur_val = self._make_metric_card("Duration")
        c2, self.ana_bpm_val = self._make_metric_card("BPM")
        c3, self.ana_key_val = self._make_metric_card("Key")
        c4, self.ana_beats_val = self._make_metric_card("Beats / Drops")
        c5, self.ana_genre_val = self._make_metric_card("Musical Feel")
        for c in (c1, c2, c3, c4, c5):
            kpi_row.addWidget(c)
        layout.addLayout(kpi_row)

        self.waveform_widget = WaveformWidget()
        layout.addWidget(self.waveform_widget)

        tables_row = QHBoxLayout()

        sec_box = QGroupBox("Detected Song Sections (Intro / Verse / Chorus / Bridge / Drop / Outro)")
        sec_lay = QVBoxLayout(sec_box)
        self.sections_table = QTableWidget(0, 5)
        self.sections_table.setHorizontalHeaderLabels(["Section", "Start", "End", "Energy", "Mood"])
        self.sections_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sections_table.setAlternatingRowColors(True)
        self.sections_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        sec_lay.addWidget(self.sections_table)
        tables_row.addWidget(sec_box, stretch=3)

        ev_box = QGroupBox("Key Musical Events & Vocal Intervals")
        ev_lay = QVBoxLayout(ev_box)
        self.events_table = QTableWidget(0, 3)
        self.events_table.setHorizontalHeaderLabels(["Time", "Type", "Details"])
        self.events_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.events_table.setAlternatingRowColors(True)
        self.events_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        ev_lay.addWidget(self.events_table)
        tables_row.addWidget(ev_box, stretch=2)

        layout.addLayout(tables_row, stretch=1)
        return page

    # ---------------- 3. Video Style ----------------
    def _build_page_style(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Video Style & Visual Continuity Bible")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Style Preset:"))
        self.style_preset_combo = QComboBox()
        for pname in STYLE_PRESETS:
            self.style_preset_combo.addItem(pname)
        self.style_preset_combo.currentTextChanged.connect(self._apply_style_preset)
        preset_row.addWidget(self.style_preset_combo, stretch=1)
        layout.addLayout(preset_row)

        form_box = QGroupBox("Continuity Lock Parameters (Preserved Across 100% of Scenes)")
        form = QFormLayout(form_box)
        form.setSpacing(10)

        self.theme_title_edit = QLineEdit("Neon Midnight Odyssey")
        self.visual_style_edit = QLineEdit()
        self.character_edit = QLineEdit()
        self.clothing_edit = QLineEdit()
        self.location_edit = QLineEdit()
        self.lighting_edit = QLineEdit()
        self.grading_edit = QLineEdit()
        self.camera_edit = QLineEdit()
        self.aspect_combo = QComboBox()
        self.aspect_combo.addItems(["16:9", "9:16", "1:1"])
        self.strict_chain_chk = QCheckBox(
            "Enable Strict Frame-to-Frame Visual Continuity (feeds Scene N-1's final OpenCV frame into Scene N)"
        )
        self.strict_chain_chk.setChecked(True)
        self.creative_notes_edit = QTextEdit()
        self.creative_notes_edit.setFixedHeight(72)
        self.creative_notes_edit.setPlaceholderText("Optional director notes, visual motifs, story arc...")

        form.addRow("Theme Title:", self.theme_title_edit)
        form.addRow("Cinematic Style:", self.visual_style_edit)
        form.addRow("Main Character:", self.character_edit)
        form.addRow("Consistent Clothing:", self.clothing_edit)
        form.addRow("Primary Location:", self.location_edit)
        form.addRow("Lighting Style:", self.lighting_edit)
        form.addRow("Color Grading:", self.grading_edit)
        form.addRow("Camera Language:", self.camera_edit)
        form.addRow("Aspect Ratio:", self.aspect_combo)
        form.addRow("", self.strict_chain_chk)
        form.addRow("Creative Notes:", self.creative_notes_edit)
        layout.addWidget(form_box)

        ref_box = QGroupBox("Reference Images (Character / Style Continuity Anchors)")
        ref_lay = QVBoxLayout(ref_box)
        self.ref_list = QListWidget()
        self.ref_list.setFixedHeight(90)
        ref_lay.addWidget(self.ref_list)
        ref_btns = QHBoxLayout()
        add_ref_btn = QPushButton("Add Reference Image...")
        add_ref_btn.clicked.connect(self._add_reference_image)
        rem_ref_btn = QPushButton("Remove Selected")
        rem_ref_btn.clicked.connect(self._remove_reference_image)
        ref_btns.addWidget(add_ref_btn)
        ref_btns.addWidget(rem_ref_btn)
        ref_btns.addStretch()
        ref_lay.addLayout(ref_btns)
        layout.addWidget(ref_box)

        self._apply_style_preset(self.style_preset_combo.currentText())
        layout.addStretch()
        return self._wrap_scroll(page)

    # ---------------- 4. Scene Generation ----------------
    def _build_page_generation(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Scene Generation, Providers & API Configuration")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        # Provider + capabilities box
        prov_box = QGroupBox("Video Generation Provider Adapter")
        prov_lay = QVBoxLayout(prov_box)

        row = QHBoxLayout()
        row.addWidget(QLabel("Active Provider:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItem("Local / Demo Mode (Offline Procedural Engine)", "local_demo")
        self.provider_combo.addItem("Google Veo (Gemini API — Paid Credits)", "google_veo")
        self.provider_combo.addItem("Runway Gen-4 / Gen-3 API (Paid Credits)", "runway_gen4")
        self.provider_combo.addItem("Custom Video API (REST)", "custom_http")
        self.provider_combo.currentIndexChanged.connect(self._sync_provider_from_gen)
        row.addWidget(self.provider_combo, stretch=1)
        prov_lay.addLayout(row)

        self.provider_info_lbl = QLabel("")
        self.provider_info_lbl.setWordWrap(True)
        self.provider_info_lbl.setStyleSheet("color: #B4C2D9; padding: 4px 0;")
        prov_lay.addWidget(self.provider_info_lbl)
        layout.addWidget(prov_box)

        # Secure API Keys box (stored in Windows Credential Manager, never hardcoded)
        keys_box = QGroupBox("API Keys (Stored Securely in Windows Credential Manager — Never Hardcoded)")
        kform = QFormLayout(keys_box)
        self.gemini_key_edit = QLineEdit()
        self.gemini_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_edit.setPlaceholderText("Used for Gemini AI Storyboarding & Google Veo (optional for Local Demo)")

        self.runway_key_edit = QLineEdit()
        self.runway_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.runway_key_edit.setPlaceholderText("Used for Runway Gen-4 / Gen-3 adapter (requires paid Runway credits)")

        self.custom_url_edit = QLineEdit()
        self.custom_url_edit.setPlaceholderText("e.g. http://localhost:8000/api/video")

        self.custom_key_edit = QLineEdit()
        self.custom_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.custom_key_edit.setPlaceholderText("Optional Bearer token for Custom Video API")

        kform.addRow("GEMINI_API_KEY:", self.gemini_key_edit)
        kform.addRow("RUNWAY_API_KEY:", self.runway_key_edit)
        kform.addRow("CUSTOM_VIDEO_API_URL:", self.custom_url_edit)
        kform.addRow("CUSTOM_VIDEO_API_KEY:", self.custom_key_edit)

        save_keys_btn = QPushButton("Save API Keys Securely")
        save_keys_btn.setObjectName("SuccessButton")
        save_keys_btn.clicked.connect(self._save_api_keys)
        kform.addRow("", save_keys_btn)
        layout.addWidget(keys_box)

        # Scene jobs queue table
        jobs_box = QGroupBox("Planned Scenes & Generation Queue")
        jlay = QVBoxLayout(jobs_box)

        jbtns = QHBoxLayout()
        self.preview_scene_btn = QPushButton("Preview Selected Scene")
        self.preview_scene_btn.clicked.connect(self._preview_selected_scene_from_table)
        self.retry_failed_btn_gen = QPushButton("Retry Failed Scenes")
        self.retry_failed_btn_gen.clicked.connect(self._retry_failed_scenes)
        jbtns.addWidget(self.preview_scene_btn)
        jbtns.addWidget(self.retry_failed_btn_gen)
        jbtns.addStretch()
        jlay.addLayout(jbtns)

        self.scenes_table = QTableWidget(0, 7)
        self.scenes_table.setHorizontalHeaderLabels(
            ["#", "Time Range", "Target Dur", "Section", "Status", "Attempts", "Prompt / Error"]
        )
        self.scenes_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.scenes_table.horizontalHeader().setStretchLastSection(True)
        self.scenes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.scenes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scenes_table.setAlternatingRowColors(True)
        self.scenes_table.setMinimumHeight(240)
        jlay.addWidget(self.scenes_table)
        layout.addWidget(jobs_box, stretch=1)

        return self._wrap_scroll(page)

    # ---------------- 5. Production Progress ----------------
    def _build_page_progress(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Live Automated Production Progress")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        self.prog_demo_banner = QLabel(
            "LOCAL / DEMO MODE — Generating procedural beat-synced video clips locally without cloud API calls."
        )
        self.prog_demo_banner.setObjectName("DemoBanner")
        self.prog_demo_banner.setVisible(False)
        layout.addWidget(self.prog_demo_banner)

        # Stage + Overall Progress bar
        stage_card = QFrame()
        stage_card.setObjectName("Card")
        sc_lay = QVBoxLayout(stage_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(8)

        self.stage_title_lbl = QLabel("Current Stage: Idle")
        self.stage_title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #00D4FF;")
        sc_lay.addWidget(self.stage_title_lbl)

        self.stage_msg_lbl = QLabel("Upload a song and press Start Full Auto Production to begin.")
        self.stage_msg_lbl.setWordWrap(True)
        self.stage_msg_lbl.setStyleSheet("color: #C4D2E8;")
        sc_lay.addWidget(self.stage_msg_lbl)

        self.overall_progress = QProgressBar()
        self.overall_progress.setRange(0, 100)
        self.overall_progress.setValue(0)
        self.overall_progress.setFormat("%p% Complete")
        sc_lay.addWidget(self.overall_progress)
        layout.addWidget(stage_card)

        # KPI Counters
        kpi_row = QHBoxLayout()
        c_tot, self.kpi_total_val = self._make_metric_card("Total Scenes", "0")
        c_done, self.kpi_done_val = self._make_metric_card("Completed", "0")
        c_pend, self.kpi_pending_val = self._make_metric_card("Pending / Active", "0")
        c_fail, self.kpi_failed_val = self._make_metric_card("Failed", "0")
        self.kpi_done_val.setStyleSheet("font-size: 22px; font-weight: 800; color: #6FF5C0;")
        self.kpi_failed_val.setStyleSheet("font-size: 22px; font-weight: 800; color: #FF758F;")
        for c in (c_tot, c_done, c_pend, c_fail):
            kpi_row.addWidget(c)
        layout.addLayout(kpi_row)

        # Control buttons: Cancel, Resume, Retry Failed
        ctrl_row = QHBoxLayout()
        self.cancel_btn = QPushButton("Cancel Production")
        self.cancel_btn.setObjectName("DangerButton")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_production)

        self.resume_btn = QPushButton("Resume Production")
        self.resume_btn.setObjectName("SuccessButton")
        self.resume_btn.setEnabled(False)
        self.resume_btn.clicked.connect(self._resume_production)

        self.retry_failed_btn = QPushButton("Retry Failed Scenes")
        self.retry_failed_btn.setEnabled(False)
        self.retry_failed_btn.clicked.connect(self._retry_failed_scenes)

        ctrl_row.addWidget(self.cancel_btn)
        ctrl_row.addWidget(self.resume_btn)
        ctrl_row.addWidget(self.retry_failed_btn)
        ctrl_row.addStretch()
        layout.addLayout(ctrl_row)

        # Live Production Log
        log_box = QGroupBox("Production Pipeline Activity Log")
        log_lay = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        log_lay.addWidget(self.log_view)
        layout.addWidget(log_box, stretch=1)

        return page

    # ---------------- 6. Timeline Preview ----------------
    def _build_page_timeline(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Timeline Preview & Individual Scene Inspector")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        hint = QLabel("Click any completed scene card below to inspect and preview its generated video clip.")
        hint.setObjectName("MutedText")
        layout.addWidget(hint)

        self.timeline_widget = TimelineWidget()
        self.timeline_widget.scene_selected.connect(self._preview_scene_by_index)
        layout.addWidget(self.timeline_widget)

        self.scene_player = VideoPlayerWidget("Individual Scene Preview")
        layout.addWidget(self.scene_player, stretch=1)

        return page

    # ---------------- 7. Final Video Preview ----------------
    def _build_page_final_preview(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Final Assembled Music Video Preview")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        self.final_meta_lbl = QLabel("No final MP4 exported yet. Complete a production run to preview here.")
        self.final_meta_lbl.setObjectName("MutedText")
        self.final_meta_lbl.setWordWrap(True)
        layout.addWidget(self.final_meta_lbl)

        self.final_player = VideoPlayerWidget("Complete Synchronized Music Video (Master Audio)")
        layout.addWidget(self.final_player, stretch=1)

        return page

    # ---------------- 8. Export Settings ----------------
    def _build_page_export(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Export, Assembly & Audio-Reactive Settings")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        vid_box = QGroupBox("Video & Hardware Encoding")
        vform = QFormLayout(vid_box)

        self.res_combo = QComboBox()
        self.res_combo.addItem("1280x720 (HD 720p — Balanced Speed & Quality)", (1280, 720))
        self.res_combo.addItem("1920x1080 (Full HD 1080p)", (1920, 1080))
        self.res_combo.addItem("854x480 (Fast 480p Draft)", (854, 480))

        self.fps_combo = QComboBox()
        self.fps_combo.addItem("30 FPS", 30)
        self.fps_combo.addItem("24 FPS (Cinematic)", 24)

        self.vbitrate_combo = QComboBox()
        self.vbitrate_combo.addItems(["8M", "12M", "16M", "5M"])

        self.abitrate_combo = QComboBox()
        self.abitrate_combo.addItems(["320k", "256k", "192k"])

        self.gpu_chk = QCheckBox(
            f"Enable GPU Hardware Acceleration (Detected: {detect_best_h264_encoder(prefer_gpu=True)})"
        )
        self.gpu_chk.setChecked(True)

        self.output_filename_edit = QLineEdit()
        self.output_filename_edit.setPlaceholderText("Optional custom output filename (e.g. my_music_video.mp4)")

        vform.addRow("Resolution:", self.res_combo)
        vform.addRow("Frame Rate:", self.fps_combo)
        vform.addRow("Video Bitrate:", self.vbitrate_combo)
        vform.addRow("Master Audio Quality:", self.abitrate_combo)
        vform.addRow("", self.gpu_chk)
        vform.addRow("Output Filename:", self.output_filename_edit)
        layout.addWidget(vid_box)

        fx_box = QGroupBox("Assembly Effects & Synchronization")
        fx_lay = QVBoxLayout(fx_box)
        self.transitions_chk = QCheckBox("Enable Beat-Synchronized Transitions (dissolves/fades + hard cuts on drops)")
        self.transitions_chk.setChecked(True)

        td_row = QHBoxLayout()
        td_row.addWidget(QLabel("Transition Duration (sec):"))
        self.trans_dur_spin = QDoubleSpinBox()
        self.trans_dur_spin.setRange(0.15, 0.80)
        self.trans_dur_spin.setSingleStep(0.05)
        self.trans_dur_spin.setValue(0.35)
        td_row.addWidget(self.trans_dur_spin)
        td_row.addStretch()

        self.motion_chk = QCheckBox("Enable Subtle Camera Motion Effects (Ken Burns pan/drift)")
        self.motion_chk.setChecked(True)

        self.reactive_chk = QCheckBox("Enable Audio-Reactive Visual Waveform Ribbon (driven by original master audio)")
        self.reactive_chk.setChecked(True)

        self.demo_wm_chk = QCheckBox("Show 'LOCAL DEMO MODE' label badge when running Local Demo Mode")
        self.demo_wm_chk.setChecked(True)

        fx_lay.addWidget(self.transitions_chk)
        fx_lay.addLayout(td_row)
        fx_lay.addWidget(self.motion_chk)
        fx_lay.addWidget(self.reactive_chk)
        fx_lay.addWidget(self.demo_wm_chk)
        layout.addWidget(fx_box)

        sub_box = QGroupBox("Subtitles / Lyrics Overlay (Optional)")
        sub_lay = QVBoxLayout(sub_box)
        self.subtitles_chk = QCheckBox("Burn Subtitles into Final Video")
        self.subtitles_chk.setChecked(False)
        sub_lay.addWidget(self.subtitles_chk)

        srt_row = QHBoxLayout()
        self.srt_path_edit = QLineEdit()
        self.srt_path_edit.setPlaceholderText("Optional .srt subtitle file path...")
        srt_browse = QPushButton("Browse .srt...")
        srt_browse.clicked.connect(self._browse_srt)
        srt_row.addWidget(self.srt_path_edit, stretch=1)
        srt_row.addWidget(srt_browse)
        sub_lay.addLayout(srt_row)

        self.lyrics_edit = QTextEdit()
        self.lyrics_edit.setFixedHeight(95)
        self.lyrics_edit.setPlaceholderText(
            "Or paste song lyrics (one line per phrase). Automatically timed across detected vocal intervals."
        )
        sub_lay.addWidget(self.lyrics_edit)
        layout.addWidget(sub_box)

        layout.addStretch()
        return self._wrap_scroll(page)

    # ---------------- 9. Project History ----------------
    def _build_page_history(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        hdr = QLabel("Project History (SQLite Resumable Projects)")
        hdr.setObjectName("SectionHeader")
        layout.addWidget(hdr)

        btns = QHBoxLayout()
        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_history_table)
        load_btn = QPushButton("Load Project")
        load_btn.clicked.connect(self._load_selected_history_project)
        res_btn = QPushButton("Resume Selected Project")
        res_btn.setObjectName("SuccessButton")
        res_btn.clicked.connect(self._resume_selected_history_project)
        open_btn = QPushButton("Open Project Folder")
        open_btn.clicked.connect(self._open_selected_history_folder)
        del_btn = QPushButton("Delete Project")
        del_btn.setObjectName("DangerButton")
        del_btn.clicked.connect(self._delete_selected_history_project)

        for b in (ref_btn, load_btn, res_btn, open_btn, del_btn):
            btns.addWidget(b)
        btns.addStretch()
        layout.addLayout(btns)

        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels(
            ["Project ID", "Name", "Provider", "Status", "Scenes", "Updated", "Final Video"]
        )
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.history_table.horizontalHeader().setStretchLastSection(True)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(True)
        layout.addWidget(self.history_table, stretch=1)

        return page

    # =========================================================================
    # INTERACTIONS & STATE SYNC
    # =========================================================================

    def _on_nav_changed(self, idx: int) -> None:
        if 0 <= idx < self.pages.count():
            self.pages.setCurrentIndex(idx)
            if idx == 8:
                self._refresh_history_table()

    def _apply_style_preset(self, preset_name: str) -> None:
        p = STYLE_PRESETS.get(preset_name)
        if not p:
            return
        self.theme_title_edit.setText(preset_name.split("(")[0].strip())
        self.visual_style_edit.setText(p["visual_style"])
        self.character_edit.setText(p["character"])
        self.clothing_edit.setText(p["clothing"])
        self.location_edit.setText(p["location"])
        self.lighting_edit.setText(p["lighting"])
        self.grading_edit.setText(p["grading"])
        self.camera_edit.setText(p["camera"])

    def _add_reference_image(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Reference Images",
            "",
            "Images (*.png *.jpg *.jpeg *.webp);;All Files (*.*)",
        )
        for f in files:
            if f:
                self.ref_list.addItem(f)

    def _remove_reference_image(self) -> None:
        for item in self.ref_list.selectedItems():
            self.ref_list.takeItem(self.ref_list.row(item))

    def _browse_srt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select SRT Subtitle File", "", "Subtitles (*.srt);;All Files (*.*)")
        if path:
            self.srt_path_edit.setText(path)
            self.subtitles_chk.setChecked(True)

    def _sync_provider_from_quick(self, idx: int) -> None:
        if self.provider_combo.currentIndex() != idx:
            self.provider_combo.setCurrentIndex(idx)
        self._refresh_provider_info()

    def _sync_provider_from_gen(self, idx: int) -> None:
        if self.quick_provider_combo.currentIndex() != idx:
            self.quick_provider_combo.setCurrentIndex(idx)
        self._refresh_provider_info()

    def _selected_provider_id(self) -> str:
        return str(self.provider_combo.currentData() or "local_demo")

    def _load_saved_secrets_into_ui(self) -> None:
        self.gemini_key_edit.setText(self.config.get_secret("GEMINI_API_KEY"))
        self.runway_key_edit.setText(self.config.get_secret("RUNWAY_API_KEY"))
        self.custom_url_edit.setText(self.config.get_secret("CUSTOM_VIDEO_API_URL"))
        self.custom_key_edit.setText(self.config.get_secret("CUSTOM_VIDEO_API_KEY"))

    def _save_api_keys(self) -> None:
        self.config.set_secret("GEMINI_API_KEY", self.gemini_key_edit.text(), persist=True)
        self.config.set_secret("RUNWAY_API_KEY", self.runway_key_edit.text(), persist=True)
        self.config.set_secret("CUSTOM_VIDEO_API_URL", self.custom_url_edit.text(), persist=True)
        self.config.set_secret("CUSTOM_VIDEO_API_KEY", self.custom_key_edit.text(), persist=True)
        self._refresh_provider_info()
        QMessageBox.information(
            self,
            "API Keys Saved",
            "API credentials have been stored securely in Windows Credential Manager (never saved in source code).",
        )

    def _refresh_provider_info(self) -> None:
        pid = self._selected_provider_id()
        adapter = self.registry.create(pid)
        caps = adapter.capabilities
        configured = adapter.is_configured()
        status_str = "CONFIGURED & READY" if configured else f"NOT CONFIGURED — {adapter.configuration_help()}"
        durs = ", ".join(f"{int(d)}s" for d in caps.supported_durations)
        self.provider_info_lbl.setText(
            f"<b>{caps.display_name}</b> — {caps.description}<br>"
            f"<b>Max Clip Duration:</b> {caps.max_duration:.0f}s | "
            f"<b>Supported Durations:</b> [{durs}] | "
            f"<b>Max Concurrency:</b> {caps.max_concurrency} | "
            f"<b>Image-to-Video Continuity:</b> {'Yes' if caps.supports_image_to_video else 'No'} | "
            f"<b>Status:</b> {status_str}"
        )
        self.upload_demo_banner.setVisible(caps.is_demo_mode)

    def _on_audio_selected(self, file_path: str) -> None:
        p = Path(file_path)
        if not p.exists():
            return
        self.current_audio_path = str(p.resolve())
        self.current_analysis = None
        info = probe_media(p)

        self.upload_file_lbl.setText(str(p))
        if not self.upload_project_name.text().strip():
            self.upload_project_name.setText(p.stem)
        if info.valid and info.duration > 0:
            mins = int(info.duration // 60)
            secs = info.duration % 60
            self.upload_dur_lbl.setText(f"{mins}:{secs:05.2f} ({info.duration:.2f}s)")
            self.upload_codec_lbl.setText((info.audio_codec or p.suffix.lstrip(".")).upper())
        else:
            self.upload_dur_lbl.setText("Will measure during analysis")
            self.upload_codec_lbl.setText(p.suffix.lstrip(".").upper())

        self.analyze_only_btn.setEnabled(True)
        self.start_full_btn.setEnabled(True)

    def _collect_style_config(self) -> VideoStyleConfig:
        refs = [self.ref_list.item(i).text() for i in range(self.ref_list.count())]
        return VideoStyleConfig(
            theme_title=self.theme_title_edit.text().strip() or "Music Video",
            visual_style=self.visual_style_edit.text().strip(),
            character_description=self.character_edit.text().strip(),
            clothing_details=self.clothing_edit.text().strip(),
            primary_location=self.location_edit.text().strip(),
            lighting_style=self.lighting_edit.text().strip(),
            color_grading=self.grading_edit.text().strip(),
            camera_language=self.camera_edit.text().strip(),
            aspect_ratio=self.aspect_combo.currentText(),
            creative_notes=self.creative_notes_edit.toPlainText().strip(),
            reference_image_paths=refs,
            strict_frame_chaining=self.strict_chain_chk.isChecked(),
        )

    def _collect_export_settings(self) -> ExportSettings:
        w, h = self.res_combo.currentData()
        return ExportSettings(
            width=int(w),
            height=int(h),
            fps=int(self.fps_combo.currentData()),
            video_bitrate=self.vbitrate_combo.currentText(),
            audio_bitrate=self.abitrate_combo.currentText(),
            prefer_gpu=self.gpu_chk.isChecked(),
            enable_transitions=self.transitions_chk.isChecked(),
            transition_duration=float(self.trans_dur_spin.value()),
            enable_motion_effects=self.motion_chk.isChecked(),
            enable_audio_reactive=self.reactive_chk.isChecked(),
            enable_subtitles=self.subtitles_chk.isChecked(),
            lyrics_text=self.lyrics_edit.toPlainText(),
            lyrics_srt_path=self.srt_path_edit.text().strip(),
            demo_watermark=self.demo_wm_chk.isChecked(),
            output_filename=self.output_filename_edit.text().strip(),
        )

    # =========================================================================
    # BACKGROUND WORKERS & PIPELINE CONTROLS
    # =========================================================================

    def _run_audio_analysis_only(self) -> None:
        if not self.current_audio_path:
            return
        if self._analysis_worker and self._analysis_worker.isRunning():
            return
        self.analyze_only_btn.setEnabled(False)
        self.sidebar_stage_lbl.setText("Stage: Analyzing Audio...")
        self._analysis_worker = AudioAnalysisWorker(self.analyzer, self.current_audio_path)
        self._analysis_worker.progress_updated.connect(self._on_analysis_progress)
        self._analysis_worker.finished_ok.connect(self._on_analysis_finished)
        self._analysis_worker.failed.connect(self._on_analysis_failed)
        self._analysis_worker.start()

    def _on_analysis_progress(self, frac: float, msg: str) -> None:
        self.sidebar_progress.setValue(int(frac * 100))
        self.sidebar_stage_lbl.setText(msg)

    def _on_analysis_finished(self, analysis: AudioAnalysis) -> None:
        self.current_analysis = analysis
        self.analyze_only_btn.setEnabled(True)
        self.sidebar_stage_lbl.setText("Stage: Audio Analyzed")
        self.sidebar_progress.setValue(100)
        self._populate_analysis_ui(analysis)
        self.nav_list.setCurrentRow(1)

    def _on_analysis_failed(self, error: str) -> None:
        self.analyze_only_btn.setEnabled(True)
        self.sidebar_stage_lbl.setText("Stage: Analysis Failed")
        QMessageBox.critical(self, "Audio Analysis Failed", error)

    def _populate_analysis_ui(self, analysis: AudioAnalysis) -> None:
        mins = int(analysis.duration // 60)
        secs = analysis.duration % 60
        self.ana_dur_val.setText(f"{mins}:{secs:04.1f}")
        self.ana_bpm_val.setText(f"{analysis.bpm:.1f}")
        self.ana_key_val.setText(analysis.key_signature)
        self.ana_beats_val.setText(f"{len(analysis.beats)} / {len(analysis.drops)}")
        self.ana_genre_val.setText(analysis.estimated_genre_feel.split("/")[0].strip())

        self.waveform_widget.set_analysis(analysis)

        self.sections_table.setRowCount(len(analysis.sections))
        for r, sec in enumerate(analysis.sections):
            self.sections_table.setItem(r, 0, QTableWidgetItem(sec.label.upper()))
            self.sections_table.setItem(r, 1, QTableWidgetItem(f"{sec.start_time:.2f}s"))
            self.sections_table.setItem(r, 2, QTableWidgetItem(f"{sec.end_time:.2f}s"))
            self.sections_table.setItem(r, 3, QTableWidgetItem(f"{int(sec.avg_energy * 100)}%"))
            self.sections_table.setItem(r, 4, QTableWidgetItem(sec.dominant_mood))

        self.events_table.setRowCount(len(analysis.musical_events))
        for r, ev in enumerate(analysis.musical_events):
            self.events_table.setItem(r, 0, QTableWidgetItem(f"{ev.timestamp:.2f}s"))
            self.events_table.setItem(r, 1, QTableWidgetItem(ev.event_type.upper()))
            self.events_table.setItem(r, 2, QTableWidgetItem(ev.description))

    def _start_full_auto_production(self) -> None:
        if not self.current_audio_path:
            QMessageBox.warning(self, "No Audio Selected", "Please upload an MP3 or WAV audio file first.")
            return
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            QMessageBox.information(self, "Production Running", "A production job is already running.")
            return

        pid = self._selected_provider_id()
        adapter = self.registry.create(pid)
        if not adapter.is_configured():
            reply = QMessageBox.question(
                self,
                "Provider API Key Not Configured",
                f"{adapter.capabilities.display_name} is not configured:\n{adapter.configuration_help()}\n\n"
                "Would you like to switch to Local / Demo Mode (offline procedural generator) instead?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self.provider_combo.setCurrentIndex(0)
                pid = "local_demo"
            else:
                self.nav_list.setCurrentRow(3)
                return

        project = self.orchestrator.create_project(
            audio_path=self.current_audio_path,
            provider_id=pid,
            style_config=self._collect_style_config(),
            export_settings=self._collect_export_settings(),
            project_name=self.upload_project_name.text().strip() or None,
        )
        self.current_project_id = project.project_id
        self._launch_pipeline_worker(project.project_id, only_retry_failed=False)

    def _launch_pipeline_worker(self, project_id: str, only_retry_failed: bool = False) -> None:
        self.current_project_id = project_id
        self.log_view.clear()
        self.overall_progress.setValue(0)
        self.sidebar_progress.setValue(0)

        self.start_full_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.resume_btn.setEnabled(False)
        self.retry_failed_btn.setEnabled(False)

        self.nav_list.setCurrentRow(4)  # Jump directly to live Production Progress view

        self._pipeline_worker = PipelineWorker(
            orchestrator=self.orchestrator,
            project_id=project_id,
            analysis_override=self.current_analysis,
            only_retry_failed=only_retry_failed,
        )
        self._pipeline_worker.progress_updated.connect(self._on_pipeline_progress)
        self._pipeline_worker.finished_project.connect(self._on_pipeline_finished)
        self._pipeline_worker.failed.connect(self._on_pipeline_crashed)
        self._pipeline_worker.start()

    def _on_pipeline_progress(self, prog: PipelineProgress) -> None:
        pct = int(round(prog.overall_percent))
        self.overall_progress.setValue(pct)
        self.sidebar_progress.setValue(pct)
        self.stage_title_lbl.setText(f"Current Stage: {prog.stage.value}")
        self.sidebar_stage_lbl.setText(f"Stage: {prog.stage.value} ({pct}%)")
        self.stage_msg_lbl.setText(prog.message)
        self.prog_demo_banner.setVisible(prog.is_demo_mode)

        self.kpi_total_val.setText(str(prog.total_scenes))
        self.kpi_done_val.setText(str(prog.completed_scenes))
        self.kpi_pending_val.setText(str(prog.pending_scenes + prog.running_scenes))
        self.kpi_failed_val.setText(str(prog.failed_scenes))

        self.log_view.appendPlainText(f"[{prog.stage.value}] ({pct}%) {prog.message}")

        # Populate audio analysis tab automatically as soon as cached analysis exists
        if self.current_analysis is None and self.current_project_id:
            proj = self.db.get_project(self.current_project_id)
            if proj:
                cached = self.db.get_cached_audio_analysis(proj.audio_hash)
                if cached:
                    self.current_analysis = cached
                    self._populate_analysis_ui(cached)

        # Refresh scene table & timeline live
        if self.current_project_id:
            jobs = self.db.get_scene_jobs(self.current_project_id)
            self._populate_scenes_and_timeline(jobs)

    def _on_pipeline_finished(self, project: ProjectRecord) -> None:
        self.start_full_btn.setEnabled(bool(self.current_audio_path))
        self.cancel_btn.setEnabled(False)

        jobs = self.db.get_scene_jobs(project.project_id)
        self._populate_scenes_and_timeline(jobs)
        self._refresh_history_table()

        can_resume = project.status in (ProjectStatus.CANCELLED, ProjectStatus.INCOMPLETE, ProjectStatus.FAILED)
        has_failed = any(j.status == JobStatus.FAILED for j in jobs)
        self.resume_btn.setEnabled(can_resume)
        self.retry_failed_btn.setEnabled(has_failed)

        if project.status == ProjectStatus.COMPLETED and project.final_video_path:
            self.overall_progress.setValue(100)
            self.sidebar_progress.setValue(100)
            self.stage_title_lbl.setText("Current Stage: Completed")
            self.sidebar_stage_lbl.setText("Stage: Completed (100%)")
            info = probe_media(project.final_video_path)
            self.final_meta_lbl.setText(
                f"Exported: {project.final_video_path} | Duration: {info.duration:.2f}s | "
                f"Resolution: {info.width}x{info.height} @ {info.fps:.1f} FPS | Scenes: {project.total_scenes}"
            )
            self.final_player.load_video(project.final_video_path, label=Path(project.final_video_path).name, auto_play=False)
            self.nav_list.setCurrentRow(6)  # Show Final Video Preview automatically!
        elif project.error_message:
            self.stage_msg_lbl.setText(project.error_message)
            self.log_view.appendPlainText(f"[STATUS: {project.status.value.upper()}] {project.error_message}")

    def _on_pipeline_crashed(self, err: str) -> None:
        self.start_full_btn.setEnabled(bool(self.current_audio_path))
        self.cancel_btn.setEnabled(False)
        self.resume_btn.setEnabled(bool(self.current_project_id))
        self.stage_title_lbl.setText("Current Stage: Failed")
        self.stage_msg_lbl.setText(err)
        self.log_view.appendPlainText(f"[ERROR] {err}")
        QMessageBox.critical(self, "Pipeline Error", err)

    def _cancel_production(self) -> None:
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            self._pipeline_worker.request_cancel()
            self.cancel_btn.setEnabled(False)
            self.stage_msg_lbl.setText("Cancelling safely — preserving all completed scenes...")
            self.log_view.appendPlainText("[USER] Cancel requested. Preserving completed clips...")

    def _resume_production(self) -> None:
        if not self.current_project_id:
            return
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            return
        self._launch_pipeline_worker(self.current_project_id, only_retry_failed=False)

    def _retry_failed_scenes(self) -> None:
        if not self.current_project_id:
            return
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            return
        self._launch_pipeline_worker(self.current_project_id, only_retry_failed=True)

    # =========================================================================
    # SCENES, TIMELINE & HISTORY HELPERS
    # =========================================================================

    def _populate_scenes_and_timeline(self, jobs: List[SceneJob]) -> None:
        self.scenes_table.setRowCount(len(jobs))
        for r, job in enumerate(jobs):
            self.scenes_table.setItem(r, 0, QTableWidgetItem(str(job.scene_index + 1)))
            self.scenes_table.setItem(r, 1, QTableWidgetItem(f"{job.start_time:.1f}s – {job.end_time:.1f}s"))
            self.scenes_table.setItem(r, 2, QTableWidgetItem(f"{job.target_duration:.2f}s"))
            self.scenes_table.setItem(r, 3, QTableWidgetItem(job.section_label.upper()))
            self.scenes_table.setItem(r, 4, QTableWidgetItem(job.status.value.upper()))
            self.scenes_table.setItem(r, 5, QTableWidgetItem(f"{job.attempts}/{job.max_attempts}"))
            detail = job.error_message if job.error_message else job.prompt[:120]
            self.scenes_table.setItem(r, 6, QTableWidgetItem(detail))

        self.timeline_widget.set_jobs(jobs)

    def _preview_scene_by_index(self, scene_index: int) -> None:
        if not self.current_project_id:
            return
        jobs = self.db.get_scene_jobs(self.current_project_id)
        target = next((j for j in jobs if j.scene_index == scene_index), None)
        if not target or not target.output_clip_path or not Path(target.output_clip_path).exists():
            QMessageBox.information(
                self,
                "Scene Not Ready",
                f"Scene {scene_index + 1} does not have a completed clip yet (status: {target.status.value if target else 'unknown'}).",
            )
            return
        self.scene_player.load_video(
            target.output_clip_path,
            label=f"Scene {scene_index + 1} [{target.section_label.upper()} | {target.start_time:.1f}s–{target.end_time:.1f}s]",
            auto_play=True,
        )
        self.nav_list.setCurrentRow(5)

    def _preview_selected_scene_from_table(self) -> None:
        rows = self.scenes_table.selectionModel().selectedRows()
        if not rows:
            return
        self._preview_scene_by_index(rows[0].row())

    def _refresh_history_table(self) -> None:
        projects = self.db.list_projects(limit=100)
        self.history_table.setRowCount(len(projects))
        for r, p in enumerate(projects):
            self.history_table.setItem(r, 0, QTableWidgetItem(p.project_id))
            self.history_table.setItem(r, 1, QTableWidgetItem(p.name))
            self.history_table.setItem(r, 2, QTableWidgetItem(p.provider_id))
            self.history_table.setItem(r, 3, QTableWidgetItem(p.status.value.upper()))
            self.history_table.setItem(r, 4, QTableWidgetItem(f"{p.completed_scenes}/{p.total_scenes}"))
            self.history_table.setItem(r, 5, QTableWidgetItem(p.updated_at[:19].replace("T", " ")))
            self.history_table.setItem(r, 6, QTableWidgetItem(p.final_video_path or "—"))

    def _selected_history_project_id(self) -> Optional[str]:
        rows = self.history_table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.history_table.item(rows[0].row(), 0)
        return item.text() if item else None

    def _load_selected_history_project(self) -> None:
        pid = self._selected_history_project_id()
        if not pid:
            return
        proj = self.db.get_project(pid)
        if not proj:
            return
        self.current_project_id = proj.project_id
        self.current_audio_path = proj.audio_path if Path(proj.audio_path).exists() else None
        self.current_analysis = self.db.get_cached_audio_analysis(proj.audio_hash)
        if self.current_analysis:
            self._populate_analysis_ui(self.current_analysis)
        jobs = self.db.get_scene_jobs(proj.project_id)
        self._populate_scenes_and_timeline(jobs)

        self.log_view.clear()
        for entry in self.db.get_logs(proj.project_id):
            self.log_view.appendPlainText(f"[{entry['level']}] {entry['message']}")

        counts = self.db.get_job_counts(proj.project_id)
        self.kpi_total_val.setText(str(counts["total"]))
        self.kpi_done_val.setText(str(counts["completed"]))
        self.kpi_pending_val.setText(str(counts["pending"] + counts["running"]))
        self.kpi_failed_val.setText(str(counts["failed"]))
        self.resume_btn.setEnabled(proj.status in (ProjectStatus.CANCELLED, ProjectStatus.INCOMPLETE, ProjectStatus.FAILED))
        self.retry_failed_btn.setEnabled(counts["failed"] > 0)

        if proj.final_video_path and Path(proj.final_video_path).exists():
            self.final_player.load_video(proj.final_video_path, label=Path(proj.final_video_path).name, auto_play=False)
            self.final_meta_lbl.setText(f"Loaded project '{proj.name}': {proj.final_video_path}")
            self.nav_list.setCurrentRow(6)
        else:
            self.nav_list.setCurrentRow(4)

    def _resume_selected_history_project(self) -> None:
        pid = self._selected_history_project_id()
        if not pid:
            return
        self._load_selected_history_project()
        self._resume_production()

    def _open_selected_history_folder(self) -> None:
        pid = self._selected_history_project_id()
        if not pid:
            return
        folder = self.config.project_dir(pid)
        if folder.exists() and os.name == "nt":
            os.startfile(str(folder))

    def _delete_selected_history_project(self) -> None:
        pid = self._selected_history_project_id()
        if not pid:
            return
        reply = QMessageBox.question(
            self,
            "Delete Project",
            f"Remove project '{pid}' from Project History?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.db.delete_project(pid)
            self._refresh_history_table()
