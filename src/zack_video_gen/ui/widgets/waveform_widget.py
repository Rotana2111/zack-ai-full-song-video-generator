"""Interactive custom QPainter waveform, energy curve, beat, drop, and section visualizer."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from zack_video_gen.models import AudioAnalysis

SECTION_COLORS = {
    "intro": QColor("#3A86FF"),
    "verse": QColor("#6C63FF"),
    "chorus": QColor("#FF2A85"),
    "drop": QColor("#FF6B00"),
    "bridge": QColor("#00C896"),
    "outro": QColor("#7B8FA6"),
}


class WaveformWidget(QWidget):
    """Renders audio waveform, musical sections, RMS energy curve, and drop markers."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._analysis: Optional[AudioAnalysis] = None
        self.setMinimumHeight(195)

    def set_analysis(self, analysis: Optional[AudioAnalysis]) -> None:
        self._analysis = analysis
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        w = rect.width()
        h = rect.height()
        painter.fillRect(rect, QColor("#0B101B"))

        # Subtle frame border
        painter.setPen(QPen(QColor("#24304A"), 1))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

        if self._analysis is None or self._analysis.duration <= 0:
            painter.setPen(QColor("#6C7D9B"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Upload an MP3/WAV track to visualize waveform, beats, sections & energy")
            return

        analysis = self._analysis
        dur = analysis.duration
        pad_x = 12
        top_band_h = 26
        plot_top = top_band_h + 6
        plot_bottom = h - 22
        plot_h = max(40, plot_bottom - plot_top)
        plot_w = max(50, w - 2 * pad_x)

        def x_of(t: float) -> float:
            return pad_x + (t / dur) * plot_w

        # 1. Draw colored musical section bands
        font_small = QFont("Segoe UI", 8, QFont.Weight.Bold)
        painter.setFont(font_small)
        for sec in analysis.sections:
            x1 = x_of(sec.start_time)
            x2 = x_of(sec.end_time)
            base_col = SECTION_COLORS.get(sec.label, QColor("#3A86FF"))

            # Soft background tint
            tint = QColor(base_col)
            tint.setAlpha(34)
            painter.fillRect(int(x1), plot_top, max(1, int(x2 - x1)), plot_h, tint)

            # Top label pill bar
            bar_col = QColor(base_col)
            bar_col.setAlpha(185)
            painter.fillRect(int(x1), 4, max(2, int(x2 - x1 - 2)), top_band_h - 4, bar_col)
            if x2 - x1 >= 34:
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(
                    int(x1 + 4),
                    4,
                    int(x2 - x1 - 6),
                    top_band_h - 4,
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    sec.label.upper(),
                )

        # 2. Draw waveform bars
        wf = analysis.waveform_preview
        mid_y = plot_top + plot_h * 0.55
        if wf:
            pen_wf = QPen(QColor(0, 212, 255, 135), 1.4)
            painter.setPen(pen_wf)
            n = len(wf)
            for i, amp in enumerate(wf):
                x = pad_x + (i / max(n - 1, 1)) * plot_w
                bar_h = amp * (plot_h * 0.42)
                painter.drawLine(int(x), int(mid_y - bar_h), int(x), int(mid_y + bar_h))

        # 3. Draw RMS energy curve overlay
        if analysis.energy_times and analysis.energy_curve:
            path = QPainterPath()
            for idx, (t, e) in enumerate(zip(analysis.energy_times, analysis.energy_curve)):
                x = x_of(t)
                y = plot_bottom - e * (plot_h * 0.88)
                if idx == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            painter.setPen(QPen(QColor("#FFBE0B"), 2.0))
            painter.drawPath(path)

        # 4. Draw drop markers
        for drop_t in analysis.drops:
            dx = x_of(drop_t)
            painter.setPen(QPen(QColor("#FF2A85"), 2.0, Qt.PenStyle.DashLine))
            painter.drawLine(int(dx), plot_top, int(dx), plot_bottom)
            painter.setPen(QColor("#FF79B0"))
            painter.drawText(int(dx) + 3, plot_top + 12, "DROP")

        # 5. Bottom time ruler ticks
        painter.setPen(QColor("#7F91B0"))
        painter.setFont(QFont("Segoe UI", 8))
        n_ticks = 6
        for i in range(n_ticks + 1):
            t = (dur * i) / n_ticks
            tx = int(x_of(t))
            mins = int(t // 60)
            secs = int(t % 60)
            lbl = f"{mins}:{secs:02d}"
            painter.drawText(max(pad_x, min(w - 38, tx - 12)), h - 6, lbl)
