"""Non-blocking PySide6 QThread workers bridging asyncio pipeline execution to the Qt GUI."""

from __future__ import annotations

import asyncio
from typing import Optional

from PySide6.QtCore import QThread, Signal

from zack_video_gen.audio.analyzer import AudioAnalyzer
from zack_video_gen.models import AudioAnalysis, PipelineProgress, ProjectRecord
from zack_video_gen.pipeline.orchestrator import PipelineOrchestrator


class AudioAnalysisWorker(QThread):
    """Runs Librosa audio analysis in a background thread so the GUI never freezes."""

    progress_updated = Signal(float, str)
    finished_ok = Signal(object)  # AudioAnalysis
    failed = Signal(str)

    def __init__(self, analyzer: AudioAnalyzer, audio_path: str, force: bool = False) -> None:
        super().__init__()
        self.analyzer = analyzer
        self.audio_path = audio_path
        self.force = force

    def run(self) -> None:
        try:
            analysis = self.analyzer.analyze(
                self.audio_path,
                force_reanalyze=self.force,
                progress_cb=lambda frac, msg: self.progress_updated.emit(frac, msg),
            )
            self.finished_ok.emit(analysis)
        except Exception as exc:
            self.failed.emit(str(exc))


class PipelineWorker(QThread):
    """Executes the full automated async production pipeline on a dedicated event loop thread."""

    progress_updated = Signal(object)  # PipelineProgress
    finished_project = Signal(object)  # ProjectRecord
    failed = Signal(str)

    def __init__(
        self,
        orchestrator: PipelineOrchestrator,
        project_id: str,
        analysis_override: Optional[AudioAnalysis] = None,
        only_retry_failed: bool = False,
    ) -> None:
        super().__init__()
        self.orchestrator = orchestrator
        self.project_id = project_id
        self.analysis_override = analysis_override
        self.only_retry_failed = only_retry_failed
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._cancel_event: Optional[asyncio.Event] = None

    def request_cancel(self) -> None:
        if self._loop is not None and self._cancel_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._cancel_event.set)
            except Exception:
                pass

    def run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        cancel_event = asyncio.Event()
        self._cancel_event = cancel_event

        def _on_progress(prog: PipelineProgress) -> None:
            self.progress_updated.emit(prog)

        try:
            project: ProjectRecord = loop.run_until_complete(
                self.orchestrator.run_full_production(
                    project_id=self.project_id,
                    cancel_event=cancel_event,
                    progress_cb=_on_progress,
                    analysis_override=self.analysis_override,
                    only_retry_failed=self.only_retry_failed,
                )
            )
            self.finished_project.emit(project)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self._loop = None
            self._cancel_event = None
