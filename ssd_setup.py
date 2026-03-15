#!/usr/bin/env python3
"""
SSD Setup Helper for Mac
Helps you partition and configure your external SSD for:
  - Time Machine backups
  - Organized file storage (via Smart File Agent)
  - Phone backups

Run: python3 ssd_setup.py /Volumes/YOUR_SSD_NAME
"""

import os
import sys
import subprocess
import json
from pathlib import Path

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.prompt import Prompt, Confirm
    HAS_RICH = True
    console = Console()
except ImportError:
    HAS_RICH = False
    console = None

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


def detect_external_drives():
    """Find external drives."""
    drives = []
    volumes = Path("/Volumes")
    for vol in volumes.iterdir():
        if vol.is_dir() and vol.name not in ("Macintosh HD", "Macintosh HD - Data"):
            try:
                usage = os.statvfs(str(vol))
                total_gb = (usage.f_frsize * usage.f_blocks) / (1024**3)
                free_gb = (usage.f_frsize * usage.f_bavail) / (1024**3)
                drives.append({
                    "name": vol.name,
                    "path": str(vol),
                    "total_gb": total_gb,
                    "free_gb": free_gb,
                })
            except Exception:
                drives.append({"name": vol.name, "path": str(vol), "total_gb": 0, "free_gb": 0})
    return drives


def create_folder_structure(base_path):
    """Create the recommended folder structure on the SSD."""
    base = Path(base_path)

    folders = {
        "Organized": "Smart File Agent output — your organized files",
        "Organized/NEU": "School files (Northeastern)",
        "Organized/Projects": "Personal projects",
        "Photos": "Phone photos organized by trip and date",
        "Photos/Trips": "Trip-based photo folders",
        "Photos/By-Date": "Date-based photo folders",
        "Media": "Books, videos, music",
        "Media/Books": "EPUBs, PDFs, Kindle books",
        "Media/Videos": "Personal videos, recorded lectures, etc.",
        "Media/Music": "Music library",
        "Media/Jellyfin": "Jellyfin media server library",
        "Media/Jellyfin/Anime": "Anime (AniList-tagged)",
        "Media/Jellyfin/Shows": "TV shows (TVDB-tagged)",
        "Media/Jellyfin/Movies": "Movies",
        "Archive": "Old files you want to keep but rarely access",
    }

    header("📁 Creating Folder Structure")

    for folder, desc in folders.items():
        full_path = base / folder
        full_path.mkdir(parents=True, exist_ok=True)
        success(f"{folder}/ — {desc}")

    return folders


def setup_time_machine_guide(ssd_path):
    """Guide user through Time Machine + iPhone backup setup."""
    header("⏰ Time Machine + iPhone Backup Setup")
    print()
    info("RECOMMENDED: Partition your 4TB SSD into two volumes:")
    info("  • TimeMachine (1.5 TB) — for Mac + iPhone local backups")
    info("  • Storage (2.5 TB) — for organized files, media, Jellyfin")
    print()

    info("━━━ Step 1: Partition the SSD ━━━")
    info("")
    info("  1. Open Disk Utility (Spotlight → 'Disk Utility')")
    info("  2. Click 'View' → 'Show All Devices'")
    info("  3. Select the PHYSICAL SSD (top-level, not any volume under it)")
    info("  4. Click 'Partition' in the toolbar")
    info("  5. Click '+' to add a partition")
    info("  6. Set up:")
    info("     Partition 1: Name='TimeMachine'  Size=1.5 TB  Format=APFS")
    info("     Partition 2: Name='Storage'      Size=2.5 TB  Format=APFS")
    info("  7. Click 'Apply' → 'Partition'")
    info("  8. Wait for it to finish (may take a few minutes)")
    print()

    info("━━━ Step 2: Enable Time Machine ━━━")
    info("")
    info("  1. System Settings → General → Time Machine")
    info("  2. Click '+' → Select the 'TimeMachine' partition")
    info("  3. Toggle ON 'Back Up Automatically'")
    info("  4. Your Mac will start backing up in the background")
    print()

    info("━━━ Step 3: iPhone Local Backup (via Finder) ━━━")
    info("")
    info("  Time Machine backs up your Mac. For your iPhone, use Finder:")
    info("")
    info("  1. Connect iPhone to Mac via USB cable")
    info("  2. Open Finder → iPhone appears in the sidebar")
    info("  3. Click your iPhone in the sidebar")
    info("  4. In the General tab:")
    info("     ✓ Select 'Back up all of the data on your iPhone to this Mac'")
    info("     ✓ Check 'Encrypt local backup' (includes Health, passwords, etc.)")
    info("     ✓ Set a backup password you'll remember!")
    info("  5. Click 'Back Up Now'")
    info("")
    info("  iPhone backups are stored on your Mac at:")
    info("  ~/Library/Application Support/MobileSync/Backup/")
    info("  Time Machine will then back up THAT folder to the SSD automatically.")
    info("")
    info("  Tip: To back up directly to the SSD, you can create a symlink:")
    info(f"    ln -s /Volumes/TimeMachine/iPhoneBackups ~/Library/Application\\ Support/MobileSync/Backup")
    info("")
    info("  Note: macOS Mojave or earlier uses iTunes instead of Finder.")
    print()

    info("━━━ Step 4: Photo Workflow ━━━")
    info("")
    info("  After iPhone backup, import photos to the Storage partition:")
    info(f"    python3 phone_backup.py phone --output /Volumes/Storage/Photos")
    info("")
    info("  This copies photos separately and organizes them by trip/date,")
    info("  while the full iPhone backup stays safe in Time Machine.")
    print()


def generate_backup_script(ssd_path):
    """Generate an rsync-based backup script as a TM alternative."""
    ssd = Path(ssd_path)
    script_path = ssd / "backup_sync.sh"

    script = f"""#!/bin/bash
# ─────────────────────────────────────────────────────────────
# Backup Sync Script — rsync-based Time Machine alternative
# Run: bash {script_path}
# Schedule: add to crontab for automatic backups
# ─────────────────────────────────────────────────────────────

set -e

SSD="{ssd}"
BACKUP_DIR="$SSD/Backups"
TIMESTAMP=$(date +%Y-%m-%d_%H%M)
LATEST="$BACKUP_DIR/latest"

echo ""
echo "🔄 Starting backup — $TIMESTAMP"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Create backup directory
mkdir -p "$BACKUP_DIR/$TIMESTAMP"

# ── What to back up ──
# Add or remove paths as needed
SOURCES=(
    "$HOME/Documents"
    "$HOME/Desktop"
    "$HOME/Downloads"
    "$HOME/Projects"
    "$HOME/.file-agent"
)

# ── What to exclude ──
EXCLUDES=(
    --exclude='.DS_Store'
    --exclude='node_modules'
    --exclude='.git'
    --exclude='__pycache__'
    --exclude='.venv'
    --exclude='*.pyc'
    --exclude='.Trash'
)

for SRC in "${{SOURCES[@]}}"; do
    if [ -d "$SRC" ]; then
        DIRNAME=$(basename "$SRC")
        echo "  📂 Backing up $DIRNAME..."

        # Use hard links to previous backup for deduplication (like TM)
        LINK_DEST=""
        if [ -d "$LATEST/$DIRNAME" ]; then
            LINK_DEST="--link-dest=$LATEST/$DIRNAME"
        fi

        rsync -a --delete $LINK_DEST "${{EXCLUDES[@]}}" \\
            "$SRC/" "$BACKUP_DIR/$TIMESTAMP/$DIRNAME/"

        echo "  ✓ $DIRNAME done"
    else
        echo "  ⚠ Skipping $SRC (not found)"
    fi
done

# Update "latest" symlink
rm -f "$LATEST"
ln -s "$BACKUP_DIR/$TIMESTAMP" "$LATEST"

# ── Cleanup old backups (keep last 30) ──
echo ""
echo "🧹 Cleaning old backups..."
cd "$BACKUP_DIR"
ls -d 20*/ 2>/dev/null | sort | head -n -30 | while read dir; do
    echo "  Removing $dir"
    rm -rf "$dir"
done

# ── Summary ──
BACKUP_SIZE=$(du -sh "$BACKUP_DIR/$TIMESTAMP" | cut -f1)
echo ""
echo "✅ Backup complete!"
echo "  Size: $BACKUP_SIZE"
echo "  Location: $BACKUP_DIR/$TIMESTAMP"
echo ""

# ── Optional: schedule this script ──
# To run daily at 2am, add to crontab:
#   crontab -e
#   0 2 * * * bash {script_path} >> {ssd}/backup.log 2>&1
"""

    with open(script_path, "w") as f:
        f.write(script)
    os.chmod(str(script_path), 0o755)

    return script_path


def main():
    header("💾 SSD Setup Helper")
    print()

    # Detect drives
    drives = detect_external_drives()

    if drives:
        info("External drives detected:")
        for i, d in enumerate(drives):
            info(f"  [{i+1}] {d['name']} — {d['total_gb']:.0f} GB total, {d['free_gb']:.0f} GB free")
            info(f"      Path: {d['path']}")
        print()
    else:
        warn("No external drives detected.")
        info("Connect your SSD and try again, or enter the path manually.")
        print()

    # Select drive
    if len(sys.argv) > 1:
        ssd_path = sys.argv[1]
    elif drives:
        choice = ask(f"Which drive? (1-{len(drives)}, or enter a path)", default="1")
        try:
            idx = int(choice) - 1
            ssd_path = drives[idx]["path"]
        except (ValueError, IndexError):
            ssd_path = choice
    else:
        ssd_path = ask("SSD path?", default="/Volumes/MySSD")

    ssd_path = str(Path(ssd_path).resolve())
    if not Path(ssd_path).exists():
        error(f"Path not found: {ssd_path}")
        info("Make sure your SSD is connected and mounted.")
        return

    success(f"Using: {ssd_path}")
    print()

    # ── Setup steps ──

    # 1. Folder structure
    if confirm("Create recommended folder structure?"):
        create_folder_structure(ssd_path)
        print()

    # 2. Time Machine + iPhone
    if confirm("Set up Time Machine + iPhone backup?"):
        setup_time_machine_guide(ssd_path)

    # 3. Backup script
    if confirm("Generate rsync backup script (additional safety net)?"):
        script = generate_backup_script(ssd_path)
        success(f"Created: {script}")
        info(f"Run with: bash {script}")
        print()

    # 4. Configure file agent
    profile_path = Path.home() / ".file-agent" / "profile.json"
    if profile_path.exists():
        if confirm("Update Smart File Agent to use this SSD?"):
            with open(profile_path) as f:
                profile = json.load(f)
            profile["output_path"] = str(Path(ssd_path) / "Organized")
            with open(profile_path, "w") as f:
                json.dump(profile, f, indent=2)
            success(f"Agent output → {ssd_path}/Organized")

    # 5. Configure Jellyfin
    jellyfin_config = CONFIG_DIR / "jellyfin_config.json"
    jf_library = str(Path(ssd_path) / "Media" / "Jellyfin")
    if confirm(f"Set Jellyfin library path to {jf_library}?"):
        jf_cfg = {}
        if jellyfin_config.exists():
            with open(jellyfin_config) as f:
                jf_cfg = json.load(f)
        jf_cfg["library_path"] = jf_library
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(jellyfin_config, "w") as f:
            json.dump(jf_cfg, f, indent=2)
        success(f"Jellyfin library → {jf_library}")

    # ── Summary ──
    print()
    header("✅ SSD Ready!")
    info(f"SSD: {ssd_path}")
    info("")
    info("Recommended partition layout for 4TB:")
    info("  /Volumes/TimeMachine (1.5 TB) — Time Machine + iPhone backups")
    info("  /Volumes/Storage     (2.5 TB) — Everything else:")
    info("")
    info("Saturday workflow:")
    info("  1. Partition SSD in Disk Utility (instructions above)")
    info("  2. Enable Time Machine on the TimeMachine partition")
    info("  3. Connect iPhone → Finder → Back Up Now (encrypted)")
    info(f"  4. python3 agent.py --output {ssd_path}/Organized")
    info(f"  5. python3 phone_backup.py phone --output {ssd_path}/Photos")
    info(f"  6. python3 jellyfin_organizer.py ~/Downloads --library {ssd_path}/Media/Jellyfin")
    print()
    info("Jellyfin library paths to add in Jellyfin Dashboard:")
    info(f"  Anime:  {ssd_path}/Media/Jellyfin/Anime")
    info(f"  Shows:  {ssd_path}/Media/Jellyfin/Shows")
    info(f"  Movies: {ssd_path}/Media/Jellyfin/Movies")
    print()


if __name__ == "__main__":
    main()
