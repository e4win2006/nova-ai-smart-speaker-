# Nova AI Smart Speaker & Smart Display (`Nova Smart Cube 01`)

An Echo Show / Alexa+ inspired **AI Smart Speaker & Smart Display** built with Python, Web Audio VAD, OpenAI-compatible tool calling, intelligent multi-source media routing, live synced lyrics, and real smart-home IoT integration.

---

## UI Screenshots

### 1. Conversational Home (`1280×800`)
Asymmetric 3-column smart display layout featuring the **Alexa+/Nova Assistant Orb & Waveform**, **Smart Home Camera + 2×2 Device Cluster**, and **Daily Moments / Now Playing** glanceable card.

![Nova Smart Cube Home](docs/screenshots/home.png)

### 2. Smart Home Control Grid
Category-filtered device control (`Favorites`, `Groups`, `Lights`, `Plugs`, `Climate`) with real-time `PENDING` → `CONFIRMED` / `ERROR (Reverted)` hardware state reporting and a **`+ Add Device`** onboarding modal for Home Assistant and local HTTP/Tasmota/Shelly endpoints.

![Smart Home Controls](docs/screenshots/smart_home.png)

### 3. Full-Screen Music Now-Playing & Recommendations
Blurred artwork backdrop, synchronized custom scrubber, `Like` persistence, live similar-track recommendations (`recommender.py`), source routing badge (`Spotify` / `YouTube`), and expandable `Watch Video` & `LRCLIB Live Lyrics`.

![Media Now Playing](docs/screenshots/media.png)

### 4. Video Home Launcher
Featured YouTube video hero banner, app launcher tiles (`YouTube`, `Prime Video`, `Netflix`, `Apple TV 4K`), and genre quick-filters.

![Video Home](docs/screenshots/video.png)

### 5. Node Telemetry, Routines & Settings
Hands-Free Wake, Auto-Send on Silence (`1.2s` VAD), Live System Diagnostics, Routines, and App Sync sources.

![Node Settings](docs/screenshots/settings.png)

---

## Key Features

- **Voice & VAD Pipeline:** Browser `SpeechRecognition` + Web Audio API Voice Activity Detection (`1.2s` silence auto-send), acoustic echo guard, and wake-word detection (`"Hey Nova"`). Hardware Raspberry Pi pipeline is in `main.py`.
- **Multi-Provider AI & Auto-Fallback:** Supports **Groq**, **Google Gemini**, **OpenAI**, and **Local AI** (LM Studio / Ollama via `/v1/chat/completions`), with automatic fallback and live diagnostics reporting.
- **OpenAI-Compatible Assistant Tools (`assistant_tools.py`):**
  - `web_search(query, max_results)` — Live weather (Open-Meteo) & web search (SearXNG / DuckDuckGo).
  - `play_media(query, intent_type, preferred_source)` — Intelligent router scoring **Spotify** vs **YouTube** by modality, catalog match, and night/DND state.
  - `control_iot_device(entity_id, action, value)` — Confirmed state machine (`PENDING` → `CONFIRMED` or `ERROR` + revert).
  - `manage_timer(action, label, duration_seconds)` — Live countdown timers (`create`, `pause`, `resume`, `cancel`, `list`).
  - `shopping_action(action, item_query, quantity)` — Product search, shopping list, and safe order staging (`AWAITING_CONFIRMATION`, never auto-checkout).
- **Dynamic Similar-Track Recommender (`recommender.py`):** Last.fm `track.getSimilar` + live `yt-dlp` related-track discovery with persistent likes and interaction weights.
- **Real IoT Device Manager (`iot_manager.py`):** Home Assistant REST discovery & control + local HTTP / Tasmota / Shelly / Webhook device onboarding with live connection testing.
- **Public Synced Lyrics:** Queries [LRCLIB](https://lrclib.net/) (`syncedLyrics` + `plainLyrics`) with live timestamp highlighting.

---

## Quick Start

### 1. Configure Environment
Copy `.env.example` to `.env` and add your API keys / local AI URL:
```bash
cp .env.example .env
```

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Run the Web Smart Display (`test_server.py`)
- **Windows:** Double-click `start.bat` (starts the web console and opens `http://127.0.0.1:8000`)
- **CLI:**
  ```bash
  python test_server.py
  ```
  Then open **http://127.0.0.1:8000** in Chrome.

### 4. Run on Raspberry Pi Hardware (`main.py`)
```bash
chmod +x setup.sh && ./setup.sh
python main.py
```

---

## Project Structure

```text
├── main.py                  # Hardware Raspberry Pi voice & LED pipeline
├── test_server.py           # Echo Show web display & HTTP API server
├── assistant_tools.py       # OpenAI-compatible 5-tool registry & loop
├── recommender.py           # Affinity & live similar-track recommender
├── iot_manager.py           # Home Assistant & local HTTP IoT manager
├── start.bat                # Windows launcher (web console + browser)
├── ai/                      # Groq, Gemini, OpenAI, and LocalAI providers
├── config/                  # config.yaml & typed settings.py
├── media/                   # MPD, YouTube Music, Internet Radio & TV
├── smart_home/              # Smart home tool registry (lights, fan, tv, etc.)
├── stt/ & tts/              # Whisper/Groq STT & Edge/gTTS/ElevenLabs TTS
├── voice/ & wakeword/       # Recorder, player, intent parser & wake detector
└── docs/                    # Architecture docs, wiring & UI screenshots
```
