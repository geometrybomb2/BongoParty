"""Six-player rooms using an encrypted channel on a public MQTT broker."""
import base64
import hashlib
import hmac
import json
import math
import queue
import re
import secrets
import ssl
import threading
import time
import sys

import paho.mqtt.client as mqtt
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from network import ASSET_LIMIT, ROOM_LIMIT, _label, chat_text, chat_messages, sanitize_bubble
from diagnostics import event, error_details

BROKER = "demo.elxmqtt.ru"
PORT = 8883
TICK = .2
HEARTBEAT = 4
PEER_TIMEOUT = 18
MAX_PLAYERS = ROOM_LIMIT
POSES = {"idle", "left", "right", "mouse2"}


def broker_tls_context():
    if sys.platform == "win32":
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()


def _key(secret, usage):
    return hmac.digest(secret, b"BongoParty-2/" + usage, "sha256")


def _encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _token(value, prefix):
    if not isinstance(value, str) or not re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_-]{86}", value):
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    raw = base64.urlsafe_b64decode(value[len(prefix):] + "==")
    if _encode(raw) != value[len(prefix):]:
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    return raw[:32], raw[32:]


def _participant_id(public):
    return hashlib.sha256(public).hexdigest()[:32]


def _peer_key(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Неверный ключ участника")
    return bytes.fromhex(value)


def _player(raw):
    if not isinstance(raw, dict):
        raise ValueError("BAD_PLAYER")
    uid = raw.get("id")
    count, pose, cursor = raw.get("count"), raw.get("pose"), raw.get("cursor")
    if not isinstance(uid, str) or not re.fullmatch("[a-f0-9]{32}", uid):
        raise ValueError("BAD_ID")
    if type(count) is not int or not 0 <= count < 2**53 or not isinstance(pose, str) or pose not in POSES:
        raise ValueError("BAD_STATE")
    if not isinstance(cursor, list) or len(cursor) != 2 or not all(
        type(v) in (float, int) and -1 <= v <= 1 for v in cursor
    ):
        raise ValueError("BAD_CURSOR")
    mask = raw.get("effects", 0)
    mask = mask if type(mask) is int and 0 <= mask < 2**32 else 0
    toggles = raw.get("toggles", 0)
    toggles = toggles if type(toggles) is int and 0 <= toggles < 2**32 else 0
    return dict(id=uid, effects=mask, toggles=toggles, nick=_label(raw.get("nick"), 48), model=_label(raw.get("model"), 256),
                count=count, pose=pose, cursor=cursor,
                speaking=bool(raw.get("speaking", False)),
                afk=bool(raw.get("afk", False)),
                chat=chat_messages(raw.get('chat')))


class InternetClient:
    def __init__(self, nick, model, invite=None, *, host_credentials=None, count=0):
        self._is_host = invite is None
        self.host_credentials = None
        if self._is_host:
            if host_credentials is None:
                secret, self._signer = secrets.token_bytes(32), Ed25519PrivateKey.generate()
            else:
                secret, private = _token(host_credentials, "BPH2-")
                self._signer = Ed25519PrivateKey.from_private_bytes(private)
            public = self._signer.public_key().public_bytes_raw()
            self.host_credentials = "BPH2-" + _encode(secret + self._signer.private_bytes_raw())
            invite = "BP2-" + _encode(secret + public)
        else:
            if host_credentials is not None:
                raise ValueError("Сохранение хоста доступно только создателю комнаты")
            secret, public = _token(invite, "BP2-")
            self._signer = Ed25519PrivateKey.generate()
        self._public = self._signer.public_key().public_bytes_raw()
        # The host ID is unique to this run; the invitation remains stable.
        self.id = secrets.token_hex(16) if self._is_host else _participant_id(self._public)
        self._own = dict(id=self.id, nick=_label(nick, 48), model=_label(model, 256),
                         count=count, pose="idle", cursor=[0., 0.], speaking=False, afk=False)
        self.invite = invite
        self._verify = Ed25519PublicKey.from_public_bytes(public)
        self._topic = "bongoparty/v3/" + _key(secret, b"topic").hex()
        self._crypt = {role: AESGCM(_key(secret, role)) for role in (b"H", b"G")}
        self._role = b"H" if self._is_host else b"G"
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._ready = threading.Event()
        self._failure = None
        self._challenge = ""
        self._peers = {}
        self._retired = {}
        self._next_seq = 0
        self._last_sent = 0.
        self._dirty = True
        self.events = queue.Queue(maxsize=3)
        self.assets = queue.Queue(maxsize=32)
        self._mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bp-" + self.id,
                                 clean_session=True, reconnect_on_failure=False)
        self._mqtt.username_pw_set("demo", "demo1234")
        self._mqtt.tls_set_context(broker_tls_context())
        self._mqtt.connect_timeout = 5
        self._mqtt.on_connect = self._on_connect
        self._mqtt.on_subscribe = self._on_subscribe
        self._mqtt.on_message = self._on_message
        self._mqtt.on_disconnect = self._on_disconnect
        event("internet_connect_start", host=self._is_host)
        try:
            self._mqtt.connect(BROKER, PORT, keepalive=20)
            self._mqtt.loop_start()
            if not self._ready.wait(8) or self._failure:
                raise ConnectionError(self._failure or "Сервер интернет-комнат не ответил")
            threading.Thread(target=self._run, daemon=True).start()
            self._notify()
            event("internet_connect_ready", host=self._is_host)
        except BaseException as error:
            event("internet_connect_error", **error_details(error))
            self.close()
            raise

    def _on_connect(self, client, userdata, flags, reason, properties):
        event("mqtt_connect", reason_code=getattr(reason, "value", None), rejected=reason.is_failure)
        if reason.is_failure:
            self._fail("Сервер интернет-комнат отклонил подключение")
        else:
            client.subscribe(self._topic, qos=0)

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        event("mqtt_subscribe", reason_codes=[getattr(reason, "value", None) for reason in reasons])
        if any(reason.is_failure for reason in reasons):
            self._fail("Не удалось открыть интернет-комнату")
        self._ready.set()

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        event("mqtt_disconnect", reason_code=getattr(reason, "value", None), reason_name=str(reason)[:100],
              from_server=getattr(flags, "is_disconnect_packet_from_server", None),
              intentional=self._closed.is_set())
        if not self._closed.is_set():
            self._fail("Связь с сервером интернет-комнат прервалась")

    def _queue(self, kind, value):
        try:
            self.events.put_nowait((kind, value))
        except queue.Full:
            try:
                self.events.get_nowait()
            except queue.Empty:
                pass
            self.events.put_nowait((kind, value))

    def _fail(self, text):
        with self._lock:
            if self._failure is None:
                event("internet_failure", category={
                    "Сервер интернет-комнат отклонил подключение": "broker_rejected",
                    "Не удалось открыть интернет-комнату": "subscribe_failed",
                    "Связь с сервером интернет-комнат прервалась": "broker_disconnected",
                }.get(text, "other"))
                self._failure = text
                self._queue("error", text)
            self._ready.set()

    def _notify(self):
        members = [self._own.copy(), *(data[0] for data in self._peers.values())]
        self._queue("state", members)

    def _publish(self, kind="state"):
        self._next_seq += 1
        self._publish_message(dict(kind=kind, seq=self._next_seq, player=self._own, challenge=""))
        self._last_sent = time.monotonic()
        self._dirty = False

    def _publish_message(self, msg):
        raw = json.dumps(msg, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        role = self._role
        nonce = secrets.token_bytes(12)
        signer = b"" if self._is_host else self._public
        body = role + signer + nonce + self._crypt[role].encrypt(nonce, raw, role + signer)
        self._mqtt.publish(self._topic, body + self._signer.sign(body), qos=0, retain=False)

    def send_asset(self, target, frame):
        with self._lock:
            if self._closed.is_set() or self._failure or target not in self._peers:
                return
            self._publish_message(dict(kind="asset", source=self.id, target=target,
                                       challenge="", asset=frame))

    def _handle_asset(self, msg, role, public):
        source = msg.get("source")
        peer = self._peers.get(source)
        if (msg.get("target") != self.id or msg.get("challenge") != "" or
                not isinstance(msg.get("asset"), dict) or peer is None):
            return
        if (role == b"H" and peer[1] != b"H") or (role == b"G" and
                (peer[1] != public or source != _participant_id(public))):
            return
        try:
            self.assets.put_nowait((source, msg["asset"]))
        except queue.Full:
            pass

    def _on_message(self, client, userdata, message):
        data = message.payload
        role = data[:1]
        if (message.retain or not 93 <= len(data) <= ASSET_LIMIT or role not in self._crypt or
                (self._is_host and role == b"H")):
            return
        try:
            body, signature = data[:-64], data[-64:]
            offset = 1 if role == b"H" else 33
            public = body[1:offset]
            if role == b"G" and public == self._public:
                return
            verifier = self._verify if role == b"H" else Ed25519PublicKey.from_public_bytes(public)
            verifier.verify(signature, body)
            raw = self._crypt[role].decrypt(body[offset:offset+12], body[offset+12:], body[:offset])
            msg = json.loads(raw)
            if not isinstance(msg, dict):
                return
            with self._lock:
                if self._closed.is_set() or self._failure:
                    return
                if msg.get("kind") == "asset":
                    self._handle_asset(msg, role, public)
                    return
                self._handle_presence(msg, public if role == b"G" else b"H")
        except (InvalidSignature, InvalidTag, ValueError, TypeError, RecursionError, OverflowError):
            return

    def _handle_presence(self, msg, public):
        seq = msg.get("seq")
        if (type(seq) is not int or not 0 < seq < 2**53 or
                msg.get("challenge") != "" or msg.get("kind") not in ("state", "leave")):
            return
        player = _player(msg.get("player"))
        uid = player["id"]
        if uid == self.id or (public != b"H" and uid != _participant_id(public)):
            return
        previous = self._peers.get(uid)
        if uid in self._retired and seq <= self._retired[uid][0]:
            return
        if previous and (previous[1] != public or seq <= previous[2]):
            return
        if msg["kind"] == "leave":
            if previous:
                del self._peers[uid]
                self._retired[uid] = (seq, time.monotonic())
                event("internet_peer_left", remaining_peers=len(self._peers))
                self._notify()
            return
        if previous is None and len(self._peers) >= MAX_PLAYERS - 1:
            return
        self._peers[uid] = (player, public, seq, time.monotonic())
        if previous is None:
            event("internet_peer_joined", peers=len(self._peers))
            self._dirty = True
        if previous is None or player != previous[0]:
            self._notify()

    def _run(self):
        while not self._closed.wait(TICK):
            with self._lock:
                if self._failure:
                    return
                now = time.monotonic()
                for uid, data in list(self._peers.items()):
                    if now - data[3] > PEER_TIMEOUT:
                        event("internet_peer_timeout", elapsed_seconds=round(now - data[3], 1),
                              remaining_peers=len(self._peers) - 1)
                        del self._peers[uid]
                        self._retired[uid] = (data[2], now)
                        self._notify()
                for uid, (_, retired_at) in list(self._retired.items()):
                    if now - retired_at > PEER_TIMEOUT * 2:
                        del self._retired[uid]
                if self._dirty or now - self._last_sent > HEARTBEAT:
                    self._publish()

    def tap(self, pose, effects=0, toggles=0):
        if pose not in POSES - {"idle"}:
            return
        with self._lock:
            if self._failure or self._closed.is_set():
                return
            self._own["pose"] = pose
            self._own["effects"] = effects
            self._own["toggles"] = toggles
            self._own["count"] += 1
            self._own["afk"] = False
            self._dirty = True
            self._notify()

    def move(self, x, y):
        if not all(type(v) in (float, int) and math.isfinite(v) for v in (x, y)):
            return
        pos = [round(max(-1., min(1., v)), 3) for v in (x, y)]
        with self._lock:
            if not self._failure and not self._closed.is_set() and self._own["cursor"] != pos:
                self._own["cursor"] = pos
                self._own["afk"] = False
                self._dirty = True
                self._notify()

    def set_presence(self, speaking=None, afk=None):
        with self._lock:
            if self._failure or self._closed.is_set():
                return
            changed = False
            if speaking is not None:
                flag = bool(speaking)
                if self._own.get("speaking") != flag:
                    self._own["speaking"] = flag
                    changed = True
                if flag and self._own.get("afk"):
                    self._own["afk"] = False
                    changed = True
            if afk is not None:
                flag = False if self._own.get("speaking") else bool(afk)
                if self._own.get("afk") != flag:
                    self._own["afk"] = flag
                    changed = True
            if changed:
                self._dirty = True
                self._notify()

    def chat(self, text, bubble=None):
        text = chat_text(text)
        entry = dict(id=secrets.token_hex(16), text=text, time=time.time())
        clean_bubble = sanitize_bubble(bubble)
        if clean_bubble is not None:
            entry['bubble'] = clean_bubble
        with self._lock:
            if self._failure or self._closed.is_set():
                raise ConnectionError("Нет подключения к комнате")
            self._own['chat'] = (self._own.get('chat', []) + [entry])[-3:]
            self._dirty = True
            self._notify()

    def close(self):
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            event("internet_close", failed=self._failure is not None, peers=len(self._peers))
            if self._mqtt.is_connected() and not self._failure:
                self._publish("leave")
            self._mqtt.disconnect()
