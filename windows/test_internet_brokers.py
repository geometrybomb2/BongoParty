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
    build_broker_spec,
    normalize_broker,
    normalize_custom_broker,
    probe_brokers,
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

for bid in ("bongo", "emqx", "hivemq"):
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
assert normalize_broker("bongo") == "bongo"
assert normalize_broker("elxmqtt") == "elxmqtt"
assert normalize_broker("emqx") == "emqx"
assert normalize_broker("hivemq") == "hivemq"
assert normalize_broker("invalid") == "auto"
assert normalize_broker(None) == "auto"
opts = broker_options()
assert opts[0]["id"] == "auto"
assert [o["id"] for o in opts[1:-1]] == [b["id"] for b in BROKERS]
assert opts[-1]["id"] == "custom"

# 2b. Custom broker normalization, tokens, and build_broker_spec
custom_tok = _format_token("BP2-", "custom", raw)
assert custom_tok.startswith("BP2-custom-")
assert _parse_token(custom_tok, "BP2-") == (secret, pub, "custom")
custom_h_tok = _format_token("BPH2-", "custom", raw)
assert _parse_token(custom_h_tok, "BPH2-") == (secret, pub, "custom")

assert normalize_broker("custom") == "custom"
cfg_tcp = normalize_custom_broker({"host": " 185.10.20.30 ", "port": 1883, "tls": False, "username": " bp ", "password": "secret"})
spec_tcp = build_broker_spec("custom", cfg_tcp)
assert spec_tcp["host"] == "185.10.20.30" and spec_tcp["port"] == 1883 and spec_tcp["tls"] is False and spec_tcp["username"] == "bp"
spec_tls = build_broker_spec("custom", {"host": "mqtt.example.ru", "port": 8883, "tls": True})
assert spec_tls["tls"] is True and spec_tls["username"] is None and spec_tls["chunk"] == 48 * 1024
try:
    build_broker_spec("custom", {"host": ""})
    raise AssertionError("Expected ValueError for empty custom host")
except ValueError:
    pass

# 2c. Silent auto-reconnect after unexpected disconnect (no error event)
created_clients = []


class ReconnectFakeMqtt:
    def __init__(self, *args, **kwargs):
        self.on_connect = None
        self.on_subscribe = None
        self.on_message = None
        self.on_disconnect = None
        self.connected = False
        created_clients.append(self)

    def username_pw_set(self, u, p):
        pass

    def tls_set_context(self, ctx):
        pass

    def connect(self, host, port, keepalive=20):
        pass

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


with patch.object(internet_room.mqtt, "Client", ReconnectFakeMqtt):
    rc = InternetClient("RecHost", "a" * 64, broker="custom", custom_broker={"host": "127.0.0.1", "port": 1883, "tls": False})
    try:
        assert len(created_clients) == 1
        first_mqtt = created_clients[0]
        # Simulate unexpected disconnect after initial connect
        first_mqtt.connected = False
        rc._on_disconnect(first_mqtt, None, SimpleNamespace(is_disconnect_packet_from_server=False), SimpleNamespace(value=128), None)
        assert rc._failure is None
        assert rc._reconnecting is True
        # Wait for _run loop to reconnect silently
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and rc._reconnecting:
            time.sleep(0.05)
        assert not rc._reconnecting, "expected silent reconnect to finish"
        assert rc._failure is None
        assert len(created_clients) == 2
        # Confirm no error event was emitted
        while not rc.events.empty():
            kind, _ = rc.events.get_nowait()
            assert kind != "error", f"unexpected error event: {kind}"
    finally:
        rc.close()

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
        if host in ("157.228.135.199", "demo.elxmqtt.ru"):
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
        assert attempted[0] == ("157.228.135.199", ("bongoparty", "bp-public-2026"))
        assert attempted[1] == ("demo.elxmqtt.ru", ("demo", "demo1234"))
        assert attempted[2] == ("broker.emqx.io", None)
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

# 5. Live 2-client roundtrip on primary broker bongo (via auto) with full custom bubble intact
probe = probe_brokers(timeout=3.0)
assert probe["bongo"]["ok"] is True, f"bongo probe failed: {probe}"

host = guest = None
try:
    host = InternetClient("HostBP", "a" * 64, broker="auto")
    assert host.broker_id == "bongo" and host.asset_chunk == 48 * 1024 and host.invite.startswith("BP2-bongo-")
    guest = InternetClient("GuestBP", "b" * 64, invite=host.invite)
    assert guest.broker_id == "bongo"

    large_bubble = {"style": "custom", "hash": "1" * 16, "data": "B" * 3500}
    host.chat("Привет через BongoParty RU", bubble=large_bubble)

    deadline = time.monotonic() + 8
    got_entry = None
    while time.monotonic() < deadline:
        try:
            kind, members = guest.events.get(timeout=0.5)
        except queue.Empty:
            continue
        if kind == "state":
            for m in members:
                if m["nick"] == "HostBP":
                    for c in m.get("chat", []):
                        if c["text"] == "Привет через BongoParty RU":
                            got_entry = c
                            break
        if got_entry is not None:
            break
    assert got_entry is not None, "guest did not receive chat over bongo"
    assert got_entry.get("bubble") == large_bubble, f"expected full custom bubble on bongo, got {got_entry.get('bubble')}"
finally:
    if guest:
        guest.close()
    if host:
        host.close()

# 6. Live 2-client roundtrip on backup broker emqx (with large constructed bubble fallback)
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

print("PASS: internet broker tokens, auto-fallback, 2400B ModelShare chunking, live bongo (full bubble) & emqx roundtrip")
