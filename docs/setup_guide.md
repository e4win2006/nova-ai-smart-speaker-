# Nova AI Smart Speaker — Complete Setup Guide

## Prerequisites

- Raspberry Pi 5 (4 GB recommended)
- 32 GB+ microSD card (Class 10, A2)
- Laptop/PC with internet access to flash the SD card

---

## Step 1 — Flash Raspberry Pi OS

1. Download **Raspberry Pi Imager** from [raspberrypi.com/software](https://www.raspberrypi.com/software/)
2. Choose:
   - **OS**: Raspberry Pi OS (64-bit, Bookworm)
   - **Storage**: Your microSD card
3. Click the **gear icon ⚙️** (advanced settings):
   - Enable SSH
   - Set hostname: `nova.local`
   - Set username: `nova` and a password
   - Configure your Wi-Fi SSID and password
4. Flash and boot the Pi.
5. Find the Pi on your network: `ssh nova@nova.local`

---

## Step 2 — Connect Hardware

Follow `docs/wiring_diagram.md` to connect:
- USB microphone → any USB port
- PAM8403 amp + speaker → USB DAC → USB port
- WS2812B LED ring → GPIO 18, 5V, GND
- Mute button → GPIO 17 + GND
- PTT button → GPIO 27 + GND (optional)

---

## Step 3 — Install Nova

```bash
# SSH into the Pi
ssh nova@nova.local

# Clone or copy the project
git clone https://github.com/YOUR_USERNAME/nova-speaker.git
# OR use scp/rsync to copy from your PC:
# scp -r "nova-speaker/" nova@nova.local:~/

cd nova-speaker

# Run the setup script
chmod +x setup.sh
./setup.sh
```

The setup script will:
- Install system packages (portaudio, ffmpeg, espeak-ng, etc.)
- Create a Python virtual environment
- Install all Python dependencies
- Download the Whisper STT model (~140 MB)
- Download the openWakeWord model
- Copy `.env.example` to `.env`

---

## Step 4 — Configure API Keys

```bash
nano .env
```

Fill in your keys:

```env
# Default setup (Groq AI + local Whisper + Google TTS)
AI_PROVIDER=groq
GROQ_API_KEY=gsk_your_groq_key_here

STT_PROVIDER=whisper       # No key needed

TTS_PROVIDER=gtts          # No key needed

# Optional: Local AI (LM Studio on your PC)
# AI_PROVIDER=local
# LOCAL_AI_BASE_URL=http://192.168.1.x:1234
```

Get a **free Groq API key** at [console.groq.com](https://console.groq.com)

---

## Step 5 — Configure Audio

### Find your microphone device:
```bash
arecord -l
```
Look for your USB mic in the output, e.g.:
```
card 1: Device [USB Audio Device], device 0
```

### Find your speaker device:
```bash
aplay -l
```

### Test recording:
```bash
arecord -D hw:1,0 -f S16_LE -r 16000 -d 3 test.wav && aplay test.wav
```

### Set default audio device (if not auto-detected):
Edit `/etc/asound.conf`:
```
defaults.pcm.card 1    # Your mic card number
defaults.ctl.card 1
```

Or update `config/config.yaml`:
```yaml
audio:
  input_device_index: 1   # -1 = auto-detect
  output_device_index: 1
```

---

## Step 6 — Configure the Wake Word

Nova ships with the **"hey_jarvis"** model as a placeholder.
To train a custom **"Hey Nova"** wake word:

### Option A — Use hey_jarvis temporarily
Works out of the box. Say **"Hey Jarvis"** to trigger Nova.

### Option B — Train a custom "Hey Nova" model

1. **Record training data** (takes ~30 minutes):
   ```bash
   # Record 100 positive samples — say "Hey Nova" each time
   for i in $(seq 1 100); do
       arecord -f S16_LE -r 16000 -d 1 data/positive/hey_nova_$i.wav
       echo "Recorded $i/100"
   done
   ```

2. **Generate negative samples**:
   ```bash
   # Download pre-made negative samples from openWakeWord repo
   python -c "import openwakeword; openwakeword.utils.download_models()"
   ```

3. **Train with openWakeWord training script**:
   ```bash
   pip install openwakeword[train]
   python -m openwakeword.train \
       --positive_reference_clips data/positive/ \
       --model_name hey_nova \
       --output_dir models/
   ```

4. **Update config.yaml**:
   ```yaml
   wakeword:
     model_path: "models/hey_nova.tflite"
   ```

> 💡 **Tip**: openWakeWord's training requires only ~100 positive clips and
> runs in ~15 minutes on the Pi itself or any PC.

---

## Step 7 — Test Nova

```bash
source venv/bin/activate
python main.py
```

Say **"Hey Jarvis"** (or your configured wake word), then speak.
Nova should respond with synthesized speech.

See `docs/testing_guide.md` to test each component individually.

---

## Step 8 — Run Nova on Boot (systemd)

The setup script offers to install this automatically. To do it manually:

```bash
# Copy service file
sudo cp nova.service /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload

# Enable auto-start
sudo systemctl enable nova

# Start now
sudo systemctl start nova

# Check status
sudo systemctl status nova

# View live logs
journalctl -u nova -f
```

---

## Step 9 — NeoPixel LED Setup (if using LED ring)

NeoPixel requires running with elevated privileges for PWM:

```bash
# Option A: Run Nova as root (easiest but less secure)
sudo python main.py

# Option B: Allow user access to /dev/mem
sudo usermod -a -G gpio nova
# Then add udev rule:
echo 'SUBSYSTEM=="bcm2835-gpiomem", GROUP="gpio", MODE="0660"' | \
    sudo tee /etc/udev/rules.d/99-gpio.rules
sudo udevadm control --reload-rules

# Option C: Disable LED in config (for testing without hardware)
# Edit config/config.yaml:
# hardware:
#   gpio_enabled: false
```

---

## Step 10 — Configure Local AI (LM Studio)

If you want Nova to use your local AI server at `http://169.254.7.226:1234`:

1. **On your PC**: Install [LM Studio](https://lmstudio.ai)
2. Load a model (e.g. Llama 3.1 8B Instruct)
3. Start the Local Server in LM Studio (set to `0.0.0.0` to allow network access)
4. **On Nova's `.env`**:
   ```env
   AI_PROVIDER=local
   LOCAL_AI_BASE_URL=http://169.254.7.226:1234
   LOCAL_AI_MODEL=lmstudio-community/Meta-Llama-3-8B-Instruct
   ```
5. Get the exact model name from LM Studio's server logs.

---

## Troubleshooting

| Problem | Solution |
|---|---|
| "No module named 'pyaudio'" | `sudo apt install portaudio19-dev && pip install pyaudio` |
| "No recording devices found" | Check USB mic is plugged in: `lsusb`, then `arecord -l` |
| Wake word never triggers | Lower threshold in config.yaml: `threshold: 0.3` |
| Groq API error | Check `GROQ_API_KEY` in `.env`; verify at console.groq.com |
| LED not working | Check GPIO 18 wiring + run as root for PWM access |
| Audio plays but garbled | Check sample rate matches: `aplay -D hw:x,x -f S16_LE -r 22050` |
| "Local AI connection refused" | Check LM Studio server is running and accessible on the network |
