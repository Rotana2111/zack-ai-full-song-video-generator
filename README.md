# ZACK AI FULL SONG VIDEO GENERATOR

A complete, fully automated Windows desktop studio application that converts **ONE uploaded audio file (MP3/WAV/FLAC/M4A)** into **ONE complete, beat-synchronized MP4 music video** — with **zero manual "Next" clicks**.

---

## Key Capabilities

- **One-Click Automated Production Pipeline**: Upload a song once and let the studio automatically execute Audio Analysis → Continuity Bible & Storyboard Planning → Scene Generation → Integrity Verification → Beat-Synced FFmpeg Assembly → Final MP4 Export.
- **Full-Song Music Analysis Engine (Librosa + FFprobe)**:
  - Exact track duration, BPM, beat grid, and downbeats
  - Contiguous structural segmentation (`intro`, `verse`, `chorus`, `bridge`, `drop`, `outro`)
  - Normalized RMS energy curve & interactive Qt waveform visualization
  - Drop detection, vocal interval detection (via harmonic-percussive separation), musical key, and genre feel
  - SHA-256 SQLite caching for instant re-loads
- **100% Song Coverage Scene Planner (Gemini API + Deterministic Fallback)**:
  - Automatically computes the exact number of video segments using the active provider's true maximum clip duration (e.g., 180s song ÷ 10s max clip = 18 segments; 180s ÷ 8s Veo max clip = 23 segments).
  - Uses Google Gemini (`google-genai`) when `GEMINI_API_KEY` is configured, and falls back transparently to a music-aware deterministic planner when offline.
- **Visual Continuity Engine (OpenCV + Reference Propagation)**:
  - Builds a structured Continuity Bible locking characters, wardrobe, locations, lighting, color grading, and camera language across every scene.
  - Uses OpenCV to inspect every generated clip, verify frame integrity, extract thumbnails and final frames, and pass Scene `N-1`'s last frame into Scene `N` when Strict Frame-to-Frame Continuity is enabled.
- **Modular Video-Generation Provider Adapters**:
  - **Google Veo (`google_veo`)**: Real `google-genai` long-running video generation adapter (5–8s clips, image-to-video continuity). *Requires `GEMINI_API_KEY` with paid Veo billing/access.*
  - **Runway Gen-4 / Gen-3 (`runway_gen4`)**: Real Runway async REST API adapter (5s & 10s clips, image-to-video continuity). *Requires `RUNWAY_API_KEY` and paid Runway credits.*
  - **Custom Video API (`custom_http`)**: Connect any compatible REST video generation backend or local GPU server. *Requires `CUSTOM_VIDEO_API_URL`.*
  - **Local / Demo Mode (`local_demo`)**: Clearly labeled offline procedural cinematic engine (OpenCV + NumPy + FFmpeg) requiring zero API keys or paid credits — generates genuine beat-reactive, continuity-chained MP4 scenes locally.
- **Resumable SQLite Queue & Honest Failure Handling**:
  - Async execution honoring provider concurrency limits with exponential backoff on transient errors.
  - Never regenerates already-completed valid clips on resume.
  - Detects missing/deleted clips on disk and never claims completion when clips are missing.
  - Reports quota, billing, and authentication errors honestly.
- **FFmpeg Assembly & Master Audio Synchronization**:
  - Auto-detects GPU hardware encoding (`h264_nvenc`, `h264_amf`, `h264_qsv`) with safe `libx264` fallback.
  - Beat-aligned clip trimming, smooth Ken Burns motion, memory-bounded batched `xfade` transitions (with punchy hard cuts on drops), optional real-time audio-reactive waveform overlay, and optional SRT/lyrics subtitle burn-in.
  - Restores the **original uploaded audio** as the master soundtrack covering 100% of the track duration.

---

## Desktop Studio Sections

1. **Upload Audio** — Drag-and-drop MP3/WAV + one-click *Start Full Auto Production*
2. **Audio Analysis** — Interactive waveform, energy curve, sections, drops & musical events
3. **Video Style** — Presets, Continuity Bible fields, strict frame chaining & reference images
4. **Scene Generation** — Provider selector, secure Windows Credential Manager API keys & live job table
5. **Production Progress** — Overall %, stage indicator, Completed/Pending/Failed counters, Cancel, Resume, Retry Failed & live log
6. **Timeline Preview** — Visual OpenCV thumbnail timeline strip + click-to-preview individual scenes
7. **Final Video Preview** — Embedded Qt video player + external player / output folder shortcuts
8. **Export Settings** — Resolution, FPS, bitrate, GPU toggle, transitions, motion, audio-reactive ribbon & subtitles
9. **Project History** — SQLite resumable project manager (Load, Resume, Open Folder, Delete)

---

## Quick Start (From Source)

### Prerequisites
- Windows 10 / 11 (64-bit)
- Python 3.11+
- FFmpeg & FFprobe available on `PATH` (automatically bundled in the standalone Windows release)

### Installation
```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### Run Desktop GUI
```powershell
python main.py
```

### Run Headless CLI (Optional Automation)
```powershell
python main.py --cli --audio "C:\path\to\song.mp3" --provider local_demo --width 1280 --height 720 --fps 30
```

---

## API Keys & Security

API keys are **never hardcoded** and never committed to Git. Provide keys either:
1. Directly inside the GUI under **4. Scene Generation → API Keys** (stored securely in **Windows Credential Manager** via `keyring`), OR
2. In environment variables / a local `.env` file (copy `.env.example` to `.env`):
   - `GEMINI_API_KEY` — Enables Gemini AI storyboarding & Google Veo video generation *(Veo requires paid billing/access)*
   - `RUNWAY_API_KEY` — Enables Runway Gen-4 / Gen-3 video generation *(requires paid credits)*
   - `CUSTOM_VIDEO_API_URL` / `CUSTOM_VIDEO_API_KEY` — Enables custom REST video generation endpoints

Without cloud API keys, select **Local / Demo Mode** to run the entire automated pipeline offline.

---

## Building the Standalone Windows EXE & Installation Package

```powershell
.\build_windows.ps1
```

Outputs:
- Standalone executable folder: `dist\ZackAIFullSongVideoGenerator\ZackAIFullSongVideoGenerator.exe` (with bundled `ffmpeg\ffmpeg.exe` and `ffmpeg\ffprobe.exe`)
- Clean Windows installation package: `release\ZackAIFullSongVideoGenerator_v1.0.0_Windows_Installer_Package.zip` (unzip and run `Install.bat` to install with Desktop & Start Menu shortcuts)
- Optional Inno Setup script: `installer\zack_video_gen.iss`

---

## Running the Automated Test Suite

```powershell
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m pytest -v
```

See [USER_GUIDE.md](USER_GUIDE.md) for a step-by-step walkthrough.
