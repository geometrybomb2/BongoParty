import array
import io
import queue
import time
from PIL import Image

import discord_rpc
from internet_room import _player
from network import Client, Relay
from pet_layers import LayerState, has_mic_layer, validate
from voice_input import VoiceGate, list_input_devices, rms_level, rms_to_meter

# 1. Voice RMS and hysteresis gate
assert rms_level(b'') == 0.0
loud = array.array('h', [10000, -10000] * 160).tobytes()
rms = rms_level(loud)
assert 0.25 < rms < 0.35
assert rms_to_meter(rms) > 50
gate = VoiceGate(threshold=18, hold_seconds=0.18)
assert not gate.update(5, 1.0)
assert gate.update(35, 1.1)
assert gate.update(0, 1.2)   # within 180 ms hold
assert not gate.update(0, 1.35)  # past hold
assert not gate.update(80, 1.4, muted=True)
assert isinstance(list_input_devices(), list) and list_input_devices()[0]['id'] == -1

IMG_A = 'bongoparty-layers/' + 'a' * 64 + '.png'
IMG_B = 'bongoparty-layers/' + 'b' * 64 + '.png'
IMG_C = 'bongoparty-layers/' + 'c' * 64 + '.png'
IMG_D = 'bongoparty-layers/' + 'd' * 64 + '.png'

# 2. pet_layers mic trigger + custom afk.delay + explicit set_afk / set_speaking
def make_doc(delay=2):
    return validate({
        'version': 1,
        'layers': [
            {
                'name': 'Body', 'image': IMG_A, 'alternate': None,
                'trigger': 'always', 'mode': 'show',
            },
            {
                'name': 'Mouth', 'image': IMG_B, 'alternate': IMG_C,
                'trigger': 'mic', 'mode': 'replace',
            },
        ],
        'afk': {
            'frames': [IMG_D],
            'interval': 0.5,
            'enabled': True,
            'delay': delay,
        },
    })

doc = make_doc(delay=2)
assert has_mic_layer(doc) is True
assert doc['afk']['delay'] == 2.0
images = {
    IMG_A: Image.new('RGBA', (20, 20), (10, 10, 10, 255)),
    IMG_B: Image.new('RGBA', (20, 20), (0, 0, 255, 255)),
    IMG_C: Image.new('RGBA', (20, 20), (255, 0, 0, 255)),
    IMG_D: Image.new('RGBA', (20, 20), (0, 255, 0, 255)),
}
state = LayerState(doc, now=0.0, random_delay=lambda: 999.0)
sig_silent = state.frame_signature((40, 40), 10.0)
assert sig_silent[0] == 'layers'
state.set_speaking(True, 10.0)
sig_speak = state.frame_signature((40, 40), 10.05)
assert sig_speak != sig_silent
rendered_speak = state.render(images, (40, 40), 10.05)
assert rendered_speak.getpixel((20, 20))[0] > 200  # alternate red mouth frame active

# Custom 2-minute AFK delay
state.set_speaking(False, 10.0)
assert state.frame_signature((40, 40), 129.0)[0] == 'layers'
assert state.frame_signature((40, 40), 131.0)[0] == 'afk'

# Speaking wakes local AFK immediately
state.set_speaking(True, 132.0)
assert state.frame_signature((40, 40), 132.0)[0] == 'layers'

# Explicit remote AFK overrides local timer
state.set_afk(True, 133.0)
assert state.frame_signature((40, 40), 133.1)[0] == 'afk'
state.set_afk(False, 134.0)
assert state.frame_signature((40, 40), 134.1)[0] == 'layers'

# 3. Discord IPC binary framing roundtrip
payload = {'cmd': 'SET_ACTIVITY', 'args': {'pid': 123, 'activity': {'details': 'В комнате'}}}
frame = discord_rpc.encode_frame(discord_rpc.OP_FRAME, payload)
op, decoded = discord_rpc.decode_frame(io.BytesIO(frame))
assert op == discord_rpc.OP_FRAME and decoded == payload

# 4. LAN presence sync (speaking + afk) and internet_room._player validation
sample_player = _player({
    'id': 'a' * 32, 'nick': 'Alice', 'model': 'cat', 'count': 5,
    'pose': 'idle', 'cursor': [0, 0], 'speaking': True, 'afk': False,
})
assert sample_player['speaking'] is True and sample_player['afk'] is False

relay = Relay()
first = second = None
try:
    first = Client('127.0.0.1', relay.port, relay.code, 'one', 'cat')
    second = Client('127.0.0.1', relay.port, relay.code, 'two', 'cat')
    first.set_presence(speaking=True, afk=False)
    deadline = time.monotonic() + 5
    saw_speak = False
    while time.monotonic() < deadline:
        try:
            kind, members = second.events.get(timeout=0.5)
        except queue.Empty:
            continue
        if kind == 'state' and any(m['nick'] == 'one' and m.get('speaking') is True for m in members):
            saw_speak = True
            break
    assert saw_speak, 'speaking presence was not delivered'

    first.set_presence(speaking=False, afk=True)
    deadline = time.monotonic() + 5
    saw_afk = False
    while time.monotonic() < deadline:
        try:
            kind, members = second.events.get(timeout=0.5)
        except queue.Empty:
            continue
        if kind == 'state' and any(m['nick'] == 'one' and m.get('afk') is True and m.get('speaking') is False for m in members):
            saw_afk = True
            break
    assert saw_afk, 'afk presence was not delivered'
finally:
    if first:
        first.close()
    if second:
        second.close()
    relay.close()

print('PASS: voice gate, mic layer, custom AFK delay, Discord IPC framing, and presence sync')

# 5. DesktopUI.dispatch model-folder action
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import webui

with TemporaryDirectory() as tmp:
    model_dir = Path(tmp) / 'pet-dir'
    model_dir.mkdir()
    model_file = model_dir / 'demo.model3.json'
    model_file.write_text('{}', encoding='utf-8')
    fake_ui = webui.DesktopUI.__new__(webui.DesktopUI)
    fake_ui.app = SimpleNamespace(
        models={'Demo': model_file},
        model=SimpleNamespace(get=lambda: 'Demo'),
    )
    fake_ui.state = lambda: {'models': ['Demo'], 'model': 'Demo'}
    with patch('os.startfile') as startfile_mock:
        res = fake_ui.dispatch({'action': 'model-folder', 'model': 'Demo'})
        startfile_mock.assert_called_once_with(str(model_dir))
        assert res['path'] == str(model_dir)
    try:
        fake_ui.dispatch({'action': 'model-folder', 'model': 'Unknown'})
        raise AssertionError('Expected ValueError for unknown model')
    except ValueError:
        pass
print('PASS: model-folder dispatch action')

# 6. Jump-and-hover speaking bounce offset and right-click pet menu
from app import App, voice_bounce_offset
assert voice_bounce_offset(True, 0.0, 0, 100) == 0
assert voice_bounce_offset(True, 0.11, 0, 100) == -13
assert voice_bounce_offset(True, 0.21, 0, 100) == -8
assert voice_bounce_offset(True, 5.0, 0, 100) == -8
assert voice_bounce_offset(True, 0.21, 0, 125) == -10
assert voice_bounce_offset(False, 0.08, -8, 100) == -4
assert voice_bounce_offset(False, 0.16, -8, 100) == 0
assert voice_bounce_offset(False, 0.0, 0, 100) == 0

scheduled = []
shown = []
fake_app = App.__new__(App)
fake_app.tray = SimpleNamespace(window=123, menu=lambda: 'menu')
fake_app.root = SimpleNamespace(after=lambda delay, cb: scheduled.append((delay, cb)))
fake_app.show = lambda: shown.append(True)
fake_app.show_pet_menu()
assert len(scheduled) == 1 and scheduled[0][0] == 0 and scheduled[0][1]() == 'menu'
assert not shown

fake_app.tray = None
fake_app.show_pet_menu()
assert shown == [True]
print('PASS: voice_bounce_offset and show_pet_menu')
