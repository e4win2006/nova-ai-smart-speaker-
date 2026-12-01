# Nova AI Smart Speaker — Hardware Wiring Guide

## Component Overview

| Component | Role |
|---|---|
| Raspberry Pi 5 | Brain — runs Nova software |
| USB Microphone | Captures voice input |
| Speaker + PAM8403 Amp | Audio output |
| WS2812B LED Ring (12 px) | Visual status indicator |
| Tactile Button (mute) | Hardware mic mute |
| Tactile Button (PTT) | Optional push-to-talk |
| 5V 5A USB-C PSU | Power supply |

---

## Wiring Diagram

```
╔══════════════════════════════════════════════════════════╗
║              RASPBERRY PI 5 GPIO HEADER                  ║
║  (top view — pin 1 = top-left, pin 2 = top-right)       ║
╠══════════╦════╦════╦════════════════════════════════════╣
║  3.3V    ║  1 ║  2 ║  5V  ──────────────┐ (LED VIN)   ║
║  SDA     ║  3 ║  4 ║  5V                │             ║
║  SCL     ║  5 ║  6 ║  GND ──────────────┤ (LED GND)   ║
║  GPIO 4  ║  7 ║  8 ║  TXD               │             ║
║  GND     ║  9 ║ 10 ║  RXD               │             ║
║ GPIO 17  ║ 11 ║ 12 ║  GPIO 18 ──────────┘ (LED DATA)  ║
║ GPIO 27  ║ 13 ║ 14 ║  GND ──── MUTE BTN (other leg)   ║
║ GPIO 22  ║ 15 ║ 16 ║  GPIO 23                          ║
║  3.3V    ║ 17 ║ 18 ║  GPIO 24                          ║
║  MOSI    ║ 19 ║ 20 ║  GND                              ║
║  MISO    ║ 21 ║ 22 ║  GPIO 25                          ║
║  SCLK    ║ 23 ║ 24 ║  CE0                              ║
║  GND     ║ 25 ║ 26 ║  CE1                              ║
╚══════════╩════╩════╩════════════════════════════════════╝

  GPIO 17 (pin 11) ── [Mute Button] ── GND (pin 9)
  GPIO 27 (pin 13) ── [PTT Button]  ── GND (pin 14)  [optional]
  GPIO 22 (pin 15) ── [Vol Up]      ── GND [optional]
  GPIO 23 (pin 16) ── [Vol Down]    ── GND [optional]
```

---

## 1. LED Ring (WS2812B NeoPixel)

```
WS2812B Ring           Raspberry Pi 5
─────────────          ───────────────
VIN (5V)    ────────── Pin 2  (5V)
GND         ────────── Pin 6  (GND)
DATA IN     ────────── Pin 12 (GPIO 18, PWM0)

⚠ IMPORTANT:
- Add a 300–500 Ω resistor in series on the DATA line.
- Add a 1000 µF capacitor between 5V and GND near the LED ring.
- GPIO 18 MUST be used for NeoPixel (it uses hardware PWM).
- If powering > 8 LEDs at full brightness, use an external 5V supply.
```

**Fritzing connection:**
```
Pi Pin 2 (5V) ──── LED VIN
Pi Pin 6 (GND) ─── LED GND
Pi Pin 12 ─── [330Ω] ─── LED DIN
```

---

## 2. Mute Button

```
Mute Button             Raspberry Pi 5
───────────             ───────────────
One leg  ────────────── Pin 11 (GPIO 17)
Other leg ───────────── Pin 9  (GND)

The button is configured as pull-up. Pressing it pulls GPIO 17 LOW.
No external resistor needed (Pi has internal pull-ups).
```

---

## 3. PTT Button (Optional)

```
PTT Button              Raspberry Pi 5
──────────              ───────────────
One leg  ────────────── Pin 13 (GPIO 27)
Other leg ───────────── Pin 14 (GND)
```

---

## 4. USB Microphone

Simply plug the USB microphone into any USB port on the Pi.
Run `arecord -l` to confirm it's detected.

**Recommended mics:**
- ReSpeaker 2-Mic Pi HAT (best — designed for Pi)
- Any USB conference microphone
- PlayStation Eye Camera (cheap, excellent mic array)

---

## 5. Speaker + Amplifier

### Option A — PAM8403 3W Amp (recommended, ~$2)
```
PAM8403 Amp             Raspberry Pi 5
───────────             ───────────────
VCC         ────────── Pin 4  (5V)
GND         ────────── Pin 6  (GND)
L IN        ────────── 3.5mm jack L channel (via audio HAT or USB DAC)
R IN        ────────── 3.5mm jack R channel
L OUT+/OUT- ────────── Speaker + / -
```

### Option B — USB DAC + Passive Speaker
Use any USB sound card + 4Ω or 8Ω speaker with a small amp.

### Option C — HDMI Audio
Connect a monitor/TV with built-in speakers via HDMI.
Set default output: `sudo raspi-config → System → Audio → HDMI`

> **Note:** Raspberry Pi 5 does **not** have a 3.5mm headphone jack.
> You need either a USB DAC, audio HAT, or HDMI for audio output.

---

## 6. Power Supply

Use a **5V 5A USB-C** power supply.
- Pi 5 alone: ~3A
- Pi 5 + LED ring (12 px max brightness): ~4.5A
- Always use the official Pi 5 PSU to avoid under-voltage warnings.

---

## LED Status Reference

| Color | Pattern | State |
|---|---|---|
| Blue (dim) | Breathing pulse | Standby — waiting for wake word |
| Cyan/Green | Solid | Listening — recording speech |
| Amber | Spinning chase | Processing — waiting for AI |
| Blue (bright) | Solid | Speaking — playing response |
| Purple | Solid | Muted — microphone disabled |
| Red | 3 flashes | Error |
