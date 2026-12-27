# ZACK AI FULL SONG VIDEO GENERATOR — User Guide

## 1. Installation on Windows

### Option A: Clean Windows Installer Package (Recommended)
1. Extract `ZackAIFullSongVideoGenerator_v1.0.0_Windows_Installer_Package.zip`.
2. Double-click **`Install.bat`**.
3. The installer copies the standalone application and bundled FFmpeg binaries into `%LOCALAPPDATA%\Programs\ZackAIFullSongVideoGenerator` and creates **Desktop** and **Start Menu** shortcuts.
4. Launch **ZACK AI FULL SONG VIDEO GENERATOR** from your Desktop or Start Menu.
5. To uninstall later, run `Uninstall.bat` inside the installation folder.

### Option B: Portable Run
Run `dist\ZackAIFullSongVideoGenerator\ZackAIFullSongVideoGenerator.exe` directly — no Python or system FFmpeg installation required.

---

## 2. Producing a Full Music Video in One Click

1. Open **1. Upload Audio**.
2. Drag and drop your **MP3, WAV, FLAC, or M4A** song (or click **Browse Audio File...**).
3. *(Optional)* Customize your look in **3. Video Style** (choose a cinematic preset, describe your character/wardrobe/location, and optionally attach reference images).
4. *(Optional)* Adjust resolution, FPS, transitions, audio-reactive waveform ribbon, or lyrics/SRT subtitles in **8. Export Settings**.
5. *(Optional)* Choose your provider and save your API keys in **4. Scene Generation**:
   - **Local / Demo Mode**: Works offline immediately with zero API keys or credits (clearly labeled as Demo Mode).
   - **Google Veo (Gemini API)**: Requires `GEMINI_API_KEY` with paid Veo billing enabled.
   - **Runway Gen-4 / Gen-3 API**: Requires `RUNWAY_API_KEY` with paid Runway credits.
   - **Custom Video API**: Requires `CUSTOM_VIDEO_API_URL`.
6. Click **`START FULL AUTO PRODUCTION (AUDIO → COMPLETE MP4)`**.

The studio switches to **5. Production Progress** and executes every stage automatically without asking you to click *Next*:
1. **Analyzing Audio** — Detects BPM, beat grid, downbeats, vocal intervals, drops, energy curve, and song sections.
2. **Planning Storyboard & Continuity** — Locks your Continuity Bible and splits 100% of the audio duration into the exact number of scenes supported by your selected provider.
3. **Generating Video Scenes** — Runs asynchronous generation jobs with automatic retries for transient failures and OpenCV frame chaining between scenes.
4. **Verifying Generated Clips** — Confirms 100% of scenes exist and decode cleanly via OpenCV & FFprobe.
5. **Assembling & Synchronizing Video** — Joins all scenes with beat-synced transitions, motion effects, optional audio-reactive visuals/subtitles, and restores your original uploaded song as the master audio track.
6. **Final Video Preview** — Opens your finished synchronized MP4 automatically in **7. Final Video Preview**.

---

## 3. Handling Interruptions, API Quota Errors & Retries

- **Cancel & Resume**: Click **Cancel Production** at any time. All already-completed scenes are safely preserved on disk and in SQLite (`%LOCALAPPDATA%\ZackAIFullSongVideoGenerator\studio.db`). Click **Resume Production** later (or load the project from **9. Project History**) to continue from the exact next incomplete scene without regenerating finished clips.
- **Retry Failed Scenes**: If a cloud provider experiences a network outage or rate limit, click **Retry Failed Scenes** to re-run only failed clips while preserving successful ones.
- **Quota & Billing Transparency**: If your cloud API key runs out of quota or credits, the studio stops cleanly, reports the exact provider error honestly, preserves completed scenes, and never fakes completion.

---

## 4. Inspecting Scenes & Timeline

- Open **6. Timeline Preview** to browse every scene thumbnail along the song timeline.
- Click any completed scene card to preview that individual clip in the embedded player.
- Open **7. Final Video Preview** to play the full assembled music video, open it in your default Windows media player, or jump directly to the export folder.

---

## 5. Data & Output Locations

All project files, cached audio analyses, scene clips, extracted continuity frames, and exported MP4 videos are stored under:

```text
%LOCALAPPDATA%\ZackAIFullSongVideoGenerator\
├── studio.db          # SQLite project & job database
├── settings.json      # Non-secret UI preferences
└── projects\<id>\
    ├── clips\         # Individual generated scene MP4 clips
    ├── frames\        # OpenCV thumbnails & last-frame continuity anchors
    └── exports\       # Final synchronized music video MP4
```

You can override the data directory via the environment variable `ZACK_VIDEO_GEN_DATA_DIR`.
