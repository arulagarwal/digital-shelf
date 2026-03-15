#!/usr/bin/env python3
"""
Phone Backup & Photo Importer for Mac
Backs up your phone and imports photos/videos, organizing them by date and trip.

Supports:
- iPhone (via native macOS Image Capture / libimobiledevice)
- Android (via adb or MTP mount)
- Manual import from any folder (phone mounted as drive, SD cards, etc.)
"""

import os
import sys
import json
import shutil
import argparse
import subprocess
import datetime
import re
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

# Try importing Pillow for EXIF
try:
    from PIL import Image
    from PIL.ExifTags import TAGS
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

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
    result = input(f"  {prompt}{suffix}: ").strip()
    return result or default

def confirm(prompt, default=True):
    if HAS_RICH:
        return Confirm.ask(f"  {prompt}", default=default)
    suffix = " [Y/n]" if default else " [y/N]"
    result = input(f"  {prompt}{suffix}: ").strip().lower()
    return not result and default or result in ("y", "yes")


# ─── Phone Detection ─────────────────────────────────────────────────────────

def detect_iphone():
    """Check if an iPhone is connected."""
    try:
        result = subprocess.run(
            ["system_profiler", "SPUSBDataType"],
            capture_output=True, text=True, timeout=10
        )
        return "iPhone" in result.stdout or "iPad" in result.stdout
    except Exception:
        return False

def detect_android():
    """Check if an Android device is connected via ADB."""
    try:
        result = subprocess.run(
            ["adb", "devices"], capture_output=True, text=True, timeout=5
        )
        lines = result.stdout.strip().split("\n")
        # First line is header, actual devices follow
        devices = [l for l in lines[1:] if l.strip() and "device" in l]
        return len(devices) > 0
    except FileNotFoundError:
        return False
    except Exception:
        return False

def find_mounted_phone():
    """Look for phone-like mounted volumes (MTP, PTP, etc.)."""
    volumes = Path("/Volumes")
    phone_hints = ["iphone", "pixel", "samsung", "android", "dcim", "phone"]
    for vol in volumes.iterdir():
        if vol.is_dir() and any(h in vol.name.lower() for h in phone_hints):
            return vol
        # Check for DCIM inside volumes
        dcim = vol / "DCIM"
        if dcim.exists():
            return vol
    return None


# ─── Photo Import ─────────────────────────────────────────────────────────────

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp",
              ".tiff", ".tif", ".raw", ".cr2", ".cr3", ".nef", ".arw", ".dng"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".3gp"}
MEDIA_EXTS = PHOTO_EXTS | VIDEO_EXTS


def import_from_iphone(output_dir):
    """Import photos/videos from iPhone using Image Capture CLI or ifuse."""
    header("📱 iPhone Photo Import")

    # Method 1: Check if Photos app has exported to a known location
    # Method 2: Use ifuse to mount
    # Method 3: Guide user through Image Capture

    # Try ifuse first
    has_ifuse = shutil.which("ifuse") is not None

    if has_ifuse:
        mount_point = Path("/tmp/iphone_mount")
        mount_point.mkdir(exist_ok=True)

        info("Mounting iPhone via ifuse...")
        try:
            subprocess.run(["ifuse", str(mount_point)], check=True, timeout=30)
            dcim = mount_point / "DCIM"
            if dcim.exists():
                return _import_from_folder(dcim, output_dir)
            else:
                warn("DCIM folder not found on iPhone mount")
        except subprocess.CalledProcessError:
            warn("ifuse mount failed — trying alternative method")
        finally:
            subprocess.run(["fusermount", "-u", str(mount_point)], capture_output=True)

    # Fallback: guide user
    print()
    info("For iPhone, the easiest methods are:")
    info("")
    info("  Option A — AirDrop (quickest for a few photos):")
    info("    Select photos on iPhone → AirDrop to Mac")
    info("")
    info("  Option B — Image Capture (built into Mac):")
    info("    1. Connect iPhone via USB")
    info("    2. Open 'Image Capture' app (search in Spotlight)")
    info("    3. Select your iPhone on the left")
    info("    4. Set 'Import To' at the bottom to a folder")
    info("    5. Click 'Import All'")
    info("")
    info("  Option C — iCloud Photos:")
    info("    Photos app → Preferences → iCloud → Download Originals")
    info("    Then point this tool at ~/Pictures/Photos Library.photoslibrary")
    info("")
    info("  Option D — Install ifuse for direct USB access:")
    info("    brew install ifuse libimobiledevice")
    print()

    folder = ask("Path to your imported photos folder (or 'skip')", default="skip")
    if folder.lower() == "skip":
        return []
    return _import_from_folder(Path(folder).expanduser(), output_dir)


def import_from_android(output_dir):
    """Import photos/videos from Android via ADB."""
    header("📱 Android Photo Import")

    info("Pulling photos via ADB...")
    staging = Path(output_dir) / "_android_staging"
    staging.mkdir(parents=True, exist_ok=True)

    # Common Android photo locations
    android_paths = [
        "/sdcard/DCIM/Camera",
        "/sdcard/DCIM",
        "/sdcard/Pictures",
        "/sdcard/Download",
        "/storage/emulated/0/DCIM/Camera",
    ]

    pulled = 0
    for apath in android_paths:
        try:
            result = subprocess.run(
                ["adb", "pull", apath, str(staging)],
                capture_output=True, text=True, timeout=300
            )
            if result.returncode == 0:
                # Count files pulled
                pulled += result.stdout.count("pulled")
                success(f"Pulled from {apath}")
        except Exception as e:
            info(f"Skipping {apath}: {e}")

    if pulled > 0:
        return _import_from_folder(staging, output_dir)
    else:
        warn("No files pulled from Android. Check USB debugging is enabled.")
        return []


def import_from_folder(source_folder, output_dir):
    """Import photos/videos from any folder."""
    return _import_from_folder(Path(source_folder).expanduser().resolve(), output_dir)


def _import_from_folder(source, output_dir):
    """Core import: scan folder for media, extract dates, return file list."""
    output = Path(output_dir)
    files = []

    info(f"Scanning: {source}")

    for fpath in source.rglob("*"):
        if not fpath.is_file():
            continue
        ext = fpath.suffix.lower()
        if ext not in MEDIA_EXTS:
            continue

        date_taken = _get_date_taken(fpath)
        gps = _get_gps(fpath) if ext in PHOTO_EXTS else None

        files.append({
            "path": str(fpath),
            "name": fpath.name,
            "ext": ext,
            "size": fpath.stat().st_size,
            "date_taken": date_taken,
            "gps": gps,
            "is_video": ext in VIDEO_EXTS,
        })

    success(f"Found {len(files)} media files")
    photos = sum(1 for f in files if not f["is_video"])
    videos = sum(1 for f in files if f["is_video"])
    info(f"  {photos} photos, {videos} videos")

    return files


def _get_date_taken(fpath):
    """Get the date a photo/video was taken."""
    # Try EXIF first
    if HAS_PILLOW and fpath.suffix.lower() in PHOTO_EXTS:
        try:
            img = Image.open(fpath)
            exif = img._getexif()
            if exif:
                for tag_id, value in exif.items():
                    tag = TAGS.get(tag_id, tag_id)
                    if tag == "DateTimeOriginal":
                        return datetime.datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
        except Exception:
            pass

    # Try macOS mdls
    try:
        result = subprocess.run(
            ["mdls", "-name", "kMDItemContentCreationDate", str(fpath)],
            capture_output=True, text=True, timeout=5
        )
        match = re.search(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})', result.stdout)
        if match:
            return datetime.datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
    except Exception:
        pass

    # Fallback: file modification time
    try:
        return datetime.datetime.fromtimestamp(fpath.stat().st_mtime)
    except Exception:
        return datetime.datetime.now()


def _get_gps(fpath):
    """Extract GPS coordinates from EXIF."""
    if not HAS_PILLOW:
        return None
    try:
        img = Image.open(fpath)
        exif = img._getexif()
        if not exif:
            return None
        gps_info = exif.get(34853)
        if not gps_info:
            return None

        lat_data = gps_info.get(2)
        lat_ref = gps_info.get(1)
        lon_data = gps_info.get(4)
        lon_ref = gps_info.get(3)

        if lat_data and lon_data:
            lat = sum(float(x) / (60 ** i) for i, x in enumerate(lat_data))
            lon = sum(float(x) / (60 ** i) for i, x in enumerate(lon_data))
            if lat_ref == "S":
                lat = -lat
            if lon_ref == "W":
                lon = -lon
            return {"lat": round(lat, 6), "lon": round(lon, 6)}
    except Exception:
        pass
    return None


# ─── Trip Detection ──────────────────────────────────────────────────────────

def detect_trips(files, gap_days=3):
    """Group photos into trips based on time gaps and GPS clusters."""

    # Sort by date
    dated = [(f, f["date_taken"]) for f in files if f["date_taken"]]
    dated.sort(key=lambda x: x[1])

    if not dated:
        return {"Unsorted": files}

    trips = []
    current_trip = [dated[0]]

    for i in range(1, len(dated)):
        prev_date = dated[i - 1][1]
        curr_date = dated[i][1]

        gap = (curr_date - prev_date).days

        if gap > gap_days:
            trips.append(current_trip)
            current_trip = [dated[i]]
        else:
            current_trip.append(dated[i])

    if current_trip:
        trips.append(current_trip)

    # Name trips
    named_trips = {}
    for trip in trips:
        files_in_trip = [f for f, d in trip]
        start_date = trip[0][1]
        end_date = trip[-1][1]

        if start_date.date() == end_date.date():
            date_label = start_date.strftime("%Y-%m-%d")
        else:
            date_label = f"{start_date.strftime('%Y-%m-%d')}_to_{end_date.strftime('%Y-%m-%d')}"

        # Check if we have GPS for location hint
        gps_files = [f for f in files_in_trip if f.get("gps")]
        location_hint = ""
        if gps_files:
            avg_lat = sum(f["gps"]["lat"] for f in gps_files) / len(gps_files)
            avg_lon = sum(f["gps"]["lon"] for f in gps_files) / len(gps_files)
            location_hint = f"_gps_{avg_lat:.2f}_{avg_lon:.2f}"

        trip_name = f"{date_label}{location_hint}"
        named_trips[trip_name] = files_in_trip

    return named_trips


# ─── Organization ─────────────────────────────────────────────────────────────

def organize_by_date(files, output_dir, structure="year-month"):
    """Organize photos into date-based folders."""
    output = Path(output_dir)
    manifest = []

    for f in files:
        dt = f["date_taken"] or datetime.datetime.now()

        if structure == "year-month":
            dest_dir = output / str(dt.year) / f"{dt.month:02d}-{dt.strftime('%B')}"
        elif structure == "year-month-day":
            dest_dir = output / str(dt.year) / f"{dt.month:02d}" / f"{dt.day:02d}"
        else:
            dest_dir = output / str(dt.year)

        dest = dest_dir / f["name"]

        # Handle duplicates
        counter = 1
        while dest.exists():
            stem = Path(f["name"]).stem
            ext = Path(f["name"]).suffix
            dest = dest_dir / f"{stem}_{counter}{ext}"
            counter += 1

        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f["path"], str(dest))
        manifest.append({"source": f["path"], "destination": str(dest)})

    return manifest


def organize_by_trips(trips, output_dir):
    """Organize photos into trip folders."""
    output = Path(output_dir)
    manifest = []

    for trip_name, files in trips.items():
        trip_dir = output / "Trips" / trip_name

        for f in files:
            dest = trip_dir / f["name"]
            counter = 1
            while dest.exists():
                stem = Path(f["name"]).stem
                ext = Path(f["name"]).suffix
                dest = trip_dir / f"{stem}_{counter}{ext}"
                counter += 1

            trip_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f["path"], str(dest))
            manifest.append({
                "source": f["path"],
                "destination": str(dest),
                "trip": trip_name,
            })

    return manifest


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="📱 Phone Backup & Photo Trip Organizer"
    )
    parser.add_argument("source", nargs="?",
                        help="Folder to import from (or 'phone' to auto-detect)")
    parser.add_argument("--output", "-o", required=True,
                        help="Output directory (e.g., /Volumes/MySSD/Photos)")
    parser.add_argument("--mode", choices=["trips", "date", "both"], default="both",
                        help="Organization mode (default: both)")
    parser.add_argument("--gap", type=int, default=3,
                        help="Days between photos to split trips (default: 3)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview without copying")
    parser.add_argument("--date-structure", choices=["year", "year-month", "year-month-day"],
                        default="year-month", help="Date folder structure")
    args = parser.parse_args()

    header("📱 Phone Backup & Photo Organizer")
    output_dir = Path(args.output).expanduser().resolve()
    print()

    # ── Detect source ──
    files = []

    if args.source and args.source.lower() == "phone":
        # Auto-detect phone
        if detect_iphone():
            success("iPhone detected!")
            files = import_from_iphone(str(output_dir))
        elif detect_android():
            success("Android device detected!")
            files = import_from_android(str(output_dir))
        else:
            mounted = find_mounted_phone()
            if mounted:
                success(f"Found mounted device: {mounted}")
                files = import_from_folder(str(mounted), str(output_dir))
            else:
                error("No phone detected!")
                info("Connect your phone via USB, or specify a folder path instead.")
                return

    elif args.source:
        source = Path(args.source).expanduser().resolve()
        if not source.exists():
            error(f"Not found: {source}")
            return
        files = import_from_folder(str(source), str(output_dir))

    else:
        # Interactive
        info("Where are your photos?")
        info("  1. Connected phone (auto-detect)")
        info("  2. A folder on this Mac")
        info("  3. An external drive / SD card")
        choice = ask("Choice (1/2/3)?", default="2")

        if choice == "1":
            if detect_iphone():
                files = import_from_iphone(str(output_dir))
            elif detect_android():
                files = import_from_android(str(output_dir))
            else:
                error("No phone detected.")
                return
        elif choice in ("2", "3"):
            folder = ask("Folder path?", default="~/Pictures")
            files = import_from_folder(folder, str(output_dir))

    if not files:
        warn("No media files found!")
        return

    # ── Show summary ──
    print()
    header("📊 Summary")

    # Date range
    dates = [f["date_taken"] for f in files if f["date_taken"]]
    if dates:
        earliest = min(dates).strftime("%Y-%m-%d")
        latest = max(dates).strftime("%Y-%m-%d")
        info(f"Date range: {earliest} → {latest}")

    total_size = sum(f["size"] for f in files)
    info(f"Total size: {total_size / (1024**3):.2f} GB")

    # ── Detect trips ──
    if args.mode in ("trips", "both"):
        print()
        header("🗺️  Trip Detection")
        trips = detect_trips(files, gap_days=args.gap)

        if HAS_RICH:
            table = Table(title="Detected Trips")
            table.add_column("Trip", style="cyan")
            table.add_column("Photos", justify="right", style="green")
            table.add_column("Videos", justify="right", style="yellow")
            for name, trip_files in sorted(trips.items()):
                photos = sum(1 for f in trip_files if not f["is_video"])
                videos = sum(1 for f in trip_files if f["is_video"])
                table.add_row(name, str(photos), str(videos))
            console.print(table)
        else:
            for name, trip_files in sorted(trips.items()):
                photos = sum(1 for f in trip_files if not f["is_video"])
                videos = sum(1 for f in trip_files if f["is_video"])
                info(f"  {name}: {photos} photos, {videos} videos")

        # Let user rename trips
        print()
        if confirm("Want to rename any trips? (e.g., give them real names like 'NYC-Trip')"):
            renamed = {}
            for name, trip_files in sorted(trips.items()):
                new_name = ask(f"Name for '{name}'?", default=name)
                renamed[new_name] = trip_files
            trips = renamed

    # ── Organize ──
    print()
    if args.dry_run:
        info("[DRY RUN] Would organize files as follows:")

    if args.mode in ("trips", "both") and trips:
        if not args.dry_run and confirm("Organize into trip folders?"):
            manifest = organize_by_trips(trips, str(output_dir))
            success(f"Organized {len(manifest)} files into {len(trips)} trip folders")

    if args.mode in ("date", "both"):
        date_dir = output_dir / "By-Date"
        if not args.dry_run and confirm(f"Also organize by date into {date_dir}?"):
            manifest = organize_by_date(files, str(date_dir), args.date_structure)
            success(f"Organized {len(manifest)} files by date")

    print()
    header("✅ Done!")
    info(f"Output: {output_dir}")

    if not args.dry_run and confirm("Open in Finder?", default=True):
        os.system(f'open "{output_dir}"')


if __name__ == "__main__":
    main()
