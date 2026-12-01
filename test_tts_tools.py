"""Test TTS (gTTS) — synthesize speech to file."""
import sys
sys.path.insert(0, '.')

print('=== TEST 6: TTS (gTTS) ===')
try:
    from tts import get_tts
    tts = get_tts()
    print('  TTS initialized: %s, format: %s' % (type(tts).__name__, tts.audio_format))
    
    audio = tts.synthesize('Hello, I am Nova, your AI smart speaker.')
    assert audio is not None, 'TTS returned None'
    assert len(audio) > 1000, 'TTS audio suspiciously short: %d bytes' % len(audio)
    print('  Synthesized: %d bytes of %s audio' % (len(audio), tts.audio_format))
    
    # Save to verify
    with open('test_nova_tts.mp3', 'wb') as f:
        f.write(audio)
    print('  Saved to test_nova_tts.mp3')
    print('  PASSED')

except Exception as e:
    print('  FAILED: %s: %s' % (type(e).__name__, e))
    import traceback; traceback.print_exc()

print('')
print('=== TEST 7: Smart Home Tools ===')
try:
    from smart_home.registry import ToolRegistry
    
    registry = ToolRegistry()
    tools = registry.list_tools()
    print('  Loaded tools: %s' % list(tools.keys()))
    assert len(tools) > 0, 'No tools loaded!'
    
    # Test custom commands (no HA needed)
    result = registry.execute('custom', 'what_time')
    assert result is not None
    assert "It's" in result or ":" in result
    print('  what_time: %r' % result)
    
    result = registry.execute('custom', 'what_date')
    assert result is not None
    assert '20' in result  # year
    print('  what_date: %r' % result)
    
    result = registry.execute('custom', 'tell_joke')
    assert result is not None
    assert len(result) > 10
    print('  tell_joke: %r' % result[:60])
    
    # Test unknown command error handling
    result = registry.execute('custom', 'nonexistent_command')
    assert result is not None
    assert 'nonexistent_command' in result or "don't know" in result
    print('  unknown_command handled: %r' % result)
    
    # Test tool descriptions for prompt
    desc = registry.get_tool_descriptions_for_prompt()
    if desc:
        print('  Tool prompt description: %d chars' % len(desc))
    
    print('  PASSED')

except Exception as e:
    print('  FAILED: %s: %s' % (type(e).__name__, e))
    import traceback; traceback.print_exc()

print('')
print('=== TEST 8: Logger Scrubbing (re-verify after fix) ===')
try:
    from utils.logger import get_logger, _scrub
    
    # Test type preservation
    import logging
    log = get_logger('test_scrub')
    
    # This should not crash with %d formatting
    try:
        log.warning('%s failed attempt %d/%d: %s - retrying in %.1fs',
                   'test_func', 1, 3, 'SomeError', 2.0)
        print('  %d format with int: OK')
    except Exception as e:
        print('  FAILED %d format: %s' % (0, e))
    
    # Groq key scrubbing
    key = 'gsk_' + 'x' * 48
    scrubbed = _scrub('Key is ' + key)
    assert key not in scrubbed
    print('  API key scrubbed: OK')
    
    # Normal message not scrubbed
    normal = _scrub('Hello world from Nova speaker')
    assert normal == 'Hello world from Nova speaker'
    print('  Normal text preserved: OK')
    
    print('  PASSED')

except Exception as e:
    print('  FAILED: %s: %s' % (type(e).__name__, e))
    import traceback; traceback.print_exc()
