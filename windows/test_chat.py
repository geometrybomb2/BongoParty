import queue
import tempfile
import time
from pathlib import Path
from PIL import Image

import webui
from network import Client, Relay, chat_messages, chat_text, sanitize_bubble

assert chat_text('  привет   друг  ') == 'привет друг'
assert chat_text('первая строка\r\nвторая  строка') == 'первая строка\nвторая строка'
assert chat_text('1\n2\n3\n4\n5\n6\n7') == '1\n2\n3\n4\n5\n6'
assert chat_messages([{'id': 'a' * 32, 'text': 'ok', 'time': time.time()}, {'bad': 1}])[0]['text'] == 'ok'
assert sanitize_bubble({'style': 'night'}) == {'style': 'night'}
assert sanitize_bubble({'style': 'custom', 'hash': 'bad', 'data': 'abc'}) is None
from bubble_render import DEFAULT_BUBBLE_SPEC
constructed_ok = sanitize_bubble({'style': 'constructed', 'spec': DEFAULT_BUBBLE_SPEC})
assert constructed_ok and constructed_ok['style'] == 'constructed'
for value in ('', 'x' * 181, '\x00'):
    try:
        chat_text(value)
        raise AssertionError('invalid message accepted')
    except ValueError:
        pass

with tempfile.TemporaryDirectory() as tmp:
    old_data = webui.DATA
    webui.DATA = Path(tmp)
    webui._bubble_payload_cache = None
    try:
        Image.new('RGBA', (120, 60), (255, 120, 180, 255)).save(webui.DATA / 'bubble.png')
        webui.set_bubble_style('custom')
        payload = webui.bubble_payload()
        assert payload['style'] == 'custom' and len(payload['hash']) == 16 and payload['data']

        relay = Relay()
        first = second = None
        try:
            first = Client('127.0.0.1', relay.port, relay.code, 'one', 'cat')
            second = Client('127.0.0.1', relay.port, relay.code, 'two', 'cat')
            first.chat('привет!', bubble=payload)
            deadline = time.monotonic() + 5
            received = None
            while time.monotonic() < deadline:
                try:
                    kind, state = second.events.get(timeout=.5)
                except queue.Empty:
                    continue
                if kind == 'state' and any(p.get('chat') and p['chat'][-1]['text'] == 'привет!' for p in state):
                    received = next(p['chat'][-1] for p in state if p.get('chat') and p['chat'][-1]['text'] == 'привет!')
                    break
            assert received is not None, 'chat was not delivered'
            assert received.get('bubble', {}).get('hash') == payload['hash']
            resolved_path, resolved_color = webui.resolve_bubble(received['bubble'])
            assert resolved_path.is_file() and resolved_color == webui.BUBBLE_STYLES['custom']

            # Constructed bubble sync check
            webui.save_bubble_design(DEFAULT_BUBBLE_SPEC)
            constructed_payload = webui.bubble_payload()
            first.chat('первая\nвторая', bubble=constructed_payload)
            deadline = time.monotonic() + 5
            received_c = None
            while time.monotonic() < deadline:
                try:
                    kind, state = second.events.get(timeout=.5)
                except queue.Empty:
                    continue
                if kind == 'state' and any(p.get('chat') and p['chat'][-1]['text'] == 'первая\nвторая' for p in state):
                    received_c = next(p['chat'][-1] for p in state if p.get('chat') and p['chat'][-1]['text'] == 'первая\nвторая')
                    break
            assert received_c is not None and received_c['bubble']['style'] == 'constructed'
            print('PASS: LAN room delivers chat with synced custom and constructed bubbles')
        finally:
            if first:
                first.close()
            if second:
                second.close()
            relay.close()
    finally:
        webui.DATA = old_data
        webui._bubble_payload_cache = None
