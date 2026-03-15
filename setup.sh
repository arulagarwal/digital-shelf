#!/bin/bash
# setup.sh — One-command setup for Smart File Agent on Mac

set -e
echo ""
echo "🧠 Smart File Agent — Mac Setup"
echo "================================"
echo ""

# Check for Homebrew
if ! command -v brew &>/dev/null; then
    echo "⚠️  Homebrew not found. Installing..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
else
    echo "✓ Homebrew found"
fi

# Check for Python 3
if ! command -v python3 &>/dev/null; then
    echo "⚠️  Python 3 not found. Installing..."
    brew install python
else
    echo "✓ Python 3 found ($(python3 --version))"
fi

# Install Ollama
if ! command -v ollama &>/dev/null; then
    echo ""
    echo "📦 Installing Ollama..."
    brew install ollama
else
    echo "✓ Ollama found"
fi

# Install ffprobe (for video metadata)
if ! command -v ffprobe &>/dev/null; then
    echo ""
    echo "📦 Installing ffmpeg (for video metadata)..."
    brew install ffmpeg
else
    echo "✓ ffmpeg/ffprobe found"
fi

# Optional: install ADB for Android phone backup
echo ""
read -p "Install Android tools (ADB) for Android phone backup? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    brew install android-platform-tools
    echo "✓ ADB installed"
fi

# Optional: install ifuse for direct iPhone access
echo ""
read -p "Install ifuse for direct iPhone USB access? [y/N] " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    brew install ifuse libimobiledevice
    echo "✓ ifuse installed"
fi

# Install Python dependencies
echo ""
echo "📦 Installing Python packages..."
pip3 install requests rich Pillow --quiet --break-system-packages 2>/dev/null || \
pip3 install requests rich Pillow --quiet

# Start Ollama if not running
if ! curl -s http://localhost:11434/api/tags &>/dev/null; then
    echo ""
    echo "🚀 Starting Ollama..."
    ollama serve &>/dev/null &
    sleep 3
fi

# Pull default model
echo ""
echo "🧠 Pulling llama3 model (this may take a few minutes on first run)..."
ollama pull llama3

echo ""
echo "✅ Setup complete!"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "  Getting started:"
echo ""
echo "  1. Organize your files:"
echo "     python3 agent.py"
echo ""
echo "  2. Import phone photos:"
echo "     python3 phone_backup.py --output ~/Pictures/Organized"
echo ""
echo "  3. When your SSD arrives:"
echo "     python3 ssd_setup.py /Volumes/YOUR_SSD_NAME"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
