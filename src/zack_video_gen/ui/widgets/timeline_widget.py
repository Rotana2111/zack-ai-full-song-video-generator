"""Visual multi-scene timeline strip widget with OpenCV thumbnails and status badges."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from zack_video_gen.models import JobStatus, SceneJob

STATUS_BADGE_COLORS = {
    JobStatus.COMPLETED: ("#144D3A", "#6FF5C0"),
    JobStatus.RUNNING: ("#133963", "#5CC8FF"),
    JobStatus.RETRYING: ("#594012", "#FFD166"),
    JobStatus.FAILED: ("#5C1B26", "#FF8FA3"),
    JobStatus.CANCELLED: ("#363B47", "#B8C2D4"),
    JobStatus.PENDING: ("#1F283D", "#8F9EB8"),
    JobStatus.QUEUED: ("#1F283D", "#8F9EB8"),
}


class SceneCard(QFrame):
    clicked = Signal(int)  # scene_index

    def __init__(self, job: SceneJob, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.job = job
        self.setFixedWidth(188)
        self.setFixedHeight(178)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "SceneCard { background-color: #141C2E; border: 1px solid #2A3856; border-radius: 8px; }"
            "SceneCard:hover { border: 1px solid #00D4FF; background-color: #1A253D; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(5)

        # Thumbnail box
        thumb_lbl = QLabel()
        thumb_lbl.setFixedSize(170, 96)
        thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb_lbl.setStyleSheet("background-color: #0B101C; border-radius: 6px; color: #5D6F8F;")
        if job.thumbnail_path and Path(job.thumbnail_path).exists():
            pix = QPixmap(job.thumbnail_path)
            if not pix.isNull():
                thumb_lbl.setPixmap(
                    pix.scaled(
                        170,
                        96,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                thumb_lbl.setText(f"Scene {job.scene_index + 1}")
        else:
            thumb_lbl.setText(f"Scene {job.scene_index + 1}\n({job.status.value})")
        layout.addWidget(thumb_lbl)

        # Header row: Scene # + Section
        title_lbl = QLabel(f"S{job.scene_index + 1:02d} • {job.section_label.upper()}")
        title_lbl.setStyleSheet("font-weight: 700; color: #F0F6FF; font-size: 12px;")
        layout.addWidget(title_lbl)

        # Time range + status badge
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        time_lbl = QLabel(f"{job.start_time:.1f}s–{job.end_time:.1f}s")
        time_lbl.setStyleSheet("color: #8A9BB8; font-size: 11px;")
        meta_row.addWidget(time_lbl)
        meta_row.addStretch()

        bg, fg = STATUS_BADGE_COLORS.get(job.status, ("#1F283D", "#8F9EB8"))
        badge = QLabel(job.status.value.upper())
        badge.setStyleSheet(
            f"background-color: {bg}; color: {fg}; padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 700;"
        )
        meta_row.addWidget(badge)
        layout.addLayout(meta_row)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.job.scene_index)
        super().mousePressEvent(event)


class TimelineWidget(QScrollArea):
    """Scrollable visual scene timeline strip allowing one-click scene preview."""

    scene_selected = Signal(int)  # scene_index

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(206)
        self.setStyleSheet("QScrollArea { background-color: #0B101B; border: 1px solid #24304A; border-radius: 8px; }")

        self._container = QWidget()
        self._layout = QHBoxLayout(self._container)
        self._layout.setContentsMargins(10, 10, 10, 10)
        self._layout.setSpacing(10)
        self._layout.addStretch()
        self.setWidget(self._container)

    def set_jobs(self, jobs: List[SceneJob]) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not jobs:
            empty = QLabel("No scenes generated yet. Upload an audio track and click Start Full Auto Production.")
            empty.setStyleSheet("color: #7D8FAD; padding: 24px;")
            self._layout.addWidget(empty)
            self._layout.addStretch()
            return

        for job in sorted(jobs, key=lambda j: j.scene_index):
            card = SceneCard(job)
            card.clicked.connect(self.scene_selected.emit)
            self._layout.addWidget(card)
        self._layout.addStretch()
