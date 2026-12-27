# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for ZACK AI FULL SONG VIDEO GENERATOR standalone Windows EXE."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()
SRC = ROOT / "src"

hiddenimports = (
    collect_submodules("zack_video_gen")
    + collect_submodules("keyring.backends")
    + [
        "librosa",
        "soundfile",
        "scipy.special._cdflib",
        "sklearn.utils._typedefs",
        "sklearn.neighbors._partition_nodes",
        "cv2",
        "google.genai",
        "httpx",
        "moviepy",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
    ]
)

datas = []
datas += collect_data_files("librosa")
try:
    datas += collect_data_files("_soundfile_data")
except Exception:
    pass

# Exclude heavy unused Qt modules to keep the Windows distribution lean & fast
excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebSockets",
    "matplotlib",
    "tkinter",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT), str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ZackAIFullSongVideoGenerator",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ZackAIFullSongVideoGenerator",
)
