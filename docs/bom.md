# Nova AI Smart Speaker — Bill of Materials

## Required Components

| # | Component | Description | Est. Price |
|---|---|---|---|
| 1 | Raspberry Pi 5 (4 GB) | Main compute board | ~$60 |
| 2 | microSD Card (32 GB+, A2) | OS storage | ~$10 |
| 3 | USB-C Power Supply (5V/5A) | Pi 5 official PSU recommended | ~$12 |
| 4 | USB Microphone | Any USB omnidirectional mic | ~$15–$30 |
| 5 | Speaker (4Ω or 8Ω, 3W) | Small full-range driver | ~$5 |
| 6 | PAM8403 Amplifier Module | 3W class D stereo amp | ~$2 |
| 7 | USB DAC / Sound Card | Audio output (Pi 5 has no 3.5mm jack) | ~$8 |
| 8 | Tactile Push Button (2×) | Mute + PTT buttons | ~$1 |
| 9 | Jumper Wires (Female-Female) | GPIO connections | ~$3 |
| 10 | Breadboard or PCB | Prototyping | ~$3 |
| **Total (basic)** | | | **~$120** |

---

## Optional / Recommended Upgrades

| # | Component | Why | Est. Price |
|---|---|---|---|
| 11 | WS2812B LED Ring (12 LED) | Visual status feedback | ~$8 |
| 12 | 330Ω resistor | LED data line protection | <$1 |
| 13 | 1000µF 6.3V capacitor | LED power stability | <$1 |
| 14 | ReSpeaker 2-Mic Pi HAT | Far-field microphone array — much better | ~$15 |
| 15 | Case / 3D printed enclosure | Protects the build | ~$15 |
| 16 | Raspberry Pi Fan / heatsink | Prevents thermal throttling | ~$5 |
| 17 | USB extension cable | Flexible mic positioning | ~$5 |
| **Total (upgraded)** | | | **~$170** |

---

## Recommended Microphones (Ranked)

1. **ReSpeaker 2-Mic HAT** — far-field, hardware noise cancellation, Pi HAT form factor
2. **Blue Snowball iCE** — excellent USB desk mic, great pickup range
3. **FIFINE USB Microphone** — budget option, surprisingly good
4. **PlayStation Eye** — cheap USB webcam with 4-mic array, great for hacking

---

## Where to Buy

- **Raspberry Pi**: [raspberrypi.com](https://raspberrypi.com), Adafruit, Pimoroni
- **Components**: AliExpress, Amazon, Adafruit, LCSC
- **LED Ring**: Search "WS2812B 12 LED ring" on Amazon/AliExpress
- **PAM8403**: Search "PAM8403 amplifier module" (~$1–2 each)
- **ReSpeaker**: Seeed Studio (seeedstudio.com)

---

## Tools Needed

- Soldering iron + solder (for amp connections)
- Multimeter (for debugging)
- USB keyboard + HDMI monitor (for initial Pi setup only)
- Laptop/PC with SD card reader (to flash Pi OS)

---

## Software (All Free)

| Software | Purpose | Cost |
|---|---|---|
| Raspberry Pi OS (64-bit) | Operating system | Free |
| openWakeWord | Wake word detection | Free, open source |
| faster-whisper | Local speech-to-text | Free, open source |
| Groq API | AI inference (14,400 req/day free) | Free tier |
| gTTS | Text-to-speech | Free |
| LM Studio | Local AI server (optional) | Free |
