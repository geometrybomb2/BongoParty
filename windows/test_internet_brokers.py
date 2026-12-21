import base64
import hashlib
import json
import queue
import secrets
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import internet_room
from internet_room import (
    BROKERS,
    InternetClient,
    _format_token,
    _parse_token,
    broker_options,
    normalize_broker,
)
from model_share import ModelShare, model_key
from pet_layers import validate

# 1. Token format/parse roundtrip (legacy elxmqtt + backup brokers + unknown broker rejection)
secret = secrets.token_bytes(32)
pub = secrets.token_bytes(32)
raw = secret + pub

tok_legacy = _format_token("BP2-", "elxmqtt", raw)
assert tok_legacy.startswith("BP2-") and len(tok_legacy) == 4 + 86
assert _parse_token(tok_legacy, "BP2-") == (secret, pub, "elxmqtt")

for bid in ("emqx", "hivemq"):
    tok = _format_token("BP2-", bid, raw)
    assert tok.startswith(f"BP2-{bid}-")
    assert _parse_token(tok, "BP2-") == (secret, pub, bid)
    h_tok = _format_token("BPH2-", bid, raw)
    assert h_tok.startswith(f"BPH2-{bid}-")
    assert _parse_token(h_tok, "BPH2-") == (secret, pub, bid)

try:
    _parse_token(f"BP2-unknown-{tok_legacy[4:]}", "BP2-")
    raise AssertionError("Expected ValueError for unknown broker")
except ValueError:
    pass

# 2. normalize_broker and broker_options
assert normalize_broker("auto") == "auto"
assert normalize_broker("elxmqtt") == "elxmqtt"
assert normalize_broker("emqx") == "emqx"
assert normalize_broker("hivemq") == "hivemq"
assert normalize_broker("invalid") == "auto"
assert normalize_broker(None) == "auto"
opts = broker_options()
assert opts[0]["id"] == "auto"
assert [o["id"] for o in opts[1:]] == [b["id"] for b in BROKERS]

# 3. Auto-fallback skips failed broker and connects to next working backup
attempted = []


class FakeMqtt:
    def __init__(self, *args, **kwargs):
        self.on_connect = None
        self.on_subscribe = None
        self.on_message = None
        self.on_disconnect = None
        self.creds = None
        self.host = None
        self.connected = False

    def username_pw_set(self, u, p):
        self.creds = (u, p)

    def tls_set_context(self, ctx):
        pass

    def connect(self, host, port, keepalive=20):
        self.host = host
        attempted.append((host, self.creds))
        if host == "demo.elxmqtt.ru":
            raise TimeoutError("simulated outage")

    def loop_start(self):
        self.connected = True
        if self.on_connect:
            self.on_connect(self, None, None, SimpleNamespace(is_failure=False, value=0), None)
        if self.on_subscribe:
            self.on_subscribe(self, None, 1, [SimpleNamespace(is_failure=False, value=0)], None)

    def publish(self, topic, payload, qos=0, retain=False):
        pass

    def subscribe(self, topic, qos=0):
        pass

    def is_connected(self):
        return self.connected

    def disconnect(self):
        self.connected = False

    def loop_stop(self):
        pass


with patch.object(internet_room.mqtt, "Client", FakeMqtt):
    hc = InternetClient("Host", "a" * 64, broker="auto")
    try:
        assert attempted[0] == ("demo.elxmqtt.ru", ("demo", "demo1234"))
        assert attempted[1] == ("broker.emqx.io", None)
        assert hc.broker_id == "emqx"
        assert hc.asset_chunk == 2400
        assert hc.invite.startswith("BP2-emqx-")
        assert hc.host_credentials.startswith("BPH2-emqx-")
    finally:
        hc.close()

# 4. ModelShare multi-chunk transfer with chunk=2400 (>10 KB PNG)
from PIL import Image
import io

with tempfile.TemporaryDirectory() as tmp:
    src_dir = Path(tmp) / "src"
    src_dir.mkdir()
    layer_dir = src_dir / "bongoparty-layers"
    layer_dir.mkdir()
    # Create a noisy PNG > 12 KB so multiple 2400-byte chunks are required
    noise = Image.frombytes("RGBA", (128, 128), secrets.token_bytes(128 * 128 * 4))
    buf = io.BytesIO()
    noise.save(buf, format="PNG")
    png_bytes = buf.getvalue()
    assert len(png_bytes) > 12000, f"expected >12KB png, got {len(png_bytes)}"
    digest = hashlib.sha256(png_bytes).hexdigest()
    rel = f"bongoparty-layers/{digest}.png"
    (layer_dir / f"{digest}.png").write_bytes(png_bytes)
    model_path = src_dir / "noisy.model3.json"
    model_path.write_text('{"BongoPartyLayers":1}', encoding="utf-8")
    doc = validate({
        "version": 1,
        "layers": [{"name": "Body", "image": rel, "alternate": None, "trigger": "always", "mode": "show"}],
    })
    (src_dir / "pet-layer-model.json").write_text(json.dumps(doc), encoding="utf-8")
    key = model_key(model_path)

    class LoopClient:
        def __init__(self, cid, peer_box):
            self.id = cid
            self.peer_box = peer_box
            self.assets = queue.Queue()
            self.asset_chunk = 2400

        def send_asset(self, target, frame):
            self.peer_box[target].assets.put((self.id, frame))

    peers = {}
    c_sender = LoopClient("sender", peers)
    c_recv = LoopClient("recv", peers)
    peers["sender"] = c_sender
    peers["recv"] = c_recv

    s_share = ModelShare(c_sender, key, model_path, Path(tmp) / "recv_cache_s")
    r_share = ModelShare(c_recv, "0" * 64, None, Path(tmp) / "recv_cache_r")
    try:
        assert s_share.chunk == 2400 and r_share.chunk == 2400
        r_share.want("sender", key)
        kind, (got_key, got_path) = r_share.events.get(timeout=8)
        assert kind == "ready" and got_key == key and got_path.is_file()
    finally:
        s_share.close()
        r_share.close()

# 5. Live 2-client roundtrip on backup broker emqx (with large constructed bubble fallback)
host = guest = None
try:
    host = InternetClient("HostBP", "a" * 64, broker="emqx")
    assert host.broker_id == "emqx" and host.invite.startswith("BP2-emqx-")
    guest = InternetClient("GuestBP", "b" * 64, invite=host.invite)
    assert guest.broker_id == "emqx"

    # Send chat with an oversized bubble payload; must gracefully fall back and deliver
    huge_bubble = {"style": "custom", "hash": "0" * 16, "data": "A" * 5000}
    host.chat("Привет через EMQX", bubble=huge_bubble)

    deadline = time.monotonic() + 8
    saw_chat = False
    while time.monotonic() < deadline:
        try:
            kind, members = guest.events.get(timeout=0.5)
        except queue.Empty:
            continue
        if kind == "state":
            for m in members:
                if m["nick"] == "HostBP" and any(c["text"] == "Привет через EMQX" for c in m.get("chat", [])):
                    saw_chat = True
                    break
        if saw_chat:
            break
    assert saw_chat, "guest did not receive chat over emqx"
finally:
    if guest:
        guest.close()
    if host:
        host.close()

print("PASS: internet broker tokens, auto-fallback, 2400B ModelShare chunking, and live emqx roundtrip")
