# Nova AI Smart Speaker — Component Testing Guide

Test each component individually before running the full pipeline.
Activate the virtual environment first:
```bash
cd ~/nova-speaker
source venv/bin/activate
```

---

## Test 1 — Microphone Recording

```bash
python -m voice.recorder
```

**What it does:** Records for up to 30 seconds (stops on silence), saves `test_recording.wav`.

**Expected output:**
```
Testing recorder. Speak after this message...
Recording started — speak now
Recording complete — captured N frames
Saved recording to test_recording.wav (XXXXX bytes)
```

**Troubleshoot:**
- "No speech detected" → lower the energy threshold in `voice/recorder.py`, line ~110
- "Mic read error" → check device index in `config/config.yaml`

---

## Test 2 — Audio Playback

```bash
python -m voice.player test_recording.wav
```

**What it does:** Plays back the WAV file recorded in Test 1.

**Expected output:** You hear your own voice through the speaker.

**Troubleshoot:**
- Silence → check speaker wiring and volume: `amixer sget Master`
- "mpg123 not found" → `sudo apt install mpg123`

---

## Test 3 — Wake Word Detection

```bash
python -m wakeword.detector
```

**What it does:** Listens for the wake word and prints a message when detected.

**Expected output:**
```
Testing wake word detector. Say 'Hey Jarvis'...
>>> WAKE WORD DETECTED! <<<
```

**Troubleshoot:**
- Never triggers → speak louder / closer to mic; lower threshold in `config/config.yaml`
- Too many false positives → raise threshold (e.g. `0.7`)

---

## Test 4 — Speech-to-Text (Whisper)

```bash
python -m stt.whisper_stt test_recording.wav
```

**What it does:** Transcribes the recorded WAV file.

**Expected output:**
```
Transcription: 'what is the weather like today'
```

**Troubleshoot:**
- Empty transcription → recording was too quiet; check mic gain: `alsamixer`
- Very slow → use `model_size: tiny` in config for faster (but lower accuracy) results

---

## Test 5 — AI (Groq)

```bash
python - <<'EOF'
from config.settings import settings
from ai import get_ai
from ai.context import ConversationContext

ai = get_ai()
ctx = ConversationContext()
response = ai.chat("Hello! What's your name and what can you do?", ctx)
print(f"Response: {response}")
EOF
```

**Expected output:**
```
Response: Hi! I'm Nova, your AI voice assistant...
```

**Troubleshoot:**
- "GROQ_API_KEY not set" → add key to `.env`
- "Connection refused" → check internet; verify key at console.groq.com

---

## Test 6 — Local AI (LM Studio)

```bash
python - <<'EOF'
import os
os.environ["AI_PROVIDER"] = "local"
from config.settings import get_settings
# Note: clear cached settings first
import config.settings as s
s.get_settings.cache_clear()

from ai import get_ai
from ai.context import ConversationContext

ai = get_ai()
ctx = ConversationContext()
response = ai.chat("Say hello in one sentence.", ctx)
print(f"Response: {response}")
EOF
```

**Expected:** AI response from your local LM Studio server.

**Troubleshoot:**
- "Connection refused" → make sure LM Studio server is running and accessible
- Wrong model name → check LM Studio logs for the exact model identifier

---

## Test 7 — Text-to-Speech

```bash
python - <<'EOF'
from tts import get_tts
from voice.player import Player

tts = get_tts()
player = Player()

text = "Hello! I am Nova, your AI smart speaker. Nice to meet you!"
print(f"Synthesizing: {text!r}")
audio = tts.synthesize(text)
print(f"Got {len(audio)} bytes of audio ({tts.audio_format})")
player.play_bytes(audio, fmt=tts.audio_format)
print("Done.")
EOF
```

**Expected:** You hear Nova speak the test sentence.

---

## Test 8 — LED Ring

```bash
python - <<'EOF'
import time
from hardware.led import LEDController

led = LEDController()
print("Testing LED states. Watch the ring...")

print("Standby (blue breathe)"); led.standby(); time.sleep(3)
print("Listening (cyan)");       led.listening(); time.sleep(2)
print("Processing (amber spin)"); led.processing(); time.sleep(3)
print("Speaking (blue)");         led.speaking(); time.sleep(2)
print("Error (red flash)");       led.error(); time.sleep(2)
print("Muted (purple)");          led.muted(); time.sleep(2)
print("Off");                     led.off()

led.cleanup()
print("LED test complete.")
EOF
```

**Expected:** LED ring cycles through all colors/patterns.

**Troubleshoot:**
- "NeoPixel library not available" → run as root: `sudo python main.py`
- Wrong colors → change `pixel_order` in `hardware/led.py` from `GRB` to `RGB`

---

## Test 9 — Mute Button

```bash
python - <<'EOF'
import time
from hardware.buttons import ButtonController

def on_mute():
    print(">>> MUTE BUTTON PRESSED!")

btn = ButtonController(on_mute_toggle=on_mute)
print("Press the mute button (GPIO 17). Ctrl+C to stop.")
try:
    while True:
        time.sleep(0.1)
except KeyboardInterrupt:
    btn.cleanup()
    print("Done.")
EOF
```

**Expected:** "MUTE BUTTON PRESSED!" appears when you press the button.

---

## Test 10 — Full Pipeline (Dry Run)

```bash
python main.py
```

1. Watch the LED go blue (standby)
2. Say your wake word
3. LED turns cyan (listening)
4. Ask a question
5. LED turns amber (processing)
6. Nova responds through speaker
7. LED returns to blue standby

---

## Test 11 — Smart Home Tools

```bash
python - <<'EOF'
from smart_home.registry import ToolRegistry

registry = ToolRegistry()
print("Loaded tools:", list(registry.list_tools().keys()))

# Test custom commands (always available without HA)
result = registry.execute("custom", "what_time")
print(f"Time: {result}")

result = registry.execute("custom", "tell_joke")
print(f"Joke: {result}")

result = registry.execute("custom", "what_date")
print(f"Date: {result}")
EOF
```

---

## Log Files

View logs while Nova is running:

```bash
# Real-time logs (when run as systemd service)
journalctl -u nova -f

# Log files (always)
tail -f logs/nova.log
```

Nova logs are stored in `logs/nova.log` with rotation at 5 MB × 3 files.
API keys are automatically scrubbed from all log output.
