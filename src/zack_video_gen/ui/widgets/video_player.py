"""Embedded PySide6 video player widget for previewing individual scenes and the final MP4."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def _fmt_ms(ms: int) -> str:
    secs = max(0, ms // 1000)
    return f"{secs // 60:02d}:{secs % 60:02d}"


class VideoPlayerWidget(QWidget):
    """Self-contained MP4 preview player with play/pause, seek, volume, and OS open shortcuts."""

    def __init__(self, title: str = "Video Preview", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._current_path: Optional[Path] = None
        self._seeking = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("font-weight: 700; color: #DCE8FA; font-size: 13px;")
        header.addWidget(self.title_label)
        header.addStretch()
        self.status_label = QLabel("No video loaded")
        self.status_label.setStyleSheet("color: #8A9BB8; font-size: 11px;")
        header.addWidget(self.status_label)
        layout.addLayout(header)

        self.video_widget = QVideoWidget()
        self.video_widget.setMinimumHeight(260)
        self.video_widget.setStyleSheet("background-color: #070A12; border-radius: 8px;")
        layout.addWidget(self.video_widget, stretch=1)

        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(0.85)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.video_widget)

        controls = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.setFixedWidth(74)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setFixedWidth(68)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setStyleSheet("color: #B4C2D9; font-family: Consolas, monospace;")

        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 0)

        self.open_ext_btn = QPushButton("Open Externally")
        self.open_folder_btn = QPushButton("Open Folder")

        controls.addWidget(self.play_btn)
        controls.addWidget(self.stop_btn)
        controls.addWidget(self.seek_slider, stretch=1)
        controls.addWidget(self.time_label)
        controls.addWidget(self.open_ext_btn)
        controls.addWidget(self.open_folder_btn)
        layout.addLayout(controls)

        self.play_btn.clicked.connect(self._toggle_play)
        self.stop_btn.clicked.connect(self.stop)
        self.open_ext_btn.clicked.connect(self._open_externally)
        self.open_folder_btn.clicked.connect(self._open_folder)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek_slider.sliderReleased.connect(self._finish_seek)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)

        self._set_controls_enabled(False)

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (self.play_btn, self.stop_btn, self.seek_slider, self.open_ext_btn, self.open_folder_btn):
            w.setEnabled(enabled)

    def load_video(self, path: str | Path, label: Optional[str] = None, auto_play: bool = False) -> None:
        p = Path(path)
        if not p.exists():
            self.status_label.setText("Video file not found")
            self._set_controls_enabled(False)
            return
        self._current_path = p
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(p.resolve())))
        self.status_label.setText(label or p.name)
        self._set_controls_enabled(True)
        if auto_play:
            self.player.play()

    def stop(self) -> None:
        self.player.stop()

    def _toggle_play(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _finish_seek(self) -> None:
        self._seeking = False
        self.player.setPosition(self.seek_slider.value())

    def _on_position(self, pos: int) -> None:
        if not self._seeking:
            self.seek_slider.setValue(pos)
        self.time_label.setText(f"{_fmt_ms(pos)} / {_fmt_ms(self.player.duration())}")

    def _on_duration(self, dur: int) -> None:
        self.seek_slider.setRange(0, max(0, dur))
        self.time_label.setText(f"{_fmt_ms(self.player.position())} / {_fmt_ms(dur)}")

    def _on_state(self, state: QMediaPlayer.PlaybackState) -> None:
        self.play_btn.setText("Pause" if state == QMediaPlayer.PlaybackState.PlayingState else "Play")

    def _open_externally(self) -> None:
        if self._current_path and self._current_path.exists() and os.name == "nt":
            os.startfile(str(self._current_path))

    def _open_folder(self) -> None:
        if self._current_path and self._current_path.parent.exists() and os.name == "nt":
            os.startfile(str(self._current_path.parent))
