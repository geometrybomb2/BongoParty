"""Six-player rooms using an encrypted channel on a public MQTT broker."""
import base64
import hashlib
import hmac
import json
import math
import queue
import re
import secrets
import socket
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

BROKER = "157.228.135.199"
PORT = 1883
BROKERS = (
    {
        "id": "bongo",
        "name": "BongoParty RU (основной, Москва)",
        "host": "157.228.135.199",
        "port": 1883,
        "tls": False,
        "username": "bongoparty",
        "password": "bp-public-2026",
        "chunk": 48 * 1024,
        "keepalive": 20,
    },
    {
        "id": "elxmqtt",
        "name": "ELX-MQTT (резерв 1, РФ)",
        "host": "demo.elxmqtt.ru",
        "port": 8883,
        "tls": True,
        "username": "demo",
        "password": "demo1234",
        "chunk": 48 * 1024,
        "keepalive": 20,
    },
    {
        "id": "emqx",
        "name": "EMQX Public (резерв 2)",
        "host": "broker.emqx.io",
        "port": 8883,
        "tls": True,
        "username": None,
        "password": None,
        "chunk": 2400,
        "keepalive": 10,
    },
    {
        "id": "hivemq",
        "name": "HiveMQ Public (резерв 3)",
        "host": "broker.hivemq.com",
        "port": 8883,
        "tls": True,
        "username": None,
        "password": None,
        "chunk": 2400,
        "keepalive": 10,
    },
)
BROKERS_BY_ID = {spec["id"]: spec for spec in BROKERS}
DEFAULT_BROKER = "auto"
DEFAULT_CUSTOM_BROKER = {"host": "", "port": 1883, "tls": False, "username": "", "password": ""}


def normalize_custom_broker(raw):
    if not isinstance(raw, dict):
        return dict(DEFAULT_CUSTOM_BROKER)
    host = raw.get("host", "")
    if not isinstance(host, str):
        host = ""
    host = host.strip()[:128]
    if any(ch.isspace() or ord(ch) < 32 for ch in host):
        host = ""
    tls = raw.get("tls") is True
    default_port = 8883 if tls else 1883
    try:
        port = int(raw.get("port", default_port))
        if not 1 <= port <= 65535:
            port = default_port
    except (TypeError, ValueError):
        port = default_port
    username = raw.get("username", "")
    username = username.strip()[:64] if isinstance(username, str) else ""
    password = raw.get("password", "")
    password = password[:128] if isinstance(password, str) else ""
    return {
        "host": host,
        "port": port,
        "tls": tls,
        "username": username,
        "password": password,
    }


def normalize_broker(value):
    return value if isinstance(value, str) and (value in ("auto", "custom") or value in BROKERS_BY_ID) else DEFAULT_BROKER


def broker_options():
    return [
        {"id": "auto", "name": "Авто (с резервами)", "host": ""},
        *(
            {"id": spec["id"], "name": spec["name"], "host": f"{spec['host']}:{spec['port']}"}
            for spec in BROKERS
        ),
        {"id": "custom", "name": "Свой MQTT-сервер", "host": ""},
    ]


def build_broker_spec(broker_id, custom=None):
    if broker_id in BROKERS_BY_ID:
        return BROKERS_BY_ID[broker_id]
    if broker_id == "custom":
        cfg = normalize_custom_broker(custom)
        if not cfg["host"]:
            raise ValueError("Укажите адрес своего MQTT-сервера в Настройках.")
        return {
            "id": "custom",
            "name": f"Свой ({cfg['host']}:{cfg['port']})",
            "host": cfg["host"],
            "port": cfg["port"],
            "tls": cfg["tls"],
            "username": cfg["username"] or None,
            "password": cfg["password"] or None,
            "chunk": 48 * 1024,
            "keepalive": 20,
        }
    raise ValueError("Неизвестный сервер интернет-комнат")


def probe_brokers(timeout=3.0, custom=None):
    specs = list(BROKERS)
    custom_cfg = normalize_custom_broker(custom)
    if custom_cfg["host"]:
        specs.append(build_broker_spec("custom", custom_cfg))
    results = {}
    lock = threading.Lock()

    def check(spec):
        started = time.monotonic()
        ok = False
        ms = None
        try:
            sock = socket.create_connection((spec["host"], spec["port"]), timeout=timeout)
            try:
                if spec.get("tls", True):
                    ctx = broker_tls_context()
                    with ctx.wrap_socket(sock, server_hostname=spec["host"]):
                        ok = True
                        ms = round((time.monotonic() - started) * 1000)
                else:
                    sock.close()
                    ok = True
                    ms = round((time.monotonic() - started) * 1000)
            except BaseException:
                sock.close()
                raise
        except OSError:
            ok = False
            ms = None
        with lock:
            results[spec["id"]] = {
                "ok": ok,
                "ms": ms,
                "name": spec["name"],
                "host": f"{spec['host']}:{spec['port']}",
            }

    threads = [threading.Thread(target=check, args=(spec,), daemon=True) for spec in specs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=timeout + 1.0)
    return {spec["id"]: results[spec["id"]] for spec in specs if spec["id"] in results}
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


def _format_token(prefix, broker_id, raw):
    encoded = _encode(raw)
    if broker_id == "elxmqtt":
        return prefix + encoded
    if broker_id != "custom" and broker_id not in BROKERS_BY_ID:
        raise ValueError("Неизвестный сервер интернет-комнат")
    return f"{prefix}{broker_id}-{encoded}"


def _parse_token(value, prefix):
    if not isinstance(value, str):
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    match = re.fullmatch(re.escape(prefix) + r"(?:([a-z0-9]+)-)?([A-Za-z0-9_-]{86})", value)
    if not match:
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    broker_id = match.group(1) or "elxmqtt"
    if broker_id != "custom" and broker_id not in BROKERS_BY_ID:
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    encoded = match.group(2)
    raw = base64.urlsafe_b64decode(encoded + "==")
    if _encode(raw) != encoded:
        raise ValueError("Неверное интернет-приглашение или сохранение комнаты")
    return raw[:32], raw[32:], broker_id


def _token(value, prefix):
    secret, key, _ = _parse_token(value, prefix)
    return secret, key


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
    def __init__(self, nick, model, invite=None, *, host_credentials=None, count=0, broker=DEFAULT_BROKER, custom_broker=None):
        self._is_host = invite is None
        self._custom_broker = normalize_custom_broker(custom_broker)
        self.host_credentials = None
        if self._is_host:
            if host_credentials is None:
                secret, self._signer = secrets.token_bytes(32), Ed25519PrivateKey.generate()
                choice = normalize_broker(broker)
                candidates = [spec["id"] for spec in BROKERS] if choice == "auto" else [choice]
            else:
                secret, private, cred_broker = _parse_token(host_credentials, "BPH2-")
                self._signer = Ed25519PrivateKey.from_private_bytes(private)
                candidates = [cred_broker]
            public = self._signer.public_key().public_bytes_raw()
        else:
            if host_credentials is not None:
                raise ValueError("Сохранение хоста доступно только создателю комнаты")
            secret, public, invite_broker = _parse_token(invite, "BP2-")
            self._signer = Ed25519PrivateKey.generate()
            candidates = [invite_broker]
        specs = [build_broker_spec(bid, self._custom_broker) for bid in candidates]
        self._public = self._signer.public_key().public_bytes_raw()
        # The host ID is unique to this run; the invitation remains stable.
        self.id = secrets.token_hex(16) if self._is_host else _participant_id(self._public)
        self._own = dict(id=self.id, nick=_label(nick, 48), model=_label(model, 256),
                         count=count, pose="idle", cursor=[0., 0.], speaking=False, afk=False)
        self._spec = specs[0]
        self.broker_id = self._spec["id"]
        self.broker_name = self._spec["name"]
        self.asset_chunk = self._spec["chunk"]
        self.invite = _format_token("BP2-", self.broker_id, secret + public)
        if self._is_host:
            self.host_credentials = _format_token("BPH2-", self.broker_id, secret + self._signer.private_bytes_raw())
        self._verify = Ed25519PublicKey.from_public_bytes(public)
        self._topic = "bongoparty/v3/" + _key(secret, b"topic").hex()
        self._crypt = {role: AESGCM(_key(secret, role)) for role in (b"H", b"G")}
        self._role = b"H" if self._is_host else b"G"
        self._lock = threading.RLock()
        self._closed = threading.Event()
        self._ready = threading.Event()
        self._failure = None
        self._connected_once = False
        self._reconnecting = False
        self._disconnected_at = None
        self._next_reconnect = 0.0
        self._challenge = ""
        self._peers = {}
        self._retired = {}
        self._next_seq = 0
        self._last_sent = 0.
        self._dirty = True
        self.events = queue.Queue(maxsize=3)
        self.assets = queue.Queue(maxsize=32)
        self._mqtt = None
        self._active_mqtt = None
        connect_timeout = 3 if len(specs) > 1 else 5
        ready_timeout = 4 if len(specs) > 1 else 7
        last_error = None
        try:
            for spec in specs:
                event("internet_connect_start", host=self._is_host, broker=spec["id"])
                try:
                    client = self._connect_mqtt(spec, connect_timeout, ready_timeout)
                    self._mqtt = client
                    self._spec = spec
                    self._connected_once = True
                    self.broker_id = spec["id"]
                    self.broker_name = spec["name"]
                    self.asset_chunk = spec["chunk"]
                    self.invite = _format_token("BP2-", spec["id"], secret + public)
                    if self._is_host:
                        self.host_credentials = _format_token("BPH2-", spec["id"], secret + self._signer.private_bytes_raw())
                    threading.Thread(target=self._run, daemon=True).start()
                    self._notify()
                    event("internet_connect_ready", host=self._is_host, broker=spec["id"])
                    return
                except BaseException as error:
                    last_error = error
                    event("internet_connect_error", broker=spec["id"], **error_details(error))
                    if not isinstance(error, (OSError, ConnectionError, TimeoutError)):
                        raise
            if len(specs) == 1:
                message = f"Сервер {specs[0]['name']} не ответил. Выберите другой сервер в Настройках."
            else:
                message = "Ни один сервер интернет-комнат не ответил. Проверьте подключение или используйте LAN."
            raise ConnectionError(message) from last_error
        except BaseException:
            self.close()
            raise

    def _connect_mqtt(self, spec, connect_timeout, ready_timeout):
        self._ready.clear()
        with self._lock:
            self._failure = None
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bp-" + self.id,
                             clean_session=True, reconnect_on_failure=False)
        if spec.get("username"):
            client.username_pw_set(spec["username"], spec["password"])
        if spec.get("tls", True):
            client.tls_set_context(broker_tls_context())
        client.connect_timeout = connect_timeout
        client.on_connect = self._on_connect
        client.on_subscribe = self._on_subscribe
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        self._active_mqtt = client
        try:
            client.connect(spec["host"], spec["port"], keepalive=spec.get("keepalive", 20))
            client.loop_start()
            if not self._ready.wait(ready_timeout) or self._failure:
                raise ConnectionError(self._failure or "Сервер интернет-комнат не ответил")
            return client
        except BaseException:
            if self._active_mqtt is client:
                self._active_mqtt = None
            try:
                client.disconnect()
            except OSError:
                pass
            try:
                client.loop_stop()
            except Exception:
                pass
            raise

    def _reconnect_once(self):
        with self._lock:
            if self._closed.is_set() or self._failure:
                return False
            old_client = self._mqtt
            self._mqtt = None
            spec = self._spec
        if old_client is not None:
            try:
                old_client.disconnect()
            except OSError:
                pass
            try:
                old_client.loop_stop()
            except Exception:
                pass
        try:
            new_client = self._connect_mqtt(spec, connect_timeout=4, ready_timeout=5)
        except (OSError, ConnectionError, TimeoutError):
            return False
        with self._lock:
            if self._closed.is_set():
                stale = new_client
            else:
                self._mqtt = new_client
                self._reconnecting = False
                self._disconnected_at = None
                self._dirty = True
                stale = None
                event("mqtt_reconnected", broker=self.broker_id)
        if stale is not None:
            try:
                stale.disconnect()
            except OSError:
                pass
            stale.loop_stop()
            return False
        return True

    def _on_connect(self, client, userdata, flags, reason, properties):
        if client is not self._active_mqtt:
            return
        event("mqtt_connect", reason_code=getattr(reason, "value", None), rejected=reason.is_failure)
        if reason.is_failure:
            self._fail("Сервер интернет-комнат отклонил подключение")
        else:
            client.subscribe(self._topic, qos=0)

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        if client is not self._active_mqtt:
            return
        event("mqtt_subscribe", reason_codes=[getattr(reason, "value", None) for reason in reasons])
        if any(reason.is_failure for reason in reasons):
            self._fail("Не удалось открыть интернет-комнату")
        self._ready.set()

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        if client is not self._active_mqtt:
            return
        event("mqtt_disconnect", reason_code=getattr(reason, "value", None), reason_name=str(reason)[:100],
              from_server=getattr(flags, "is_disconnect_packet_from_server", None),
              intentional=self._closed.is_set())
        if self._closed.is_set():
            return
        if not self._connected_once:
            self._fail("Связь с сервером интернет-комнат прервалась")
            return
        with self._lock:
            if not self._reconnecting:
                self._reconnecting = True
                self._disconnected_at = time.monotonic()
                self._next_reconnect = self._disconnected_at + 0.4
                event("mqtt_reconnecting", broker=self.broker_id)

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

    def _publish(self, kind="state", client=None):
        self._next_seq += 1
        self._publish_message(dict(kind=kind, seq=self._next_seq, player=self._own, challenge=""), client=client)
        self._last_sent = time.monotonic()
        self._dirty = False

    def _publish_message(self, msg, client=None):
        target = client or self._mqtt
        if target is None:
            return
        raw = json.dumps(msg, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        role = self._role
        nonce = secrets.token_bytes(12)
        signer = b"" if self._is_host else self._public
        body = role + signer + nonce + self._crypt[role].encrypt(nonce, raw, role + signer)
        target.publish(self._topic, body + self._signer.sign(body), qos=0, retain=False)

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
        if client is not self._active_mqtt:
            return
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
            should_reconnect = False
            timed_out = False
            with self._lock:
                if self._failure:
                    return
                now = time.monotonic()
                if self._reconnecting:
                    if self._disconnected_at is not None and now - self._disconnected_at > 25.0:
                        timed_out = True
                    elif now >= self._next_reconnect:
                        should_reconnect = True
                else:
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
            if timed_out:
                self._fail("Связь с сервером интернет-комнат прервалась")
                return
            if should_reconnect:
                if not self._reconnect_once():
                    with self._lock:
                        if self._reconnecting and not self._closed.is_set():
                            self._next_reconnect = time.monotonic() + 1.5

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
            if self.asset_chunk < 48 * 1024:
                encoded_bubble = json.dumps(clean_bubble, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                if len(encoded_bubble) > 2200:
                    clean_bubble = {'style': 'night'}
            entry['bubble'] = clean_bubble
        with self._lock:
            if self._failure or self._closed.is_set():
                raise ConnectionError("Нет подключения к комнате")
            self._own['chat'] = (self._own.get('chat', []) + [entry])[-3:]
            self._dirty = True
            self._notify()

    def close(self):
        mqtt_client = None
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            event("internet_close", failed=self._failure is not None, peers=len(self._peers))
            mqtt_client = self._mqtt
            self._mqtt = None
            if mqtt_client is not None and mqtt_client.is_connected() and not self._failure:
                self._publish("leave", client=mqtt_client)
        if mqtt_client is not None:
            try:
                mqtt_client.disconnect()
            except OSError:
                pass
            mqtt_client.loop_stop()
