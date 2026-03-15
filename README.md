<div align="center">

# 📚 digital-shelf

**AI-powered toolkit to organize your entire digital life — files, media, photos, phone backups — onto your external SSD.**

Built for Mac · Runs locally via Ollama · Fully private

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![macOS](https://img.shields.io/badge/platform-macOS-lightgrey.svg)]()
[![Ollama](https://img.shields.io/badge/LLM-Ollama-orange.svg)](https://ollama.com)

</div>

---

## What is this?

A suite of local AI tools that scans your Mac (Downloads, Documents, Desktop, etc.), understands how *you* organize your life, and sorts everything onto your external drive. It handles documents, code, videos, anime, books, phone photos — all of it.

**Nothing leaves your machine.** All AI runs locally through [Ollama](https://ollama.com).

## Tools

| Tool | What it does |
|---|---|
| **`agent.py`** | Smart file organizer — learns your categories (school, projects, work), scans multiple folders, asks you questions about unclear files, remembers preferences between runs |
| **`jellyfin_organizer.py`** | Fixes weirdly-named anime/TV/movies for [Jellyfin](https://jellyfin.org) — parses fansub names, identifies via LLM + AniList API, generates NFO metadata + poster art |
| **`phone_backup.py`** | Imports photos/videos from iPhone or Android, auto-detects trips by date gaps + GPS, lets you name them |
| **`ssd_setup.py`** | Configures your external SSD — partition guide, Time Machine, iPhone Finder backup, folder structure |

---

## Quick Start

```bash
# Clone
git clone https://github.com/arulagarwal/digital-shelf.git
cd digital-shelf

# Install dependencies (Ollama, ffmpeg, Python packages)
bash setup.sh

# Run the smart file organizer
python3 agent.py
```

On first run, the agent interviews you to learn your categories, scan paths, and rules. After that it remembers everything.

---

## Supported File Types

| Category | Formats | Extracted Metadata |
|---|---|---|
| **Documents & Code** | .txt, .md, .py, .js, .html, .json, .ipynb, .tex, .csv + 40 more | Content preview |
| **Videos** | .mp4, .mkv, .avi, .mov, .wmv, .webm, .m4v, .ts, .hevc | Duration, resolution, codec |
| **Books** | .epub, .mobi, .azw/.azw3/.kfx (Kindle), .pdf, .djvu, .cbr/.cbz | Title, author, page count |
| **Photos** | .jpg, .png, .heic, .raw, .cr2, .nef, .arw, .dng | EXIF date, GPS, camera |
| **Audio** | .mp3, .flac, .wav, .aac, .m4a, .ogg | — |
| **Subtitles** | .srt, .ass, .ssa, .sub, .vtt | Moved alongside video |

---

## Smart File Agent

Scans your Mac, classifies files using a local LLM, and sorts them into your categories.

```bash
python3 agent.py                                        # Interactive run
python3 agent.py --dry-run                              # Preview only
python3 agent.py --output /Volumes/Storage/Organized    # Output to SSD
python3 agent.py --model mistral                        # Use a different model
python3 agent.py --copy                                 # Copy instead of move
python3 agent.py --add-category "Freelance"             # Add a category
python3 agent.py --add-path /Volumes/OldDrive           # Add scan path
python3 agent.py --undo path/to/manifest.json           # Undo a run
python3 agent.py --show-profile                         # View saved profile
python3 agent.py --reset                                # Start fresh
```

**How it works:**

1. **Scan** — reads Downloads, Documents, Desktop (configurable) with content previews
2. **Classify** — LLM analyzes files with full context of your categories + rules
3. **Ask** — for unclear files, the agent asks smart contextual questions
4. **Review** — shows a summary table, lets you rename/merge/move categories
5. **Organize** — moves files, saves an undo-able manifest

Your profile persists at `~/.file-agent/profile.json`.

---

## Jellyfin Media Organizer

Turns messy media files into a Jellyfin-ready library with proper naming, metadata, and artwork.

```
INPUT:                                              OUTPUT:
[SubsPlease] Jujutsu Kaisen - 05 (1080p).mkv  →   Anime/Jujutsu Kaisen (2020)/Season 01/
one.piece.S01E1045.720p.WEB-DL.mkv            →       Jujutsu Kaisen - S01E05.mkv
Oppenheimer.2023.UHD.BluRay.mkv                →   Movies/Oppenheimer (2023)/
                                                       Oppenheimer (2023).mkv
```

```bash
python3 jellyfin_organizer.py ~/Downloads -l /Volumes/Storage/Media/Jellyfin
python3 jellyfin_organizer.py ~/Downloads -l /path/to/lib --type anime   # Force anime
python3 jellyfin_organizer.py ~/Downloads -l /path/to/lib --dry-run      # Preview
python3 jellyfin_organizer.py ~/Downloads -l /path/to/lib --copy         # Copy mode
python3 jellyfin_organizer.py --undo /path/to/lib/jellyfin_manifest.json # Undo
```

**Features:**
- Parses fansub/scene naming conventions (`[SubGroup]`, quality tags, codec info)
- LLM identifies the actual show/movie from mangled filenames
- **AniList integration** — free API, no key needed. Gets correct titles, year, genres, studios, cover art
- **TMDB integration** — optional, for TV shows and movies (free key from [themoviedb.org](https://www.themoviedb.org))
- Generates `tvshow.nfo` + `poster.jpg` + per-episode NFO files
- Moves subtitles (`.srt`, `.ass`, `.ssa`) alongside their videos
- Works with Jellyfin's AniList plugin and TVDB plugin

**Jellyfin setup after organizing:**

Add these library paths in Jellyfin Dashboard → Libraries:

| Library | Content Type | Path |
|---|---|---|
| Anime | Shows | `.../Jellyfin/Anime` |
| TV Shows | Shows | `.../Jellyfin/Shows` |
| Movies | Movies | `.../Jellyfin/Movies` |

---

## Phone Backup & Photos

```bash
python3 phone_backup.py phone -o /Volumes/Storage/Photos          # Auto-detect phone
python3 phone_backup.py ~/Pictures/iPhone -o /Volumes/Storage/Photos  # From a folder
python3 phone_backup.py phone -o /path --mode trips                # Trips only
python3 phone_backup.py phone -o /path --mode date                 # Date folders only
python3 phone_backup.py phone -o /path --gap 5                     # 5-day trip gap
```

**Trip detection:** Groups photos by time gaps. 50 photos over March 1–3, then 30 photos March 8–10? Two trip folders. You rename them from `2025-03-01_to_2025-03-03` to `Boston-Weekend`.

**iPhone:** AirDrop, Image Capture, iCloud sync, or direct USB via ifuse.
**Android:** Auto-pulls via ADB from DCIM/Camera, Pictures, Downloads.

---

## SSD Setup

```bash
python3 ssd_setup.py /Volumes/Storage
```

Walks you through:
1. **Partition** — 1.5 TB for Time Machine + 2.5 TB for storage (APFS)
2. **Time Machine** — automatic Mac backups
3. **iPhone backup** — via Finder with encrypted local backup
4. **Folder structure** — creates the full organized layout
5. **rsync script** — optional incremental backup with deduplication

### Recommended 4TB SSD Layout

```
/Volumes/TimeMachine (1.5 TB)       ← Time Machine (Mac + iPhone backup data)

/Volumes/Storage (2.5 TB)
├── Organized/                      ← agent.py output
│   ├── NEU/
│   ├── Projects/
│   └── ...
├── Photos/                         ← phone_backup.py output
│   ├── Trips/
│   └── By-Date/
├── Media/
│   ├── Books/
│   ├── Jellyfin/                   ← jellyfin_organizer.py output
│   │   ├── Anime/
│   │   ├── Shows/
│   │   └── Movies/
│   ├── Videos/
│   └── Music/
└── Archive/
```

---

## iPhone Backup

Time Machine handles your Mac. For your iPhone:

1. Connect via **USB cable**
2. Open **Finder** → click iPhone in sidebar
3. Check **"Encrypt local backup"** (includes Health data, passwords, WiFi)
4. Click **"Back Up Now"**

Time Machine then backs up the iPhone backup too. After backup, run `phone_backup.py` to separately import and organize your photos.

> macOS Mojave or earlier uses **iTunes** instead of Finder.

---

## Requirements

| Dependency | Required | Install |
|---|---|---|
| Python 3.8+ | Yes | `brew install python` |
| Ollama | Yes | `brew install ollama` |
| ffmpeg | Recommended | `brew install ffmpeg` |
| Pillow | Recommended | `pip3 install Pillow` |
| rich | Recommended | `pip3 install rich` |
| ifuse | Optional | `brew install ifuse libimobiledevice` |
| ADB | Optional | `brew install android-platform-tools` |

Or just run `bash setup.sh` to install everything.

---

## License

[MIT](LICENSE)
