#!/usr/bin/env bash
# ============================================================
# Nova AI Smart Speaker — Raspberry Pi 5 Setup Script
# Run this once after cloning the project:
#   chmod +x setup.sh && ./setup.sh
# ============================================================

set -e  # Exit on any error

NOVA_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON=python3

echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║   Nova AI Smart Speaker — Setup Script       ║"
echo "╚══════════════════════════════════════════════╝"
echo ""
echo "Project directory: $NOVA_DIR"
echo ""

# ── 1. System packages ─────────────────────────────────────────────────────
echo "▶ Installing system dependencies..."
sudo apt-get update -q
sudo apt-get install -y \
    python3 python3-pip python3-venv \
    portaudio19-dev \
    espeak-ng \
    ffmpeg \
    mpg123 \
    alsa-utils \
    git \
    mpd mpc \
    libatlas-base-dev \
    libblas-dev \
    liblapack-dev

echo "  ✓ System packages installed (including MPD audio engine)"

# ── 2. Python virtual environment ─────────────────────────────────────────
echo ""
echo "▶ Creating Python virtual environment..."
cd "$NOVA_DIR"

if [ ! -d "venv" ]; then
    $PYTHON -m venv venv
    echo "  ✓ Virtual environment created"
else
    echo "  ℹ  Virtual environment already exists"
fi

source venv/bin/activate

# ── 3. Upgrade pip ─────────────────────────────────────────────────────────
echo ""
echo "▶ Upgrading pip..."
pip install --upgrade pip --quiet
echo "  ✓ pip upgraded"

# ── 4. Install Python packages ─────────────────────────────────────────────
echo ""
echo "▶ Installing Python packages (this may take a few minutes)..."
pip install -r requirements.txt
echo "  ✓ Python packages installed"

# ── 5. Install Pi-specific hardware packages ──────────────────────────────
echo ""
echo "▶ Installing Raspberry Pi hardware packages..."
pip install gpiozero RPi.GPIO 2>/dev/null || echo "  ℹ  GPIO packages skipped (not on Pi or no root)"
# NeoPixel requires root install
sudo pip install rpi_ws281x adafruit-circuitpython-neopixel 2>/dev/null || \
    echo "  ℹ  NeoPixel packages skipped"
echo "  ✓ Hardware packages done"

# ── 6. Download Whisper model ──────────────────────────────────────────────
echo ""
echo "▶ Pre-downloading Whisper 'base' model (~140 MB)..."
python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')" 2>&1 | tail -3
echo "  ✓ Whisper model cached"

# ── 7. Download openWakeWord models ───────────────────────────────────────
echo ""
echo "▶ Downloading openWakeWord models..."
python -c "from openwakeword.model import Model; Model(wakeword_models=['hey_jarvis'])" 2>&1 | tail -3
echo "  ✓ openWakeWord models downloaded"

# ── 8. Configure .env ──────────────────────────────────────────────────────
echo ""
if [ ! -f "$NOVA_DIR/.env" ]; then
    cp "$NOVA_DIR/.env.example" "$NOVA_DIR/.env"
    echo "▶ Created .env from .env.example"
    echo "  ⚠  Edit .env and add your API keys before starting Nova!"
else
    echo "▶ .env already exists — skipping"
fi

# ── 9. Configure audio ─────────────────────────────────────────────────────
echo ""
echo "▶ Checking audio devices..."
aplay -l 2>/dev/null || echo "  ℹ  No playback devices found (check speaker)"
arecord -l 2>/dev/null || echo "  ℹ  No recording devices found (check microphone)"

# ── 10. Configure MPD (Music Player Daemon) ───────────────────────────────
echo ""
echo "▶ Setting up MPD music directory..."
mkdir -p ~/music
sudo systemctl enable mpd 2>/dev/null || true
sudo systemctl start mpd 2>/dev/null || true
echo "  ✓ MPD enabled and ~/music ready for your MP3/FLAC collection"

# ── 11. Install systemd service (optional) ────────────────────────────────
echo ""
read -p "▶ Install Nova as a systemd service (auto-start on boot)? [y/N] " install_service
if [[ "$install_service" =~ ^[Yy]$ ]]; then
    # Update paths in the service file
    NOVA_SERVICE="$NOVA_DIR/nova.service"
    ACTUAL_USER=$(whoami)
    sed -i "s|/home/nova/nova-speaker|$NOVA_DIR|g" "$NOVA_SERVICE"
    sed -i "s|User=nova|User=$ACTUAL_USER|g" "$NOVA_SERVICE"

    sudo cp "$NOVA_SERVICE" /etc/systemd/system/nova.service
    sudo systemctl daemon-reload
    sudo systemctl enable nova.service
    echo "  ✓ Nova service installed and enabled"
    echo "  To start now: sudo systemctl start nova"
    echo "  To view logs: journalctl -u nova -f"
fi

# ── Done ───────────────────────────────────────────────────────────────────
echo ""
echo "╔══════════════════════════════════════════════╗"
echo "║   Nova setup complete!                       ║"
echo "╚══════════════════════════════════════════════╝"
echo ""
echo "Next steps:"
echo "  1. Edit .env and add your API keys"
echo "  2. Activate the virtual environment:"
echo "       source venv/bin/activate"
echo "  3. Start Nova:"
echo "       python main.py"
echo ""
echo "See docs/testing_guide.md to test each component individually."
echo ""
