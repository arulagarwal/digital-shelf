#!/usr/bin/env python3
"""
Smart File Agent for Mac
An agentic file organizer that learns how YOU think about your files.
It scans multiple locations, asks intelligent questions, builds a profile
of your projects/categories, and organizes onto your external drive.
"""

import os
import sys
import json
import shutil
import argparse
import mimetypes
import datetime
import hashlib
import re
import requests
from pathlib import Path
from collections import defaultdict

try:
    from rich.console import Console
    from rich.table import Table
    from rich.prompt import Prompt, Confirm
    from rich.panel import Panel
    from rich.tree import Tree
    from rich.columns import Columns
    from rich.markdown import Markdown
    from rich import print as rprint
    HAS_RICH = True
    console = Console()
except ImportError:
    HAS_RICH = False
    console = None

# ─── Constants ────────────────────────────────────────────────────────────────

OLLAMA_URL = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "llama3"
MAX_PREVIEW_CHARS = 2000
CONFIG_DIR = Path.home() / ".file-agent"
PROFILE_PATH = CONFIG_DIR / "profile.json"
HISTORY_PATH = CONFIG_DIR / "history.json"
RULES_PATH = CONFIG_DIR / "rules.json"

TEXT_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".sh",
    ".bash", ".zsh", ".swift", ".rs", ".go", ".java", ".c", ".cpp", ".h",
    ".hpp", ".rb", ".php", ".sql", ".r", ".m", ".tex", ".csv", ".tsv",
    ".xml", ".env", ".gitignore", ".makefile", ".log", ".rst", ".ipynb",
    ".scala", ".kt", ".dart", ".lua", ".pl", ".ex", ".exs", ".hs",
    ".notebook", ".rmd",
}
VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".m4v",
    ".mpg", ".mpeg", ".3gp", ".ogv", ".ts", ".vob", ".hevc",
}
BOOK_EXTENSIONS = {
    ".pdf", ".epub", ".mobi", ".azw", ".azw3", ".kfx", ".djvu",
    ".cbr", ".cbz", ".lit", ".fb2", ".ibooks", ".opf",
}
PHOTO_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif",
    ".tiff", ".tif", ".bmp", ".raw", ".cr2", ".cr3", ".nef", ".arw",
    ".dng", ".orf", ".rw2", ".pef", ".sr2", ".raf",
}
AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".wav", ".aac", ".m4a", ".ogg", ".wma", ".aiff",
    ".alac", ".opus", ".ape",
}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | BOOK_EXTENSIONS | PHOTO_EXTENSIONS | AUDIO_EXTENSIONS

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".idea", ".vscode", ".DS_Store", "build", "dist", ".next",
    ".Trash", ".Spotlight-V100", ".fseventsd", "Library",
}
SKIP_FILES = {".DS_Store", "Thumbs.db", ".gitkeep", ".localized"}

# Default Mac scan locations
DEFAULT_SCAN_PATHS = [
    "~/Downloads",
    "~/Documents",
    "~/Desktop",
    "~/Pictures",
    "~/Movies",
    "~/Music",
]


# ─── Display Helpers ──────────────────────────────────────────────────────────

def header(text):
    if HAS_RICH:
        console.print(Panel(f"[bold]{text}[/bold]", style="cyan", padding=(0, 2)))
    else:
        print(f"\n{'='*60}\n  {text}\n{'='*60}")

def info(text):
    if HAS_RICH:
        console.print(f"  [dim]{text}[/dim]")
    else:
        print(f"  {text}")

def success(text):
    if HAS_RICH:
        console.print(f"  [bold green]✓[/bold green] {text}")
    else:
        print(f"  ✓ {text}")

def warn(text):
    if HAS_RICH:
        console.print(f"  [bold yellow]⚠[/bold yellow] {text}")
    else:
        print(f"  ⚠ {text}")

def error(text):
    if HAS_RICH:
        console.print(f"  [bold red]✗[/bold red] {text}")
    else:
        print(f"  ✗ {text}")

def ask(prompt, default=None):
    if HAS_RICH:
        return Prompt.ask(f"  {prompt}", default=default)
    suffix = f" [{default}]" if default else ""
    result = input(f"  {prompt}{suffix}: ").strip()
    return result or default

def confirm(prompt, default=True):
    if HAS_RICH:
        return Confirm.ask(f"  {prompt}", default=default)
    suffix = " [Y/n]" if default else " [y/N]"
    result = input(f"  {prompt}{suffix}: ").strip().lower()
    if not result:
        return default
    return result in ("y", "yes")

def show_table(title, columns, rows):
    if HAS_RICH:
        table = Table(title=title, show_lines=False, padding=(0, 1))
        for col_name, col_style in columns:
            table.add_column(col_name, style=col_style)
        for row in rows:
            table.add_row(*[str(c) for c in row])
        console.print(table)
    else:
        print(f"\n  {title}")
        widths = [max(len(str(c)) for c in [columns[i][0]] + [r[i] for r in rows]) for i in range(len(columns))]
        hdr = "  ".join(f"{columns[i][0]:<{widths[i]}}" for i in range(len(columns)))
        print(f"  {hdr}")
        print(f"  {'─' * len(hdr)}")
        for row in rows:
            line = "  ".join(f"{str(row[i]):<{widths[i]}}" for i in range(len(columns)))
            print(f"  {line}")


# ─── Profile System ──────────────────────────────────────────────────────────

class UserProfile:
    """Stores and learns the user's organizational preferences."""

    def __init__(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        self.data = self._load()

    def _load(self):
        if PROFILE_PATH.exists():
            with open(PROFILE_PATH) as f:
                return json.load(f)
        return {
            "name": None,
            "scan_paths": [],
            "output_path": None,
            "model": DEFAULT_MODEL,
            "categories": {},       # name -> {description, keywords, file_patterns}
            "rules": [],            # custom sorting rules
            "created": datetime.datetime.now().isoformat(),
            "last_run": None,
            "total_files_organized": 0,
            "onboarded": False,
        }

    def save(self):
        with open(PROFILE_PATH, "w") as f:
            json.dump(self.data, f, indent=2)

    @property
    def is_new(self):
        return not self.data.get("onboarded", False)

    def add_category(self, name, description="", keywords=None, patterns=None):
        self.data["categories"][name] = {
            "description": description,
            "keywords": keywords or [],
            "file_patterns": patterns or [],
            "file_count": 0,
        }
        self.save()

    def update_category_count(self, name, count):
        if name in self.data["categories"]:
            self.data["categories"][name]["file_count"] += count
            self.save()

    def add_rule(self, rule):
        self.data["rules"].append(rule)
        self.save()

    def get_category_context(self):
        """Generate a summary of known categories for LLM context."""
        if not self.data["categories"]:
            return "No categories defined yet."
        lines = []
        for name, info in self.data["categories"].items():
            desc = info.get("description", "")
            kw = ", ".join(info.get("keywords", []))
            lines.append(f"- {name}: {desc} (keywords: {kw})")
        return "\n".join(lines)


# ─── Onboarding ──────────────────────────────────────────────────────────────

def onboard(profile):
    """First-time setup: learn about the user's world."""
    header("👋 Welcome to Smart File Agent")
    print()
    info("I'll ask you some questions to understand how you organize your life.")
    info("This helps me sort your files the way YOU think about them.\n")

    # Name
    name = ask("What's your name?", default="")
    if name:
        profile.data["name"] = name

    # ── Life areas / top-level buckets ──
    header("🏷️  Your Life Categories")
    print()
    info("Let's define the big buckets your files fall into.")
    info("Examples: school, work, personal projects, finances, creative, etc.\n")

    # Pre-seed with what user mentioned
    default_cats = [
        ("NEU", "Northeastern University — school coursework, assignments, notes"),
        ("Projects", "Personal projects — coding, side projects, experiments"),
    ]

    info("Based on what you've told me, I'm starting with:")
    for cat_name, cat_desc in default_cats:
        success(f"{cat_name}: {cat_desc}")
        profile.add_category(
            cat_name,
            description=cat_desc,
            keywords=_extract_keywords(cat_desc),
        )

    print()
    if confirm("Want to add more categories?"):
        while True:
            cat_name = ask("Category name (or 'done')", default="done")
            if cat_name.lower() == "done":
                break
            cat_desc = ask(f"Brief description of '{cat_name}'?", default="")
            keywords = ask("Any keywords? (comma-separated, or Enter to skip)", default="")
            kw_list = [k.strip() for k in keywords.split(",") if k.strip()] if keywords else []
            profile.add_category(cat_name, description=cat_desc, keywords=kw_list)
            success(f"Added: {cat_name}")

    # ── Sub-categories ──
    print()
    header("📂 Sub-categories")
    info("Do any of your categories have sub-groups?\n")
    info("For example:")
    info("  NEU → CS3500, DS4400, Research, Club-Activities")
    info("  Projects → web-apps, ML-experiments, game-dev\n")

    for cat_name in list(profile.data["categories"].keys()):
        subs = ask(
            f"Sub-categories for '{cat_name}'? (comma-separated, or Enter to skip)",
            default=""
        )
        if subs:
            for sub in subs.split(","):
                sub = sub.strip()
                if sub:
                    full_name = f"{cat_name}/{sub}"
                    profile.add_category(
                        full_name,
                        description=f"Sub-category of {cat_name}",
                        keywords=[sub.lower(), cat_name.lower()],
                    )
            success(f"Added sub-categories under {cat_name}")

    # ── Scan paths ──
    print()
    header("📍 Folders to Scan")
    info("Which folders should I look through?\n")

    for p in DEFAULT_SCAN_PATHS:
        expanded = str(Path(p).expanduser())
        if Path(expanded).exists():
            if confirm(f"Scan {p}?", default=True):
                profile.data["scan_paths"].append(expanded)

    # Extra paths
    if confirm("Any other folders to scan?", default=False):
        while True:
            extra = ask("Folder path (or 'done')", default="done")
            if extra.lower() == "done":
                break
            expanded = str(Path(extra).expanduser().resolve())
            if Path(expanded).exists():
                profile.data["scan_paths"].append(expanded)
                success(f"Added: {expanded}")
            else:
                warn(f"Path not found: {expanded}")

    # ── Output path ──
    print()
    header("💾 Output Location")
    info("Where should organized files go?")
    info("Tip: you mentioned a 4TB external SSD — you can set that path later.\n")

    output = ask(
        "Output path (e.g., /Volumes/MySSD/Organized)",
        default=str(Path.home() / "Organized")
    )
    profile.data["output_path"] = str(Path(output).expanduser().resolve())

    # ── Custom rules ──
    print()
    header("📏 Quick Rules (Optional)")
    info("Any rules I should always follow?")
    info("Examples:")
    info('  "PDFs from NEU courses go in NEU/<course-name>"')
    info('  "Screenshots always go in Personal/Screenshots"')
    info('  "Anything with \'homework\' in the name is NEU"\n')

    if confirm("Add any rules?", default=False):
        while True:
            rule = ask("Rule (plain English, or 'done')", default="done")
            if rule.lower() == "done":
                break
            profile.add_rule(rule)
            success(f"Noted: {rule}")

    # ── Finish ──
    profile.data["onboarded"] = True
    profile.save()

    print()
    header("✅ Profile Created!")
    info(f"Saved to: {PROFILE_PATH}")
    info(f"Categories: {len(profile.data['categories'])}")
    info(f"Scan paths: {len(profile.data['scan_paths'])}")
    info(f"Output: {profile.data['output_path']}")
    print()

    return profile


def _extract_keywords(text):
    """Pull simple keywords from a description."""
    stop = {"the", "a", "an", "and", "or", "for", "to", "in", "of", "is", "at", "by"}
    words = re.findall(r'[a-zA-Z]+', text.lower())
    return [w for w in words if len(w) > 2 and w not in stop]


# ─── Media Metadata Helpers ───────────────────────────────────────────────────

def _get_photo_info(fpath):
    """Extract EXIF data from photos: date taken, GPS, camera."""
    try:
        from PIL import Image
        from PIL.ExifTags import TAGS, GPSTAGS
        img = Image.open(fpath)
        exif = img._getexif()
        if not exif:
            return f"Photo: {img.size[0]}x{img.size[1]}"

        info_parts = [f"Photo: {img.size[0]}x{img.size[1]}"]

        # Date taken
        for tag_id, value in exif.items():
            tag = TAGS.get(tag_id, tag_id)
            if tag == "DateTimeOriginal":
                info_parts.append(f"taken={value}")
            elif tag == "Make":
                info_parts.append(f"camera={value}")

        # GPS
        gps_info = exif.get(34853)  # GPSInfo tag
        if gps_info:
            try:
                lat = _gps_to_decimal(gps_info.get(2), gps_info.get(1))
                lon = _gps_to_decimal(gps_info.get(4), gps_info.get(3))
                if lat and lon:
                    info_parts.append(f"gps={lat:.4f},{lon:.4f}")
            except Exception:
                pass

        return " | ".join(info_parts)
    except ImportError:
        return "Photo (install Pillow for EXIF data)"
    except Exception:
        return "Photo"

def _gps_to_decimal(coords, ref):
    """Convert GPS coordinates from EXIF to decimal."""
    if not coords or not ref:
        return None
    d, m, s = [float(x) for x in coords]
    decimal = d + m / 60 + s / 3600
    if ref in ("S", "W"):
        decimal = -decimal
    return decimal

def _get_video_info(fpath):
    """Extract video metadata using ffprobe if available."""
    try:
        import subprocess
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(fpath)],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            data = json.loads(result.stdout)
            fmt = data.get("format", {})
            duration = float(fmt.get("duration", 0))
            mins = int(duration // 60)
            secs = int(duration % 60)
            size_mb = int(fmt.get("size", 0)) / (1024 * 1024)

            # Find video stream for resolution
            res = ""
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video":
                    w = stream.get("width", "?")
                    h = stream.get("height", "?")
                    res = f"{w}x{h}"
                    break

            return f"Video: {mins}m{secs}s | {res} | {size_mb:.0f}MB"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    except Exception:
        pass
    return "Video"

def _get_book_info(fpath, ext):
    """Extract book title/author from epub or PDF."""
    if ext == ".epub":
        try:
            import zipfile
            with zipfile.ZipFile(str(fpath)) as zf:
                # Find the OPF file
                for name in zf.namelist():
                    if name.endswith(".opf"):
                        content = zf.read(name).decode("utf-8", errors="replace")
                        title = re.search(r'<dc:title[^>]*>([^<]+)</dc:title>', content)
                        author = re.search(r'<dc:creator[^>]*>([^<]+)</dc:creator>', content)
                        parts = ["Book (epub)"]
                        if title:
                            parts.append(f"title={title.group(1)}")
                        if author:
                            parts.append(f"author={author.group(1)}")
                        return " | ".join(parts)
        except Exception:
            pass
        return "Book (epub)"

    elif ext == ".pdf":
        try:
            import subprocess
            # Use macOS built-in mdls for PDF metadata
            result = subprocess.run(
                ["mdls", "-name", "kMDItemTitle", "-name", "kMDItemAuthors",
                 "-name", "kMDItemNumberOfPages", str(fpath)],
                capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                output = result.stdout
                parts = ["Book/Doc (pdf)"]
                title_match = re.search(r'kMDItemTitle\s*=\s*"([^"]+)"', output)
                pages_match = re.search(r'kMDItemNumberOfPages\s*=\s*(\d+)', output)
                if title_match:
                    parts.append(f"title={title_match.group(1)}")
                if pages_match:
                    parts.append(f"pages={pages_match.group(1)}")
                return " | ".join(parts)
        except Exception:
            pass
        return "Book/Doc (pdf)"

    elif ext in (".mobi", ".azw", ".azw3", ".kfx"):
        return f"Book (kindle/{ext[1:]})"

    return f"Book ({ext[1:]})"


# ─── File Scanning ────────────────────────────────────────────────────────────

def scan_all_paths(scan_paths, max_depth=4):
    """Scan all configured paths and collect file metadata."""
    all_files = []
    seen = set()

    for scan_path in scan_paths:
        root = Path(scan_path).resolve()
        if not root.exists():
            warn(f"Skipping (not found): {root}")
            continue

        info(f"Scanning: {root}")
        count = 0

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames
                if d not in SKIP_DIRS and not d.startswith(".")
            ]

            depth = len(Path(dirpath).relative_to(root).parts)
            if depth >= max_depth:
                dirnames.clear()
                continue

            for fname in filenames:
                if fname in SKIP_FILES or fname.startswith("."):
                    continue

                fpath = Path(dirpath) / fname
                try:
                    stat = fpath.stat()
                except (PermissionError, OSError):
                    continue

                # Deduplicate by content hash for small files, path for large
                file_id = str(fpath)
                if file_id in seen:
                    continue
                seen.add(file_id)

                ext = fpath.suffix.lower()
                preview = ""
                media_type = "other"

                if ext in TEXT_EXTENSIONS and stat.st_size < 500_000:
                    try:
                        preview = fpath.read_text(errors="replace")[:MAX_PREVIEW_CHARS]
                    except Exception:
                        pass
                    media_type = "text"
                elif ext in VIDEO_EXTENSIONS:
                    media_type = "video"
                    preview = _get_video_info(fpath)
                elif ext in BOOK_EXTENSIONS:
                    media_type = "book"
                    preview = _get_book_info(fpath, ext)
                elif ext in PHOTO_EXTENSIONS:
                    media_type = "photo"
                    preview = _get_photo_info(fpath)
                elif ext in AUDIO_EXTENSIONS:
                    media_type = "audio"

                # Determine source location label
                source = "other"
                path_str = str(fpath).lower()
                if "/downloads" in path_str:
                    source = "downloads"
                elif "/documents" in path_str:
                    source = "documents"
                elif "/desktop" in path_str:
                    source = "desktop"
                elif "/pictures" in path_str or "/photos" in path_str:
                    source = "photos"
                elif "/movies" in path_str:
                    source = "movies"
                elif "/dcim" in path_str:
                    source = "phone-camera"
                elif "/volumes/" in path_str.lower():
                    source = "external-drive"

                all_files.append({
                    "path": str(fpath),
                    "name": fname,
                    "ext": ext,
                    "size": stat.st_size,
                    "modified": datetime.datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    "relative": str(fpath.relative_to(root)),
                    "source_dir": str(root),
                    "source_label": source,
                    "preview": preview,
                    "mime": mimetypes.guess_type(fname)[0] or "unknown",
                    "parent_folder": fpath.parent.name,
                    "media_type": media_type,
                })
                count += 1

        success(f"Found {count} files in {root}")

    return all_files


# ─── LLM Integration ─────────────────────────────────────────────────────────

def check_ollama():
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=5)
        return r.status_code == 200
    except Exception:
        return False

def llm(prompt, model=DEFAULT_MODEL, temperature=0.3):
    """Query the local LLM."""
    try:
        resp = requests.post(
            OLLAMA_URL,
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": temperature, "num_predict": 2048},
            },
            timeout=180,
        )
        resp.raise_for_status()
        return resp.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        error("Cannot connect to Ollama. Is it running? Start with: ollama serve")
        sys.exit(1)
    except Exception as e:
        error(f"LLM error: {e}")
        return ""


def build_system_context(profile):
    """Build the context the LLM needs to understand the user's world."""
    cats = profile.get_category_context()
    rules = "\n".join(f"- {r}" for r in profile.data.get("rules", [])) or "None"

    return f"""You are a file organization agent for {profile.data.get('name', 'the user')}.

KNOWN CATEGORIES:
{cats}

USER RULES:
{rules}

Your job:
1. Classify files into the user's existing categories (or subcategories like "NEU/CS3500")
2. If a file doesn't fit any category, suggest a new one
3. Use the EXACT category names the user defined — don't invent variations
4. For ambiguous files, mark them as "ask-user" so we can ask
5. Think about context clues: folder names, file names, content, dates"""


def classify_batch_smart(files_batch, profile, model):
    """Classify a batch with full profile context."""
    context = build_system_context(profile)

    file_descriptions = []
    for i, f in enumerate(files_batch):
        desc = (
            f"[{i}] name={f['name']} | ext={f['ext'] or 'none'} | "
            f"size={f['size']}B | from={f['source_label']}/"
            f"{f['parent_folder']} | modified={f['modified'][:10]}"
        )
        if f["preview"]:
            desc += f"\n    preview: {f['preview'][:400]}"
        file_descriptions.append(desc)

    files_text = "\n".join(file_descriptions)
    cat_names = list(profile.data["categories"].keys())

    prompt = f"""{context}

Classify these files. Use ONLY these categories (or "ask-user" if truly ambiguous):
{json.dumps(cat_names)}

You may also suggest a NEW category if none fit — use the format "NEW:category-name".

Files:
{files_text}

Respond with ONLY a JSON array. Each element: {{"index": int, "category": string, "confidence": "high"|"medium"|"low", "reason": string}}
JSON:"""

    response = llm(prompt, model)
    response = response.strip()
    if response.startswith("```"):
        response = response.split("\n", 1)[-1].rsplit("```", 1)[0]

    try:
        results = json.loads(response)
        return results
    except (json.JSONDecodeError, KeyError):
        match = re.search(r'\[.*\]', response, re.DOTALL)
        if match:
            try:
                return json.loads(match.group())
            except Exception:
                pass
    return []


def agent_ask_about_unclear(file_info, profile, model):
    """Agent asks a smart, contextual question about an ambiguous file."""
    context = build_system_context(profile)

    prompt = f"""{context}

I found a file I'm not sure about. Generate ONE short, specific question to ask the user
that will help me classify it. Be conversational.

File: {file_info['name']}
Type: {file_info['ext'] or 'no extension'}
Location: {file_info['source_label']}/{file_info['parent_folder']}
Size: {file_info['size']} bytes
{('Preview: ' + file_info['preview'][:500]) if file_info['preview'] else ''}

Respond with ONLY the question, nothing else."""

    return llm(prompt, model, temperature=0.5)


def agent_classify_from_answer(file_info, user_answer, profile, model):
    """Given the user's answer, classify the file."""
    context = build_system_context(profile)
    cat_names = list(profile.data["categories"].keys())

    prompt = f"""{context}

File: {file_info['name']} ({file_info['ext'] or 'no ext'})
I asked the user about this file and they said: "{user_answer}"

Which category does this belong to? Choose from: {json.dumps(cat_names)}
Or respond with NEW:category-name if a new category is needed.

Respond with ONLY the category name."""

    result = llm(prompt, model).strip().strip('"').strip("'")
    return result


# ─── Smart Agent Loop ─────────────────────────────────────────────────────────

def agent_organize(files, profile, model, batch_size=12):
    """The main agent loop: classify, ask questions, learn, organize."""

    classifications = [None] * len(files)
    confidences = [None] * len(files)
    reasons = [None] * len(files)
    ask_user_indices = []

    # ── Phase 1: Batch classification ──
    header("🤖 Phase 1: AI Classification")
    total_batches = (len(files) + batch_size - 1) // batch_size

    for batch_num in range(total_batches):
        start = batch_num * batch_size
        end = min(start + batch_size, len(files))
        batch = files[start:end]

        progress = f"Batch {batch_num+1}/{total_batches} ({start+1}–{end} of {len(files)})"
        if HAS_RICH:
            with console.status(f"[bold green]Classifying {progress}..."):
                results = classify_batch_smart(batch, profile, model)
        else:
            print(f"  Classifying {progress}...")
            results = classify_batch_smart(batch, profile, model)

        for r in results:
            try:
                idx = start + int(r["index"])
                cat = r.get("category", "misc")
                conf = r.get("confidence", "medium")
                reason = r.get("reason", "")

                if cat == "ask-user":
                    ask_user_indices.append(idx)
                    continue

                # Handle new category suggestions
                if cat.startswith("NEW:"):
                    new_cat = cat[4:].strip()
                    if new_cat not in profile.data["categories"]:
                        profile.add_category(new_cat, description=f"Auto-suggested: {reason}")
                    cat = new_cat

                classifications[idx] = cat
                confidences[idx] = conf
                reasons[idx] = reason
            except (ValueError, IndexError):
                continue

        # Catch any missed files
        for i in range(start, end):
            if classifications[i] is None and i not in ask_user_indices:
                ask_user_indices.append(i)

    # Count results
    classified = sum(1 for c in classifications if c is not None)
    success(f"Classified {classified}/{len(files)} files automatically")
    if ask_user_indices:
        info(f"{len(ask_user_indices)} files need your input")

    # Show confidence breakdown
    conf_counts = defaultdict(int)
    for c in confidences:
        if c:
            conf_counts[c] += 1
    if conf_counts:
        info(f"Confidence: {dict(conf_counts)}")

    # ── Phase 2: Ask about unclear files ──
    if ask_user_indices:
        print()
        header(f"💬 Phase 2: Questions About {len(ask_user_indices)} Files")
        info("I'll ask about files I'm unsure about.\n")

        for idx in ask_user_indices:
            f = files[idx]
            print()
            if HAS_RICH:
                console.print(f"  [bold]📄 {f['name']}[/bold] [dim]({f['source_label']}/{f['parent_folder']})[/dim]")
            else:
                print(f"  📄 {f['name']} ({f['source_label']}/{f['parent_folder']})")

            # Agent generates a smart question
            question = agent_ask_about_unclear(f, profile, model)
            if not question:
                question = f"What project or category does '{f['name']}' belong to?"

            answer = ask(question, default="skip")

            if answer.lower() == "skip":
                classifications[idx] = "Unsorted"
                confidences[idx] = "skipped"
            else:
                cat = agent_classify_from_answer(f, answer, profile, model)

                # Handle new categories
                if cat.startswith("NEW:"):
                    cat = cat[4:].strip()
                    if cat not in profile.data["categories"]:
                        if confirm(f"Create new category '{cat}'?"):
                            desc = ask(f"Brief description of '{cat}'?", default="")
                            profile.add_category(cat, description=desc)
                        else:
                            cat = ask("Which existing category?", default="Unsorted")

                # Validate against known categories
                if cat not in profile.data["categories"] and cat != "Unsorted":
                    closest = _find_closest_category(cat, profile.data["categories"])
                    if closest:
                        if confirm(f"Did you mean '{closest}'?"):
                            cat = closest
                        else:
                            if confirm(f"Create new category '{cat}'?"):
                                profile.add_category(cat, description="")
                            else:
                                cat = "Unsorted"

                classifications[idx] = cat
                confidences[idx] = "user-confirmed"

    # ── Phase 3: Review low-confidence classifications ──
    low_conf = [
        i for i, c in enumerate(confidences)
        if c == "low" and classifications[i] is not None
    ]

    if low_conf:
        print()
        header(f"🔍 Phase 3: Quick Review ({len(low_conf)} low-confidence)")
        info("These are my best guesses but I'm not very sure:\n")

        for idx in low_conf:
            f = files[idx]
            cat = classifications[idx]
            reason = reasons[idx] or ""
            if HAS_RICH:
                console.print(
                    f"  [bold]{f['name']}[/bold] → [cyan]{cat}[/cyan] "
                    f"[dim]({reason})[/dim]"
                )
            else:
                print(f"  {f['name']} → {cat} ({reason})")

            if not confirm("Correct?", default=True):
                new_cat = ask("Which category?", default=cat)
                classifications[idx] = new_cat
                confidences[idx] = "user-corrected"

    # Fill any remaining None
    for i, c in enumerate(classifications):
        if c is None:
            classifications[i] = "Unsorted"

    return classifications, confidences


def _find_closest_category(name, categories):
    """Simple fuzzy match for category names."""
    name_lower = name.lower().replace("-", "").replace("_", "").replace(" ", "")
    for cat in categories:
        cat_lower = cat.lower().replace("-", "").replace("_", "").replace(" ", "")
        if name_lower in cat_lower or cat_lower in name_lower:
            return cat
    return None


# ─── Review & Organize ───────────────────────────────────────────────────────

def review_summary(files, classifications, profile):
    """Show a summary and let user make final adjustments."""
    header("📋 Organization Summary")

    groups = defaultdict(list)
    for f, cat in zip(files, classifications):
        groups[cat].append(f)

    rows = []
    for cat in sorted(groups):
        file_list = groups[cat]
        samples = ", ".join(f["name"] for f in file_list[:3])
        if len(file_list) > 3:
            samples += f" +{len(file_list)-3} more"
        total_size = sum(f["size"] for f in file_list)
        size_str = _human_size(total_size)
        rows.append((cat, str(len(file_list)), size_str, samples))

    show_table(
        "Files by Category",
        [("Category", "cyan"), ("Files", "green"), ("Size", "yellow"), ("Sample Files", "dim")],
        rows,
    )

    print()
    info(f"Total: {len(files)} files across {len(groups)} categories")
    print()

    # Adjustments
    if confirm("Make any changes?", default=False):
        while True:
            print()
            action = ask("Action? (rename / merge / move / list / done)", default="done").lower()

            if action == "done":
                break

            elif action == "rename":
                old = ask("Rename which category?")
                if old not in groups:
                    warn(f"'{old}' not found. Available: {', '.join(sorted(groups))}")
                    continue
                new = ask("New name?")
                for i, cat in enumerate(classifications):
                    if cat == old:
                        classifications[i] = new
                success(f"Renamed '{old}' → '{new}'")
                # Rebuild groups
                groups = defaultdict(list)
                for f, cat in zip(files, classifications):
                    groups[cat].append(f)

            elif action == "merge":
                src = ask("Merge which category?")
                tgt = ask("Into which category?")
                for i, cat in enumerate(classifications):
                    if cat == src:
                        classifications[i] = tgt
                success(f"Merged '{src}' into '{tgt}'")
                groups = defaultdict(list)
                for f, cat in zip(files, classifications):
                    groups[cat].append(f)

            elif action == "move":
                query = ask("Filename to search for?")
                matches = [(i, f) for i, f in enumerate(files) if query.lower() in f["name"].lower()]
                if not matches:
                    warn("No matches.")
                    continue
                for idx, f in matches:
                    info(f"  {f['name']} → currently '{classifications[idx]}'")
                new_cat = ask("Move to?")
                for idx, _ in matches:
                    classifications[idx] = new_cat
                success(f"Moved {len(matches)} file(s)")

            elif action == "list":
                cat = ask("Which category?")
                if cat in groups:
                    for f in groups[cat]:
                        info(f"  {f['name']} ({f['source_label']}/{f['parent_folder']})")
                else:
                    warn(f"'{cat}' not found.")

    return classifications


def execute_organization(files, classifications, output_dir, dry_run=False, copy_mode=False):
    """Move/copy files into organized structure."""
    output = Path(output_dir).resolve()
    manifest = []

    header(f"{'[DRY RUN] ' if dry_run else ''}Organizing → {output}")

    moved = 0
    errors_count = 0

    for f, cat in zip(files, classifications):
        src = Path(f["path"])
        if not src.exists():
            warn(f"Missing: {f['name']}")
            errors_count += 1
            continue

        # Handle subcategories as nested folders (NEU/CS3500 → NEU/CS3500/)
        dest_dir = output / cat
        dest = dest_dir / f["name"]

        # Deduplicate
        counter = 1
        while dest.exists():
            stem = src.stem
            dest = dest_dir / f"{stem}_{counter}{src.suffix}"
            counter += 1

        manifest.append({
            "source": str(src),
            "destination": str(dest),
            "category": cat,
            "name": f["name"],
            "size": f["size"],
        })

        if not dry_run:
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                if copy_mode:
                    shutil.copy2(str(src), str(dest))
                else:
                    shutil.move(str(src), str(dest))
                moved += 1
            except Exception as e:
                error(f"Failed: {f['name']} — {e}")
                errors_count += 1
        else:
            moved += 1

        if moved % 50 == 0 and moved > 0:
            info(f"  ...processed {moved} files")

    # Save manifest
    manifest_data = {
        "timestamp": datetime.datetime.now().isoformat(),
        "dry_run": dry_run,
        "copy_mode": copy_mode,
        "output_dir": str(output),
        "total_files": len(files),
        "moved": moved,
        "errors": errors_count,
        "files": manifest,
    }

    if not dry_run:
        manifest_path = output / "organized_manifest.json"
        with open(manifest_path, "w") as mf:
            json.dump(manifest_data, mf, indent=2)

    # Also save to history
    try:
        history = []
        if HISTORY_PATH.exists():
            with open(HISTORY_PATH) as hf:
                history = json.load(hf)
        history.append({
            "timestamp": manifest_data["timestamp"],
            "files_organized": moved,
            "categories_used": len(set(classifications)),
            "dry_run": dry_run,
        })
        with open(HISTORY_PATH, "w") as hf:
            json.dump(history, hf, indent=2)
    except Exception:
        pass

    return manifest_data


def undo(manifest_path):
    """Undo a previous run."""
    mp = Path(manifest_path)
    if not mp.exists():
        error(f"Manifest not found: {mp}")
        return

    with open(mp) as f:
        data = json.load(f)

    if data.get("dry_run"):
        warn("That was a dry run — nothing to undo.")
        return

    header("⏪ Undoing Organization")
    for entry in data["files"]:
        src = Path(entry["destination"])
        dest = Path(entry["source"])
        if src.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
            success(f"{entry['name']} → back")
        else:
            warn(f"Not found: {entry['name']}")

    success("Undo complete!")


def _human_size(nbytes):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(nbytes) < 1024.0:
            return f"{nbytes:.1f}{unit}"
        nbytes /= 1024.0
    return f"{nbytes:.1f}PB"


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="🧠 Smart File Agent — learns how YOU organize"
    )
    parser.add_argument("paths", nargs="*", help="Override scan paths")
    parser.add_argument("--model", help="Ollama model (default: from profile or llama3)")
    parser.add_argument("--output", help="Override output directory")
    parser.add_argument("--depth", type=int, default=4, help="Max scan depth (default: 4)")
    parser.add_argument("--dry-run", action="store_true", help="Preview only")
    parser.add_argument("--copy", action="store_true", help="Copy instead of move")
    parser.add_argument("--batch-size", type=int, default=12, help="Files per LLM batch")
    parser.add_argument("--reset", action="store_true", help="Reset profile and start over")
    parser.add_argument("--undo", metavar="MANIFEST", help="Undo a previous run")
    parser.add_argument("--show-profile", action="store_true", help="Show current profile")
    parser.add_argument("--add-path", metavar="PATH", help="Add a scan path to profile")
    parser.add_argument("--add-category", metavar="NAME", help="Add a category to profile")
    args = parser.parse_args()

    # Load or create profile
    profile = UserProfile()

    if args.reset:
        if confirm("Reset your profile? This erases all learned preferences."):
            PROFILE_PATH.unlink(missing_ok=True)
            profile = UserProfile()
            success("Profile reset.")
        return

    if args.undo:
        undo(args.undo)
        return

    if args.show_profile:
        header("📇 Your Profile")
        print(json.dumps(profile.data, indent=2))
        return

    if args.add_path:
        p = str(Path(args.add_path).expanduser().resolve())
        if Path(p).exists():
            profile.data["scan_paths"].append(p)
            profile.save()
            success(f"Added scan path: {p}")
        else:
            error(f"Path not found: {p}")
        return

    if args.add_category:
        desc = ask(f"Description for '{args.add_category}'?", default="")
        profile.add_category(args.add_category, description=desc)
        success(f"Added category: {args.add_category}")
        return

    # ── Welcome / Onboarding ──
    if profile.is_new:
        profile = onboard(profile)
        if not confirm("\nReady to scan and organize now?"):
            info("Run `python3 agent.py` when you're ready!")
            return

    # ── Pre-flight checks ──
    header("🧠 Smart File Agent")
    name = profile.data.get("name", "")
    if name:
        info(f"Welcome back, {name}!")

    if not check_ollama():
        error("Ollama is not running!")
        info("Start with: ollama serve  (or open the Ollama app)")
        sys.exit(1)

    model = args.model or profile.data.get("model", DEFAULT_MODEL)
    success(f"Ollama running (model: {model})")

    # Determine scan paths
    scan_paths = args.paths if args.paths else profile.data.get("scan_paths", [])
    if not scan_paths:
        scan_paths = [str(Path(p).expanduser()) for p in DEFAULT_SCAN_PATHS]

    # Expand and validate
    scan_paths = [str(Path(p).expanduser().resolve()) for p in scan_paths]
    scan_paths = [p for p in scan_paths if Path(p).exists()]

    if not scan_paths:
        error("No valid scan paths!")
        info("Add paths: python3 agent.py --add-path ~/Documents")
        return

    output_dir = args.output or profile.data.get("output_path", str(Path.home() / "Organized"))

    info(f"Scanning: {', '.join(scan_paths)}")
    info(f"Output:   {output_dir}")
    info(f"Categories: {len(profile.data['categories'])}")
    print()

    # ── Scan ──
    header("📂 Scanning Files")
    files = scan_all_paths(scan_paths, max_depth=args.depth)

    if not files:
        warn("No files found!")
        return

    # Quick stats
    total_size = sum(f["size"] for f in files)
    ext_counts = defaultdict(int)
    source_counts = defaultdict(int)
    for f in files:
        ext_counts[f["ext"] or "(none)"] += 1
        source_counts[f["source_label"]] += 1

    print()
    success(f"Found {len(files)} files ({_human_size(total_size)} total)")
    info(f"Sources: {dict(source_counts)}")
    top_exts = sorted(ext_counts.items(), key=lambda x: -x[1])[:10]
    info(f"Top types: {', '.join(f'{e}({n})' for e, n in top_exts)}")
    print()

    if not confirm(f"Classify {len(files)} files using {model}?"):
        return

    # ── Agent Classification ──
    classifications, confidences = agent_organize(files, profile, model, args.batch_size)

    # ── Review ──
    print()
    classifications = review_summary(files, classifications, profile)

    # ── Execute ──
    print()
    mode = "COPY" if args.copy else "MOVE"
    dry = " (DRY RUN)" if args.dry_run else ""
    if not confirm(f"{mode} {len(files)} files to {output_dir}?{dry}"):
        info("Cancelled.")
        return

    result = execute_organization(
        files, classifications, output_dir,
        dry_run=args.dry_run, copy_mode=args.copy
    )

    # Update profile stats
    profile.data["last_run"] = datetime.datetime.now().isoformat()
    profile.data["total_files_organized"] += result["moved"]
    # Update category counts
    for cat in classifications:
        profile.update_category_count(cat, 1)
    profile.save()

    # ── Done ──
    print()
    header("✅ Complete!")
    success(f"{result['moved']} files organized into {len(set(classifications))} categories")
    if result["errors"]:
        warn(f"{result['errors']} errors (check manifest for details)")
    info(f"Output: {output_dir}")
    if args.dry_run:
        warn("This was a dry run. Remove --dry-run to actually move files.")
    else:
        info(f"Undo: python3 agent.py --undo {output_dir}/organized_manifest.json")

    if not args.dry_run and confirm("Open in Finder?", default=True):
        os.system(f'open "{output_dir}"')


if __name__ == "__main__":
    main()
