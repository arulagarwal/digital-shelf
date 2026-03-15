#!/usr/bin/env python3
"""
Jellyfin Media Organizer for Mac
Scans weirdly-named media files, identifies them using a local LLM + AniList/TMDB APIs,
and reorganizes them into Jellyfin's expected folder structure with proper metadata.

Handles:
  - Anime (AniList integration, common fansub naming conventions)
  - TV Shows (TVDB/TMDB-compatible naming)
  - Movies
  - Generates NFO metadata files for Jellyfin scrapers

Jellyfin expected structure:
  Anime/
    Show Name (Year)/
      Season 01/
        Show Name - S01E01 - Episode Title.ext
        Show Name - S01E01 - Episode Title.nfo
  Shows/
    Show Name (Year)/
      Season 01/
        Show Name - S01E01 - Episode Title.ext
  Movies/
    Movie Name (Year)/
      Movie Name (Year).ext
"""

import os
import sys
import json
import re
import shutil
import argparse
import datetime
import requests
import subprocess
from pathlib import Path
from collections import defaultdict

try:
    from rich.console import Console
    from rich.table import Table
    from rich.prompt import Prompt, Confirm
    from rich.panel import Panel
    HAS_RICH = True
    console = Console()
except ImportError:
    HAS_RICH = False
    console = None

# ─── Config ───────────────────────────────────────────────────────────────────

OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "llama3"
ANILIST_URL = "https://graphql.anilist.co"
TMDB_BASE = "https://api.themoviedb.org/3"
CONFIG_DIR = Path.home() / ".file-agent"
JELLYFIN_CONFIG = CONFIG_DIR / "jellyfin_config.json"

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
    ".mpg", ".mpeg", ".ts", ".vob", ".ogv", ".3gp", ".hevc", ".m2ts",
}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".sup", ".pgs"}
SKIP_DIRS = {"sample", "extras", "featurettes", "subs", "subtitles", ".git", "__pycache__"}

# Common fansub/torrent patterns to strip
STRIP_PATTERNS = [
    r'\[[\w\s\-\.]+\]',          # [SubGroup], [1080p], [HEVC]
    r'\([\d]{3,4}p\)',            # (1080p), (720p)
    r'[\d]{3,4}p',               # 1080p, 720p standalone
    r'(?:HEVC|H\.?265|H\.?264|x265|x264|AVC|AAC|FLAC|10bit|8bit)',
    r'(?:BluRay|BDRip|WEB-?DL|WEB-?Rip|HDRip|DVDRip|HDTV|CAM|TS)',
    r'(?:DUAL|MULTI|ENG|JPN|SUB|DUB)',
    r'(?:v\d)',                    # v2, v3 (version)
    r'(?:batch)',
    r'(?:END|COMPLETE|FINAL)',
]

# Episode patterns (order matters — most specific first)
EPISODE_PATTERNS = [
    # S01E01 / S1E1
    r'[Ss](\d{1,2})\s*[Ee](\d{1,3})',
    # Season 1 Episode 1
    r'[Ss]eason\s*(\d{1,2})\s*[Ee]pisode\s*(\d{1,3})',
    # 01x01
    r'(\d{1,2})[xX](\d{1,3})',
    # " - 01" / " - 001" (common anime pattern)
    r'\s-\s(\d{2,3})(?:\s|\.|\[|$)',
    # "E01" / "EP01" / "Ep01"
    r'[Ee][Pp]?\s?(\d{1,3})',
    # Just a number at the end for anime: "Show Name 01"
    r'\s(\d{2,3})(?:\s*[\[\(]|\s*$|\.(?:mkv|mp4|avi))',
]


# ─── Display ──────────────────────────────────────────────────────────────────

def header(t):
    print(f"\n{'='*60}\n  {t}\n{'='*60}") if not HAS_RICH else console.print(Panel(f"[bold]{t}[/bold]", style="cyan"))

def info(t):
    print(f"  {t}") if not HAS_RICH else console.print(f"  [dim]{t}[/dim]")

def success(t):
    print(f"  ✓ {t}") if not HAS_RICH else console.print(f"  [bold green]✓[/bold green] {t}")

def warn(t):
    print(f"  ⚠ {t}") if not HAS_RICH else console.print(f"  [bold yellow]⚠[/bold yellow] {t}")

def error(t):
    print(f"  ✗ {t}") if not HAS_RICH else console.print(f"  [bold red]✗[/bold red] {t}")

def ask(prompt, default=None):
    if HAS_RICH:
        return Prompt.ask(f"  {prompt}", default=default)
    suffix = f" [{default}]" if default else ""
    return (input(f"  {prompt}{suffix}: ").strip() or default)

def confirm(prompt, default=True):
    if HAS_RICH:
        return Confirm.ask(f"  {prompt}", default=default)
    suffix = " [Y/n]" if default else " [y/N]"
    r = input(f"  {prompt}{suffix}: ").strip().lower()
    return (not r and default) or r in ("y", "yes")


# ─── Config Management ───────────────────────────────────────────────────────

def load_config():
    if JELLYFIN_CONFIG.exists():
        with open(JELLYFIN_CONFIG) as f:
            return json.load(f)
    return {
        "tmdb_api_key": None,
        "default_media_type": "auto",  # auto, anime, tv, movie
        "prefer_anilist": True,
        "library_path": None,
        "name_cache": {},  # filename -> identified name (learning cache)
    }

def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(JELLYFIN_CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)


# ─── File Scanning ────────────────────────────────────────────────────────────

def scan_media(source_paths, max_depth=5):
    """Scan for video files and associated subtitles."""
    media = []
    seen = set()

    for src in source_paths:
        root = Path(src).resolve()
        if not root.exists():
            warn(f"Skipping (not found): {root}")
            continue

        info(f"Scanning: {root}")

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]

            depth = len(Path(dirpath).relative_to(root).parts)
            if depth >= max_depth:
                dirnames.clear()
                continue

            for fname in filenames:
                fpath = Path(dirpath) / fname
                ext = fpath.suffix.lower()

                if ext not in VIDEO_EXTENSIONS:
                    continue
                if str(fpath) in seen:
                    continue
                seen.add(str(fpath))

                # Find associated subtitles
                subs = []
                for sf in Path(dirpath).iterdir():
                    if sf.suffix.lower() in SUBTITLE_EXTENSIONS and sf.stem.startswith(fpath.stem):
                        subs.append(str(sf))

                # Get video info
                video_info = _get_video_info(fpath)

                media.append({
                    "path": str(fpath),
                    "name": fname,
                    "stem": fpath.stem,
                    "ext": ext,
                    "size": fpath.stat().st_size,
                    "parent_folder": fpath.parent.name,
                    "grandparent_folder": fpath.parent.parent.name if fpath.parent != root else "",
                    "subtitles": subs,
                    "video_info": video_info,
                })

    return media


def _get_video_info(fpath):
    """Get video duration/resolution via ffprobe."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(fpath)],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0:
            data = json.loads(result.stdout)
            fmt = data.get("format", {})
            duration = float(fmt.get("duration", 0))
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video":
                    return {
                        "duration_min": round(duration / 60, 1),
                        "width": stream.get("width", 0),
                        "height": stream.get("height", 0),
                        "codec": stream.get("codec_name", ""),
                    }
    except Exception:
        pass
    return {}


# ─── Filename Parsing ─────────────────────────────────────────────────────────

def parse_filename(fname):
    """
    Try to extract show name, season, episode from a filename.
    Handles fansub conventions like:
      [SubGroup] Show Name - 05 (1080p) [HEVC].mkv
      Show.Name.S01E03.720p.BluRay.mkv
      Show Name Season 2 - 13.mkv
    """
    stem = Path(fname).stem

    # Try each episode pattern
    season = None
    episode = None

    for i, pattern in enumerate(EPISODE_PATTERNS):
        match = re.search(pattern, stem)
        if match:
            groups = match.groups()
            if len(groups) == 2:
                season = int(groups[0])
                episode = int(groups[1])
            elif len(groups) == 1:
                episode = int(groups[0])
                # For bare episode numbers, check for season hints
                season_match = re.search(r'[Ss](?:eason)?\s*(\d{1,2})', stem)
                if season_match:
                    season = int(season_match.group(1))
                else:
                    season = 1  # default
            break

    # Extract the show name by removing known patterns
    clean = stem
    for pattern in STRIP_PATTERNS:
        clean = re.sub(pattern, ' ', clean, flags=re.IGNORECASE)

    # Remove episode info from the name
    if episode is not None:
        for pattern in EPISODE_PATTERNS:
            clean = re.sub(pattern, ' ', clean)

    # Clean up
    clean = re.sub(r'[\._]', ' ', clean)  # dots/underscores → spaces
    clean = re.sub(r'\s+', ' ', clean).strip()  # collapse whitespace
    clean = re.sub(r'^\s*-\s*', '', clean)  # leading dashes
    clean = re.sub(r'\s*-\s*$', '', clean)  # trailing dashes
    clean = clean.strip(' -')

    return {
        "raw": fname,
        "parsed_name": clean,
        "season": season,
        "episode": episode,
    }


# ─── LLM Identification ──────────────────────────────────────────────────────

def check_ollama():
    try:
        return requests.get("http://localhost:11434/api/tags", timeout=5).status_code == 200
    except Exception:
        return False

def llm(prompt, model=DEFAULT_MODEL, temperature=0.2):
    try:
        resp = requests.post(
            OLLAMA_URL,
            json={"model": model, "prompt": prompt, "stream": False,
                  "options": {"temperature": temperature, "num_predict": 1024}},
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json().get("response", "").strip()
    except Exception as e:
        error(f"LLM error: {e}")
        return ""


def llm_identify_batch(files_batch, model, name_cache):
    """Use LLM to identify what each file actually is."""
    descriptions = []
    for i, f in enumerate(files_batch):
        parsed = f["_parsed"]
        dur = f["video_info"].get("duration_min", "?")
        res = f["video_info"].get("height", "?")
        descriptions.append(
            f"[{i}] filename=\"{f['name']}\" | folder=\"{f['parent_folder']}\" | "
            f"parsed_name=\"{parsed['parsed_name']}\" | "
            f"season={parsed['season']} ep={parsed['episode']} | "
            f"duration={dur}min | resolution={res}p"
        )

    files_text = "\n".join(descriptions)

    prompt = f"""You are a media identification expert for Jellyfin. Identify each file.

For each file, determine:
1. The CORRECT official title (English preferred, include original if anime)
2. The media type: "anime", "tv", or "movie"
3. Season number (null for movies)
4. Episode number (null for movies)
5. Year of release if you know it
6. AniList ID if it's anime and you know it (null otherwise)

Common patterns:
- "[SubGroup] Title - 05 [1080p].mkv" = anime fansub, episode 5
- "Title.S01E03.720p.mkv" = TV show scene release
- If duration is 80+ minutes and no episode pattern, likely a movie
- If duration is 20-26 minutes, likely anime episode
- If folder name looks like a show name, use it as context

Files:
{files_text}

Respond with ONLY a JSON array. Each element:
{{"index": int, "title": string, "type": "anime"|"tv"|"movie", "season": int|null, "episode": int|null, "year": int|null, "anilist_id": int|null}}

JSON:"""

    response = llm(prompt, model)
    response = response.strip()
    if response.startswith("```"):
        response = response.split("\n", 1)[-1].rsplit("```", 1)[0]

    try:
        return json.loads(response)
    except json.JSONDecodeError:
        match = re.search(r'\[.*\]', response, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except Exception:
                pass
    return []


# ─── AniList API ──────────────────────────────────────────────────────────────

def anilist_search(title):
    """Search AniList for an anime by title. Free API, no key needed."""
    query = """
    query ($search: String) {
        Media(search: $search, type: ANIME) {
            id
            title {
                romaji
                english
                native
            }
            seasonYear
            format
            episodes
            status
            genres
            averageScore
            coverImage {
                large
            }
        }
    }
    """
    try:
        resp = requests.post(
            ANILIST_URL,
            json={"query": query, "variables": {"search": title}},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json().get("data", {}).get("Media")
            if data:
                return {
                    "id": data["id"],
                    "title_english": data["title"].get("english") or data["title"].get("romaji"),
                    "title_romaji": data["title"].get("romaji"),
                    "title_native": data["title"].get("native"),
                    "year": data.get("seasonYear"),
                    "format": data.get("format"),
                    "episodes": data.get("episodes"),
                    "genres": data.get("genres", []),
                    "score": data.get("averageScore"),
                    "cover": data.get("coverImage", {}).get("large"),
                }
    except Exception:
        pass
    return None


def anilist_get_by_id(anilist_id):
    """Get anime details by AniList ID."""
    query = """
    query ($id: Int) {
        Media(id: $id, type: ANIME) {
            id
            title { romaji english native }
            seasonYear
            format
            episodes
            status
            genres
            averageScore
            description(asHtml: false)
            studios(isMain: true) { nodes { name } }
            coverImage { large }
        }
    }
    """
    try:
        resp = requests.post(
            ANILIST_URL,
            json={"query": query, "variables": {"id": anilist_id}},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json().get("data", {}).get("Media")
            if data:
                studios = [s["name"] for s in data.get("studios", {}).get("nodes", [])]
                return {
                    "id": data["id"],
                    "title_english": data["title"].get("english") or data["title"].get("romaji"),
                    "title_romaji": data["title"].get("romaji"),
                    "title_native": data["title"].get("native"),
                    "year": data.get("seasonYear"),
                    "format": data.get("format"),
                    "episodes": data.get("episodes"),
                    "genres": data.get("genres", []),
                    "score": data.get("averageScore"),
                    "description": data.get("description", ""),
                    "studios": studios,
                    "cover": data.get("coverImage", {}).get("large"),
                }
    except Exception:
        pass
    return None


# ─── TMDB API (optional) ─────────────────────────────────────────────────────

def tmdb_search(title, media_type="tv", api_key=None):
    """Search TMDB for a show/movie. Requires free API key."""
    if not api_key:
        return None
    try:
        resp = requests.get(
            f"{TMDB_BASE}/search/{media_type}",
            params={"api_key": api_key, "query": title},
            timeout=10,
        )
        if resp.status_code == 200:
            results = resp.json().get("results", [])
            if results:
                r = results[0]
                name_key = "name" if media_type == "tv" else "title"
                date_key = "first_air_date" if media_type == "tv" else "release_date"
                return {
                    "id": r["id"],
                    "title": r.get(name_key, title),
                    "year": r.get(date_key, "")[:4] if r.get(date_key) else None,
                    "overview": r.get("overview", ""),
                    "vote_average": r.get("vote_average"),
                }
    except Exception:
        pass
    return None


# ─── NFO Metadata Generation ─────────────────────────────────────────────────

def generate_tvshow_nfo(show_info, media_type="anime"):
    """Generate tvshow.nfo for a series folder (Jellyfin/Kodi format)."""
    title = show_info.get("title_english") or show_info.get("title", "Unknown")
    year = show_info.get("year", "")
    genres = show_info.get("genres", [])
    score = show_info.get("score", "")
    description = show_info.get("description", "")
    anilist_id = show_info.get("id", "")
    studios = show_info.get("studios", [])

    # Clean HTML from description
    description = re.sub(r'<[^>]+>', '', description) if description else ""

    genre_xml = "\n".join(f"  <genre>{g}</genre>" for g in genres)
    studio_xml = "\n".join(f"  <studio>{s}</studio>" for s in studios)

    nfo = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<tvshow>
  <title>{_xml_escape(title)}</title>
  <originaltitle>{_xml_escape(show_info.get('title_romaji', title))}</originaltitle>
  <year>{year}</year>
  <plot>{_xml_escape(description)}</plot>
  <rating>{score / 10 if score else ''}</rating>
{genre_xml}
{studio_xml}
  <uniqueid type="anilist" default="true">{anilist_id}</uniqueid>
</tvshow>"""
    return nfo


def generate_episode_nfo(episode_info):
    """Generate episode-level NFO."""
    nfo = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<episodedetails>
  <title>{_xml_escape(episode_info.get('title', ''))}</title>
  <season>{episode_info.get('season', 1)}</season>
  <episode>{episode_info.get('episode', 1)}</episode>
  <aired>{episode_info.get('aired', '')}</aired>
</episodedetails>"""
    return nfo


def generate_movie_nfo(movie_info):
    """Generate movie.nfo."""
    nfo = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<movie>
  <title>{_xml_escape(movie_info.get('title', 'Unknown'))}</title>
  <year>{movie_info.get('year', '')}</year>
  <plot>{_xml_escape(movie_info.get('overview', ''))}</plot>
  <rating>{movie_info.get('vote_average', '')}</rating>
</movie>"""
    return nfo


def _xml_escape(s):
    if not s:
        return ""
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ─── Jellyfin Path Builder ───────────────────────────────────────────────────

def build_jellyfin_path(item, library_root):
    """Build the Jellyfin-compatible destination path."""
    root = Path(library_root)
    media_type = item["type"]
    title = _safe_filename(item["title"])
    year = item.get("year")

    if media_type == "movie":
        folder_name = f"{title} ({year})" if year else title
        return {
            "folder": root / "Movies" / folder_name,
            "filename": f"{folder_name}{item['ext']}",
        }

    elif media_type in ("anime", "tv"):
        base_dir = "Anime" if media_type == "anime" else "Shows"
        folder_name = f"{title} ({year})" if year else title
        season = item.get("season", 1) or 1
        episode = item.get("episode", 1) or 1
        season_folder = f"Season {season:02d}"

        # Jellyfin naming: "Show Name - S01E05 - Episode Title.ext"
        ep_title = item.get("episode_title", "")
        if ep_title:
            filename = f"{title} - S{season:02d}E{episode:02d} - {_safe_filename(ep_title)}{item['ext']}"
        else:
            filename = f"{title} - S{season:02d}E{episode:02d}{item['ext']}"

        return {
            "folder": root / base_dir / folder_name / season_folder,
            "filename": filename,
        }

    return {
        "folder": root / "Unsorted",
        "filename": item["name"],
    }


def _safe_filename(name):
    """Remove characters not allowed in filenames."""
    return re.sub(r'[<>:"/\\|?*]', '', name).strip()


# ─── Interactive Review ───────────────────────────────────────────────────────

def review_identifications(files, identifications):
    """Let user review and fix identifications."""
    header("📋 Review Identifications")

    # Group by show/movie
    groups = defaultdict(list)
    for f, ident in zip(files, identifications):
        key = f"{ident['type']}: {ident['title']}"
        groups[key].append((f, ident))

    rows = []
    for key in sorted(groups):
        items = groups[key]
        media_type = items[0][1]["type"]
        title = items[0][1]["title"]
        year = items[0][1].get("year", "")
        eps = len(items)
        rows.append((media_type.upper(), title, str(year or ""), str(eps)))

    if HAS_RICH:
        table = Table(title="Identified Media")
        table.add_column("Type", style="magenta")
        table.add_column("Title", style="cyan")
        table.add_column("Year", style="yellow")
        table.add_column("Files", justify="right", style="green")
        for row in rows:
            table.add_row(*row)
        console.print(table)
    else:
        print(f"\n  {'Type':<8} {'Title':<40} {'Year':<6} {'Files':>5}")
        print(f"  {'─'*8} {'─'*40} {'─'*6} {'─'*5}")
        for t, title, year, count in rows:
            print(f"  {t:<8} {title:<40} {year:<6} {count:>5}")

    print()

    if not confirm("Look correct?", default=True):
        info("Let's fix issues. Type the title to correct, or 'done'.\n")

        while True:
            fix = ask("Title to fix (or 'done')", default="done")
            if fix.lower() == "done":
                break

            # Find matching items
            matches = []
            for i, (f, ident) in enumerate(zip(files, identifications)):
                if fix.lower() in ident["title"].lower():
                    matches.append(i)

            if not matches:
                warn(f"No matches for '{fix}'.")
                continue

            info(f"Found {len(matches)} file(s) with '{fix}'")
            current = identifications[matches[0]]
            info(f"  Current: {current['type']} / {current['title']} ({current.get('year', '?')})")

            new_title = ask("Correct title?", default=current["title"])
            new_type = ask("Type? (anime/tv/movie)", default=current["type"])
            new_year = ask("Year?", default=str(current.get("year", "")))

            for idx in matches:
                identifications[idx]["title"] = new_title
                identifications[idx]["type"] = new_type
                if new_year:
                    try:
                        identifications[idx]["year"] = int(new_year)
                    except ValueError:
                        pass

            success(f"Updated {len(matches)} file(s)")

    return identifications


# ─── Main Organization ────────────────────────────────────────────────────────

def organize_for_jellyfin(files, identifications, library_root, dry_run=False, copy_mode=False):
    """Move/copy files into Jellyfin structure."""
    root = Path(library_root)
    manifest = []
    shows_with_nfo = set()

    header(f"{'[DRY RUN] ' if dry_run else ''}Organizing for Jellyfin → {root}")

    for f, ident in zip(files, identifications):
        item = {**ident, "ext": f["ext"], "name": f["name"]}
        dest_info = build_jellyfin_path(item, str(root))
        dest_folder = dest_info["folder"]
        dest_file = dest_folder / dest_info["filename"]

        # Handle duplicates
        counter = 1
        while dest_file.exists() and not dry_run:
            stem = Path(dest_info["filename"]).stem
            ext = Path(dest_info["filename"]).suffix
            dest_file = dest_folder / f"{stem}_{counter}{ext}"
            counter += 1

        manifest.append({
            "source": f["path"],
            "destination": str(dest_file),
            "title": ident["title"],
            "type": ident["type"],
        })

        if not dry_run:
            dest_folder.mkdir(parents=True, exist_ok=True)

            if copy_mode:
                shutil.copy2(f["path"], str(dest_file))
            else:
                shutil.move(f["path"], str(dest_file))

            # Copy subtitles too
            for sub_path in f.get("subtitles", []):
                sub_ext = Path(sub_path).suffix
                sub_dest = dest_file.with_suffix(sub_ext)
                if copy_mode:
                    shutil.copy2(sub_path, str(sub_dest))
                else:
                    shutil.move(sub_path, str(sub_dest))

            # Generate NFO for the show folder (once per show)
            show_key = f"{ident['type']}:{ident['title']}"
            if show_key not in shows_with_nfo and ident["type"] in ("anime", "tv"):
                show_folder = dest_folder.parent  # go up from Season XX
                _generate_show_nfo(ident, show_folder)
                shows_with_nfo.add(show_key)

            # Generate episode NFO
            ep_nfo_path = dest_file.with_suffix(".nfo")
            ep_nfo = generate_episode_nfo({
                "title": ident.get("episode_title", ""),
                "season": ident.get("season", 1),
                "episode": ident.get("episode", 1),
            })
            ep_nfo_path.write_text(ep_nfo, encoding="utf-8")

        success(f"{f['name']} → {ident['type']}/{ident['title']}/S{ident.get('season', 0):02d}E{ident.get('episode', 0):02d}")

    # Save manifest
    if not dry_run:
        manifest_path = root / "jellyfin_manifest.json"
        with open(manifest_path, "w") as mf:
            json.dump({
                "timestamp": datetime.datetime.now().isoformat(),
                "files": manifest,
            }, mf, indent=2)

    return manifest


def _generate_show_nfo(ident, show_folder):
    """Generate tvshow.nfo with AniList data if available."""
    show_info = None

    # Try AniList for anime
    if ident["type"] == "anime":
        if ident.get("anilist_id"):
            show_info = anilist_get_by_id(ident["anilist_id"])
        if not show_info:
            show_info = anilist_search(ident["title"])

    if show_info:
        nfo = generate_tvshow_nfo(show_info, ident["type"])
    else:
        # Basic NFO
        nfo = generate_tvshow_nfo({
            "title_english": ident["title"],
            "title_romaji": ident["title"],
            "year": ident.get("year", ""),
            "genres": [],
            "score": None,
            "description": "",
            "studios": [],
            "id": "",
        }, ident["type"])

    nfo_path = show_folder / "tvshow.nfo"
    nfo_path.write_text(nfo, encoding="utf-8")

    # Download cover image if available
    if show_info and show_info.get("cover"):
        try:
            img_resp = requests.get(show_info["cover"], timeout=10)
            if img_resp.status_code == 200:
                poster_path = show_folder / "poster.jpg"
                poster_path.write_bytes(img_resp.content)
        except Exception:
            pass


# ─── Undo ─────────────────────────────────────────────────────────────────────

def undo(manifest_path):
    mp = Path(manifest_path)
    if not mp.exists():
        error(f"Not found: {mp}")
        return
    with open(mp) as f:
        data = json.load(f)

    header("⏪ Undoing Jellyfin Organization")
    for entry in data["files"]:
        src = Path(entry["destination"])
        dest = Path(entry["source"])
        if src.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            success(f"{Path(entry['destination']).name} → back")
        else:
            warn(f"Not found: {src.name}")
    success("Undo complete!")


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="🎬 Jellyfin Media Organizer — fix weird names, add metadata, organize for Jellyfin"
    )
    parser.add_argument("source", nargs="*", help="Folders with media to organize")
    parser.add_argument("--library", "-l", required=False,
                        help="Jellyfin library root (e.g., /Volumes/MySSD/Media/Jellyfin)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model")
    parser.add_argument("--dry-run", action="store_true", help="Preview only")
    parser.add_argument("--copy", action="store_true", help="Copy instead of move")
    parser.add_argument("--batch-size", type=int, default=10, help="Files per LLM batch")
    parser.add_argument("--tmdb-key", help="TMDB API key (optional, for TV/movie lookups)")
    parser.add_argument("--undo", metavar="MANIFEST", help="Undo a previous run")
    parser.add_argument("--type", choices=["auto", "anime", "tv", "movie"], default="auto",
                        help="Override media type detection")
    args = parser.parse_args()

    if args.undo:
        undo(args.undo)
        return

    config = load_config()
    if args.tmdb_key:
        config["tmdb_api_key"] = args.tmdb_key
        save_config(config)

    # Determine source
    source_paths = args.source
    if not source_paths:
        info("Where are your media files?")
        path = ask("Folder path?", default="~/Downloads")
        source_paths = [str(Path(path).expanduser())]

    # Determine library output
    library = args.library or config.get("library_path")
    if not library:
        library = ask(
            "Jellyfin library root?",
            default="/Volumes/MySSD/Media/Jellyfin"
        )
        config["library_path"] = library
        save_config(config)

    header("🎬 Jellyfin Media Organizer")

    # Check Ollama
    if not check_ollama():
        error("Ollama not running! Start with: ollama serve")
        sys.exit(1)
    success(f"Ollama running (model: {args.model})")

    # ── Scan ──
    header("📂 Scanning for Media")
    files = scan_media(source_paths)

    if not files:
        warn("No video files found!")
        return

    total_size = sum(f["size"] for f in files) / (1024**3)
    success(f"Found {len(files)} video files ({total_size:.1f} GB)")

    # Show what we found
    ext_counts = defaultdict(int)
    for f in files:
        ext_counts[f["ext"]] += 1
    info(f"Formats: {dict(ext_counts)}")

    # ── Parse filenames ──
    header("🔍 Parsing Filenames")
    for f in files:
        f["_parsed"] = parse_filename(f["name"])

    # Show parsed results
    parsed_ok = sum(1 for f in files if f["_parsed"]["episode"] is not None)
    info(f"Parsed episode info from {parsed_ok}/{len(files)} filenames")

    if not confirm(f"\nIdentify {len(files)} files using {args.model}?"):
        return

    # ── LLM Identification ──
    header("🤖 AI Identification")
    identifications = []
    name_cache = config.get("name_cache", {})
    batch_size = args.batch_size

    for batch_start in range(0, len(files), batch_size):
        batch_end = min(batch_start + batch_size, len(files))
        batch = files[batch_start:batch_end]

        progress = f"Batch {batch_start//batch_size + 1} ({batch_start+1}–{batch_end})"
        if HAS_RICH:
            with console.status(f"[bold green]Identifying {progress}..."):
                results = llm_identify_batch(batch, args.model, name_cache)
        else:
            print(f"  Identifying {progress}...")
            results = llm_identify_batch(batch, args.model, name_cache)

        # Map results to files
        result_map = {r["index"]: r for r in results if isinstance(r, dict)}

        for i, f in enumerate(batch):
            r = result_map.get(i)
            if r:
                ident = {
                    "title": r.get("title", f["_parsed"]["parsed_name"]),
                    "type": args.type if args.type != "auto" else r.get("type", "tv"),
                    "season": r.get("season") or f["_parsed"]["season"] or 1,
                    "episode": r.get("episode") or f["_parsed"]["episode"] or 1,
                    "year": r.get("year"),
                    "anilist_id": r.get("anilist_id"),
                    "episode_title": "",
                }
            else:
                # Fallback to parsed data
                ident = {
                    "title": f["_parsed"]["parsed_name"] or f["parent_folder"],
                    "type": args.type if args.type != "auto" else "tv",
                    "season": f["_parsed"]["season"] or 1,
                    "episode": f["_parsed"]["episode"] or 1,
                    "year": None,
                    "anilist_id": None,
                    "episode_title": "",
                }

            identifications.append(ident)

            # Cache the identification
            name_cache[f["name"]] = ident["title"]

    config["name_cache"] = name_cache
    save_config(config)

    success(f"Identified {len(identifications)} files")

    # ── AniList enrichment ──
    anime_titles = set()
    for ident in identifications:
        if ident["type"] == "anime":
            anime_titles.add(ident["title"])

    if anime_titles:
        header(f"🔎 AniList Lookup ({len(anime_titles)} anime)")
        for title in anime_titles:
            anilist_data = anilist_search(title)
            if anilist_data:
                success(f"{title} → AniList ID {anilist_data['id']} ({anilist_data['title_english']})")
                # Update identifications with AniList data
                for ident in identifications:
                    if ident["title"] == title and ident["type"] == "anime":
                        ident["anilist_id"] = anilist_data["id"]
                        ident["title"] = anilist_data["title_english"] or title
                        ident["year"] = ident["year"] or anilist_data.get("year")
            else:
                warn(f"{title} — not found on AniList")

    # ── Review ──
    identifications = review_identifications(files, identifications)

    # ── Organize ──
    print()
    mode = "COPY" if args.copy else "MOVE"
    dry = " (DRY RUN)" if args.dry_run else ""
    if not confirm(f"{mode} {len(files)} files into {library}?{dry}"):
        info("Cancelled.")
        return

    manifest = organize_for_jellyfin(
        files, identifications, library,
        dry_run=args.dry_run, copy_mode=args.copy
    )

    # ── Done ──
    print()
    header("✅ Done!")
    types = defaultdict(int)
    for ident in identifications:
        types[ident["type"]] += 1
    info(f"Organized: {dict(types)}")
    info(f"Library: {library}")

    if args.dry_run:
        warn("Dry run — remove --dry-run to actually organize.")
    else:
        info(f"Undo: python3 jellyfin_organizer.py --undo {library}/jellyfin_manifest.json")
        print()
        info("Next steps in Jellyfin:")
        info("  1. Add library paths in Jellyfin Dashboard → Libraries:")
        info(f"     Anime: {library}/Anime")
        info(f"     Shows: {library}/Shows")
        info(f"     Movies: {library}/Movies")
        info("  2. Enable AniList plugin for anime metadata")
        info("  3. Enable TVDB plugin for TV show metadata")
        info("  4. Run 'Scan All Libraries' in Jellyfin Dashboard")

    if not args.dry_run and confirm("Open library in Finder?", default=True):
        os.system(f'open "{library}"')


if __name__ == "__main__":
    main()
