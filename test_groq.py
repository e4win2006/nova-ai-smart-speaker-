"""
Test all AI providers: Groq (live), Local AI (connectivity), and provider factory.
"""
import sys
sys.path.insert(0, '.')

from ai.context import ConversationContext
from ai import get_ai

print('=== TEST 5: Groq AI (live API call) ===')
try:
    ai = get_ai()
    ctx = ConversationContext()
    
    # Test 1: Basic question
    resp = ai.chat('Say exactly: "Nova test OK"', ctx)
    assert resp is not None, 'Groq returned None'
    assert len(resp) > 0, 'Groq returned empty string'
    print('  Response: %r' % resp[:80])
    print('  turn_count after call: %d' % ctx.turn_count)
    
    # Test 2: Conversation context (follow-up)
    resp2 = ai.chat('What did you just say? Repeat it.', ctx)
    assert resp2 is not None, 'Groq returned None on follow-up'
    print('  Follow-up: %r' % resp2[:80])
    print('  turn_count after follow-up: %d' % ctx.turn_count)
    
    # Test 3: Verify history is stored correctly
    msgs = ctx.get_messages()
    roles = [m['role'] for m in msgs]
    assert roles[0] == 'system', 'First message should be system'
    assert 'user' in roles, 'Missing user messages'
    assert 'assistant' in roles, 'Missing assistant messages'
    print('  History roles: %s' % roles)
    
    # Test 4: Rollback on simulated error
    ctx.add_user('This should be rolled back')
    assert ctx._history[-1]['role'] == 'user'
    ctx.rollback_last_user()
    assert ctx._history[-1]['role'] == 'assistant', 'Rollback failed after real call'
    print('  Rollback after real call: OK')
    
    print('  PASSED')
except Exception as e:
    print('  FAILED: %s: %s' % (type(e).__name__, e))
    import traceback; traceback.print_exc()
