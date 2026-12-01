import sys
sys.path.insert(0, '.')

print('=== TEST 4: Conversation Context ===')
from ai.context import ConversationContext
ctx = ConversationContext()

ctx.add_user('Hello')
ctx.add_assistant('Hi there!')
ctx.add_user('What is 2+2?')
ctx.add_assistant('4')

msgs = ctx.get_messages()
assert msgs[0]['role'] == 'system', 'Expected system first, got ' + msgs[0]['role']
assert msgs[1]['role'] == 'user' and msgs[1]['content'] == 'Hello'
assert msgs[2]['role'] == 'assistant' and msgs[2]['content'] == 'Hi there!'
print('  Messages: %d (1 system + %d history)' % (len(msgs), len(msgs)-1))
print('  turn_count: %d' % ctx.turn_count)

# Test rollback
ctx.add_user('This will fail')
assert ctx._history[-1]['role'] == 'user'
ctx.rollback_last_user()
assert ctx._history[-1]['role'] == 'assistant', 'Rollback failed'
print('  rollback_last_user: OK')

# Test trim
ctx2 = ConversationContext()
ctx2._max_turns = 2
for i in range(5):
    ctx2.add_user('Q%d' % i)
    ctx2.add_assistant('A%d' % i)
assert ctx2.turn_count <= 4, 'Trim failed: %d messages' % ctx2.turn_count
print('  trim at max_turns=2: %d messages (expected 4)' % ctx2.turn_count)

# Test Gemini history format
gemini_h = ctx.get_gemini_history()
for item in gemini_h:
    assert item['role'] in ('user', 'model'), 'Bad Gemini role: ' + item['role']
    assert 'parts' in item
print('  Gemini history format: OK (%d items)' % len(gemini_h))

# Test system_prompt setter
ctx.system_prompt = 'New prompt'
assert ctx.system_prompt == 'New prompt'
msgs2 = ctx.get_messages()
assert msgs2[0]['content'] == 'New prompt'
print('  system_prompt setter: OK')

# Test clear
ctx.clear()
assert ctx.turn_count == 0
print('  clear(): OK')
print('  PASSED')
