"""
config/settings.py
==================
Loads config.yaml and .env, exposes a single typed `Settings` object
that every module imports. Environment variables override config.yaml values.
"""

import os
import pathlib
from functools import lru_cache
from dataclasses import dataclass, field
from typing import Optional

import yaml
# pyrefly: ignore [missing-import]
from dotenv import load_dotenv

# ── Locate project root & load .env ────────────────────────────────────────
PROJECT_ROOT = pathlib.Path(__file__).parent.parent
load_dotenv(PROJECT_ROOT / ".env")


# ══════════════════════════════════════════════════════════════════════════════
# Dataclasses — typed view of every config section
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class AudioConfig:
    input_device_index: int = -1
    output_device_index: int = -1
    sample_rate: int = 16000
    channels: int = 1
    chunk_size: int = 1024
    silence_timeout_sec: float = 2.0
    max_record_sec: float = 30.0
    playback_volume: float = 0.9
    duck_during_playback: bool = True


@dataclass
class WakeWordConfig:
    engine: str = "openwakeword"
    threshold: float = 0.5
    model_path: str = ""
    inference_frames: int = 1280


@dataclass
class WhisperSTTConfig:
    model_size: str = "base"
    compute_type: str = "int8"
    language: str = "en"
    device: str = "cpu"


@dataclass
class STTConfig:
    provider: str = "whisper"
    whisper: WhisperSTTConfig = field(default_factory=WhisperSTTConfig)
    google_language_code: str = "en-US"
    deepgram_language: str = "en-US"
    deepgram_model: str = "nova-2"
    # API keys (from env)
    google_credentials_path: str = ""
    deepgram_api_key: str = ""


@dataclass
class GeminiAIConfig:
    model: str = "gemini-3.6-flash"
    max_tokens: int = 300
    temperature: float = 0.7


@dataclass
class OpenAIAIConfig:
    model: str = "gpt-4o-mini"
    max_tokens: int = 300
    temperature: float = 0.7


@dataclass
class GroqAIConfig:
    # Use 'groq/compound' for best quality or 'groq/compound-mini' for speed
    model: str = "groq/compound-mini"
    max_tokens: int = 300
    temperature: float = 0.7
    # Groq also offers ultra-fast Whisper for STT
    whisper_model: str = "whisper-large-v3-turbo"


@dataclass
class LocalAIConfig:
    """OpenAI-compatible local server (LM Studio, Ollama, etc.)."""
    base_url: str = "http://169.254.51.125:1234"
    model: str = "qwen/qwen3-8b"
    max_tokens: int = 300
    temperature: float = 0.7


@dataclass
class AIConfig:
    provider: str = "gemini"
    gemini: GeminiAIConfig = field(default_factory=GeminiAIConfig)
    openai: OpenAIAIConfig = field(default_factory=OpenAIAIConfig)
    groq: GroqAIConfig = field(default_factory=GroqAIConfig)
    local: LocalAIConfig = field(default_factory=LocalAIConfig)
    system_prompt: str = ""
    context_max_turns: int = 10
    # API keys (from env)
    gemini_api_key: str = ""
    openai_api_key: str = ""
    groq_api_key: str = ""
    local_ai_base_url: str = ""  # env override for base_url


@dataclass
class GTTSConfig:
    language: str = "en"
    slow: bool = False
    tld: str = "com"


@dataclass
class Pyttsx3Config:
    rate: int = 175
    volume: float = 0.9
    voice_id: str = ""


@dataclass
class ElevenLabsConfig:
    model_id: str = "eleven_monolingual_v1"
    stability: float = 0.5
    similarity_boost: float = 0.75
    api_key: str = ""
    voice_id: str = ""


@dataclass
class TTSConfig:
    provider: str = "gtts"
    gtts: GTTSConfig = field(default_factory=GTTSConfig)
    pyttsx3: Pyttsx3Config = field(default_factory=Pyttsx3Config)
    elevenlabs: ElevenLabsConfig = field(default_factory=ElevenLabsConfig)


@dataclass
class LEDConfig:
    enabled: bool = True
    type: str = "neopixel"
    pin: int = 18
    count: int = 12
    brightness: int = 128


@dataclass
class ButtonConfig:
    enabled: bool = True
    pin: int = 17
    pull: str = "pull_up"


@dataclass
class ButtonsConfig:
    mute: ButtonConfig = field(default_factory=lambda: ButtonConfig(pin=17))
    push_to_talk: ButtonConfig = field(default_factory=lambda: ButtonConfig(enabled=False, pin=27))
    volume_up: ButtonConfig = field(default_factory=lambda: ButtonConfig(enabled=False, pin=22))
    volume_down: ButtonConfig = field(default_factory=lambda: ButtonConfig(enabled=False, pin=23))


@dataclass
class HardwareConfig:
    gpio_enabled: bool = True
    led: LEDConfig = field(default_factory=LEDConfig)
    buttons: ButtonsConfig = field(default_factory=ButtonsConfig)


@dataclass
class HomeAssistantConfig:
    enabled: bool = False
    url: str = ""
    token: str = ""
    timeout_sec: int = 5


@dataclass
class SmartHomeConfig:
    enabled: bool = True
    enabled_tools: list = field(default_factory=lambda: ["lights", "fan", "plugs", "tv", "sensors", "custom", "music", "news"])
    home_assistant: HomeAssistantConfig = field(default_factory=HomeAssistantConfig)


@dataclass
class MediaConfig:
    enabled: bool = True
    engine: str = "mpd"
    mpd_host: str = "localhost"
    mpd_port: int = 6600
    music_dir: str = "~/music"
    default_volume: int = 50
    duck_volume: int = 15
    duck_mode: str = "duck"
    autoplay: bool = True
    radio_stations: dict = field(default_factory=lambda: {
        "lofi": "https://stream.zeno.fm/f3wvbbqmdg8uv",
        "chill": "https://somafm.com/groovesalad256.pls",
        "jazz": "https://somafm.com/secretagent.pls",
        "classical": "https://icecast.wqxr.org/wqxr",
        "bbc": "http://stream.live.vc.bbcmedia.co.uk/bbc_world_service",
        "npr": "https://npr-ice.streamguys1.com/live.mp3",
        "pop": "http://stream.zeno.fm/0r0xa792kwzuv",
    })


@dataclass
class PrivacyConfig:
    store_audio: bool = False
    save_conversations: bool = False
    conversation_log_path: str = "~/nova_conversations"


@dataclass
class ReliabilityConfig:
    api_retry_delay_sec: float = 2.0
    api_max_retries: int = 3
    api_timeout_sec: float = 15.0
    watchdog_timeout_sec: float = 60.0


@dataclass
class Settings:
    """Top-level settings object — import this everywhere."""
    nova_name: str = "Nova"
    wake_phrase: str = "hey nova"
    version: str = "1.0.0"
    log_level: str = "INFO"

    audio: AudioConfig = field(default_factory=AudioConfig)
    wakeword: WakeWordConfig = field(default_factory=WakeWordConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    hardware: HardwareConfig = field(default_factory=HardwareConfig)
    smart_home: SmartHomeConfig = field(default_factory=SmartHomeConfig)
    media: MediaConfig = field(default_factory=MediaConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    reliability: ReliabilityConfig = field(default_factory=ReliabilityConfig)


# ══════════════════════════════════════════════════════════════════════════════
# Loader
# ══════════════════════════════════════════════════════════════════════════════

def _merge(dataclass_obj, yaml_dict: dict):
    """Recursively overwrite dataclass fields from a yaml dict."""
    for key, value in yaml_dict.items():
        attr_name = key  # yaml keys already use underscores
        if hasattr(dataclass_obj, attr_name):
            existing = getattr(dataclass_obj, attr_name)
            if hasattr(existing, "__dataclass_fields__") and isinstance(value, dict):
                _merge(existing, value)
            else:
                setattr(dataclass_obj, attr_name, value)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Load settings once. Reads config.yaml first, then overlays values
    from environment variables (.env). Cached after the first call.
    """
    config_path = PROJECT_ROOT / "config" / "config.yaml"
    cfg: dict = {}
    if config_path.exists():
        with open(config_path, "r") as f:
            cfg = yaml.safe_load(f) or {}

    settings = Settings()

    # ── Apply YAML sections ────────────────────────────────────────────────
    nova_cfg = cfg.get("nova", {})
    settings.nova_name = nova_cfg.get("name", settings.nova_name)
    settings.wake_phrase = nova_cfg.get("wake_phrase", settings.wake_phrase)
    settings.version = nova_cfg.get("version", settings.version)

    if "audio" in cfg:
        _merge(settings.audio, cfg["audio"])
    if "wakeword" in cfg:
        _merge(settings.wakeword, cfg["wakeword"])
    if "stt" in cfg:
        stt_cfg = cfg["stt"]
        settings.stt.provider = stt_cfg.get("provider", settings.stt.provider)
        if "whisper" in stt_cfg:
            _merge(settings.stt.whisper, stt_cfg["whisper"])
        if "google" in stt_cfg:
            settings.stt.google_language_code = stt_cfg["google"].get("language_code", settings.stt.google_language_code)
        if "deepgram" in stt_cfg:
            settings.stt.deepgram_language = stt_cfg["deepgram"].get("language", settings.stt.deepgram_language)
            settings.stt.deepgram_model = stt_cfg["deepgram"].get("model", settings.stt.deepgram_model)
    if "ai" in cfg:
        ai_cfg = cfg["ai"]
        settings.ai.provider = ai_cfg.get("provider", settings.ai.provider)
        settings.ai.system_prompt = ai_cfg.get("system_prompt", settings.ai.system_prompt)
        settings.ai.context_max_turns = ai_cfg.get("context_max_turns", settings.ai.context_max_turns)
        if "gemini" in ai_cfg:
            _merge(settings.ai.gemini, ai_cfg["gemini"])
        if "openai" in ai_cfg:
            _merge(settings.ai.openai, ai_cfg["openai"])
        if "groq" in ai_cfg:
            _merge(settings.ai.groq, ai_cfg["groq"])
        if "local" in ai_cfg:
            _merge(settings.ai.local, ai_cfg["local"])
    if "tts" in cfg:
        tts_cfg = cfg["tts"]
        settings.tts.provider = tts_cfg.get("provider", settings.tts.provider)
        if "gtts" in tts_cfg:
            _merge(settings.tts.gtts, tts_cfg["gtts"])
        if "pyttsx3" in tts_cfg:
            _merge(settings.tts.pyttsx3, tts_cfg["pyttsx3"])
        if "elevenlabs" in tts_cfg:
            _merge(settings.tts.elevenlabs, tts_cfg["elevenlabs"])
    if "hardware" in cfg:
        hw_cfg = cfg["hardware"]
        settings.hardware.gpio_enabled = hw_cfg.get("gpio_enabled", settings.hardware.gpio_enabled)
        if "led" in hw_cfg:
            _merge(settings.hardware.led, hw_cfg["led"])
        if "buttons" in hw_cfg:
            btn_cfg = hw_cfg["buttons"]
            if "mute" in btn_cfg:
                _merge(settings.hardware.buttons.mute, btn_cfg["mute"])
            if "push_to_talk" in btn_cfg:
                _merge(settings.hardware.buttons.push_to_talk, btn_cfg["push_to_talk"])
            if "volume_up" in btn_cfg:
                _merge(settings.hardware.buttons.volume_up, btn_cfg["volume_up"])
            if "volume_down" in btn_cfg:
                _merge(settings.hardware.buttons.volume_down, btn_cfg["volume_down"])
    if "smart_home" in cfg:
        sh_cfg = cfg["smart_home"]
        settings.smart_home.enabled = sh_cfg.get("enabled", settings.smart_home.enabled)
        settings.smart_home.enabled_tools = sh_cfg.get("enabled_tools", settings.smart_home.enabled_tools)
        if "home_assistant" in sh_cfg:
            _merge(settings.smart_home.home_assistant, sh_cfg["home_assistant"])
    if "privacy" in cfg:
        _merge(settings.privacy, cfg["privacy"])
    if "reliability" in cfg:
        _merge(settings.reliability, cfg["reliability"])

    # ── Overlay environment variables ──────────────────────────────────────
    settings.ai.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
    settings.ai.openai_api_key = os.getenv("OPENAI_API_KEY", "")
    settings.ai.groq_api_key = os.getenv("GROQ_API_KEY", "")
    # LOCAL_AI_BASE_URL env overrides the yaml value
    env_local_url = os.getenv("LOCAL_AI_BASE_URL", "")
    if env_local_url:
        settings.ai.local.base_url = env_local_url
    env_local_model = os.getenv("LOCAL_AI_MODEL", "")
    if env_local_model:
        settings.ai.local.model = env_local_model
    settings.stt.google_credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    settings.stt.deepgram_api_key = os.getenv("DEEPGRAM_API_KEY", "")
    settings.tts.elevenlabs.api_key = os.getenv("ELEVENLABS_API_KEY", "")
    settings.tts.elevenlabs.voice_id = os.getenv("ELEVENLABS_VOICE_ID", "")
    settings.smart_home.home_assistant.url = os.getenv("HOME_ASSISTANT_URL", settings.smart_home.home_assistant.url)
    settings.smart_home.home_assistant.token = os.getenv("HOME_ASSISTANT_TOKEN", "")

    # Env overrides for provider selection
    if val := os.getenv("AI_PROVIDER"):
        settings.ai.provider = val
    if val := os.getenv("STT_PROVIDER"):
        settings.stt.provider = val
    if val := os.getenv("TTS_PROVIDER"):
        settings.tts.provider = val
    if val := os.getenv("LOG_LEVEL"):
        settings.log_level = val
    if os.getenv("SAVE_CONVERSATIONS", "").lower() == "true":
        settings.privacy.save_conversations = True

    return settings


# ── Module-level convenience ───────────────────────────────────────────────
settings = get_settings()
