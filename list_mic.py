import sounddevice as sd

print("--- HOST AUDIO DEVICES ---")
for i, d in enumerate(sd.query_devices()):
    if d['max_input_channels'] > 0:
        print(f"Input [{i}]: {d['name']} (hostapi={d['hostapi']}, in_channels={d['max_input_channels']}, rate={d['default_samplerate']})")

default_in = sd.default.device[0]
print(f"\nDefault Input Device Index: {default_in}")
if default_in is not None and default_in >= 0:
    print(f"Active Built-in Mic: {sd.query_devices(default_in)['name']}")
