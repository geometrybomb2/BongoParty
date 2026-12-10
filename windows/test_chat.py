import queue
import time

from network import Client, Relay, chat_messages, chat_text

assert chat_text('  привет   друг  ') == 'привет друг'
assert chat_messages([{'id': 'a' * 32, 'text': 'ok', 'time': time.time()}, {'bad': 1}])[0]['text'] == 'ok'
for value in ('', 'x' * 181, '\x00'):
    try:
        chat_text(value)
        raise AssertionError('invalid message accepted')
    except ValueError:
        pass

relay = Relay()
first = second = None
try:
    first = Client('127.0.0.1', relay.port, relay.code, 'one', 'cat')
    second = Client('127.0.0.1', relay.port, relay.code, 'two', 'cat')
    first.chat('привет!')
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            kind, state = second.events.get(timeout=.5)
        except queue.Empty:
            continue
        if kind == 'state' and any(p.get('chat') and p['chat'][-1]['text'] == 'привет!' for p in state):
            break
    else:
        raise AssertionError('chat was not delivered')
    print('PASS: LAN room delivers chat')
finally:
    if first:
        first.close()
    if second:
        second.close()
    relay.close()
