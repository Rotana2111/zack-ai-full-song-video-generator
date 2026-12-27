"""Application entry point supporting both the PySide6 Desktop GUI and headless CLI mode."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from zack_video_gen import __app_name__, __version__
from zack_video_gen.config import AppConfig, get_user_data_dir
from zack_video_gen.database import ProjectDatabase
from zack_video_gen.models import ExportSettings, VideoStyleConfig
from zack_video_gen.pipeline.orchestrator import PipelineOrchestrator
from zack_video_gen.providers.registry import ProviderRegistry


def _ensure_safe_stdio() -> None:
    """In PyInstaller windowed (`console=False`) builds on Windows, sys.stdout and sys.stderr
    are None. Redirect them to a persistent runtime log file so libraries (librosa, moviepy,
    tqdm) and CLI mode never fail with AttributeError on write/flush.
    """
    if sys.stdout is None or sys.stderr is None:
        log_dir = get_user_data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = open(log_dir / "runtime.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def run_cli(args: argparse.Namespace) -> int:
    config = AppConfig()
    db = ProjectDatabase(config.db_path)
    registry = ProviderRegistry(config)
    orchestrator = PipelineOrchestrator(config, db, registry)

    style = VideoStyleConfig(
        theme_title=args.theme,
        strict_frame_chaining=not args.parallel,
    )
    export = ExportSettings(
        width=args.width,
        height=args.height,
        fps=args.fps,
        prefer_gpu=not args.cpu,
        enable_audio_reactive=not args.no_reactive,
        enable_subtitles=bool(args.subtitles),
        lyrics_srt_path=args.subtitles or "",
        output_filename=args.output or "",
    )

    project = orchestrator.create_project(
        audio_path=Path(args.audio),
        provider_id=args.provider,
        style_config=style,
        export_settings=export,
    )

    cancel_event = asyncio.Event()

    def _print_progress(p) -> None:
        print(f"[{p.overall_percent:5.1f}%] [{p.stage.value}] {p.message}", flush=True)

    result = asyncio.run(
        orchestrator.run_full_production(
            project_id=project.project_id,
            cancel_event=cancel_event,
            progress_cb=_print_progress,
        )
    )
    if result.final_video_path:
        print(f"\nDONE: {result.final_video_path}", flush=True)
        return 0
    print(f"\nFAILED ({result.status.value}): {result.error_message}", file=sys.stderr, flush=True)
    return 1


def run_gui() -> int:
    from PySide6.QtWidgets import QApplication
    from zack_video_gen.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    window = MainWindow()
    window.show()
    return app.exec()


def main() -> int:
    _ensure_safe_stdio()
    parser = argparse.ArgumentParser(description=__app_name__)
    parser.add_argument("--cli", action="store_true", help="Run headless automated CLI production instead of GUI")
    parser.add_argument("--audio", type=str, help="Path to input MP3/WAV audio file (CLI mode)")
    parser.add_argument("--provider", type=str, default="local_demo", help="Provider ID (local_demo, google_veo, runway_gen4, custom_http)")
    parser.add_argument("--theme", type=str, default="Neon Midnight Odyssey", help="Visual theme title")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--cpu", action="store_true", help="Force CPU libx264 encoding")
    parser.add_argument("--parallel", action="store_true", help="Disable strict frame chaining to allow parallel scene generation")
    parser.add_argument("--no-reactive", action="store_true", help="Disable audio-reactive waveform overlay")
    parser.add_argument("--subtitles", type=str, default="", help="Optional .srt subtitle file path")
    parser.add_argument("--output", type=str, default="", help="Optional output filename")
    args, unknown = parser.parse_known_args()

    if args.cli:
        if not args.audio:
            parser.error("--audio is required when using --cli")
        return run_cli(args)
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
