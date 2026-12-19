"""LAN/VPN room for avatar actions and model transfers."""
import hmac
import json
import queue
import secrets
import socket
import threading
import time
import uuid
from diagnostics import event, error_details


def _send(sock, data):
    sock.sendall(json.dumps(data, ensure_ascii=True).encode() + b'\n')


ASSET_LIMIT = 70 * 1024
ROOM_LIMIT = 20


def _read(reader):
    raw = reader.readline(ASSET_LIMIT + 1)
    if not raw or len(raw) > ASSET_LIMIT or not raw.endswith(b'\n'):
        raise ConnectionError("Соединение закрыто")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("Неверный формат сообщения")
    return obj


def _close(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    sock.close()


def _label(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError("Неверное имя участника или модели")
    return value.strip()


POSES = ("left", "right", "mouse2")


def chat_text(value):
    if not isinstance(value, str):
        raise ValueError("Сообщение должно быть текстом")
    raw_lines = value.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    lines = [' '.join(line.split()) for line in raw_lines]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    if len(lines) > 6:
        lines = lines[:6]
    cleaned = '\n'.join(lines)
    if not cleaned or len(cleaned) > 180 or not all(ch == '\n' or ch.isprintable() for ch in cleaned):
        raise ValueError("Введите сообщение длиной до 180 символов")
    return cleaned


def sanitize_bubble(value):
    """Validate and normalize a chat bubble style payload."""
    if not isinstance(value, dict):
        return None
    style = value.get('style')
    if style in ('cream', 'lavender', 'night'):
        return {'style': style}
    if style == 'custom':
        digest = value.get('hash')
        data = value.get('data')
        if (isinstance(digest, str) and len(digest) == 16
                and all(c in '0123456789abcdef' for c in digest)
                and isinstance(data, str) and 0 < len(data) <= 24000):
            return {'style': 'custom', 'hash': digest, 'data': data}
    if style == 'constructed':
        try:
            from bubble_render import MAX_DESIGN_JSON, sanitize_bubble_spec
            spec = sanitize_bubble_spec(value.get('spec'))
            if len(json.dumps(spec, ensure_ascii=True, separators=(',', ':'))) <= MAX_DESIGN_JSON:
                return {'style': 'constructed', 'spec': spec}
        except (ImportError, ValueError, TypeError):
            pass
    return None


def chat_messages(value):
    if not isinstance(value, list):
        return []
    result = []
    for msg in value[-3:]:
        try:
            if not isinstance(msg, dict) or not isinstance(msg.get('id'), str) or len(msg['id']) != 32:
                continue
            stamp = msg.get('time')
            if type(stamp) not in (int, float) or not 0 <= stamp < 2**53:
                continue
            entry = dict(id=msg['id'], text=chat_text(msg.get('text')), time=stamp)
            bubble = sanitize_bubble(msg.get('bubble'))
            if bubble is not None:
                entry['bubble'] = bubble
            result.append(entry)
        except ValueError:
            continue
    return result


def _cursor(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 2 or
            any(type(n) not in (int, float) or not -1 <= n <= 1 for n in value)):
        raise ValueError("Неверное положение мыши")
    return [round(float(n), 3) for n in value]


def _offer(mailbox, value):
    try:
        mailbox.get_nowait()
    except queue.Empty:
        pass
    mailbox.put_nowait(value)


class Relay:
    def __init__(self, port=0, code=None):
        if code is not None and (not isinstance(code, str) or len(code) != 8
                                 or any(c not in "0123456789ABCDEFabcdef" for c in code)):
            raise ValueError("Неверный сохранённый код комнаты")
        self.code = code.upper() if code else secrets.token_hex(4).upper()
        self._lock = threading.RLock()
        self._peers = {}
        self._connections = set()
        self._closed = False
        self._server = socket.socket()
        try:
            self._server.bind(('', port))
            self._server.listen(ROOM_LIMIT + 6)
        except OSError:
            self._server.close()
            raise
        self.port = self._server.getsockname()[1]
        event("lan_host_started")
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                sock, _ = self._server.accept()
            except OSError:
                return
            with self._lock:
                if self._closed or len(self._connections) >= ROOM_LIMIT + 6:
                    sock.close()
                    continue
                self._connections.add(sock)
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _broadcast(self):
        # A newer snapshot subsumes older ones, including their counters.
        state = {'state': [user.copy() for user, _, _, _ in self._peers.values()]}
        for _, mailbox, _, _ in self._peers.values():
            _offer(mailbox, state)

    @staticmethod
    def _write_states(sock, mailbox, assets):
        try:
            while True:
                try:
                    state = mailbox.get(timeout=.025)
                    if state is None:
                        return
                    _send(sock, state)
                except queue.Empty:
                    pass
                try:
                    asset = assets.get_nowait()
                except queue.Empty:
                    continue
                _send(sock, asset)
        except OSError:
            _close(sock)

    def _serve(self, sock):
        uid = uuid.uuid4().hex
        try:
            sock.settimeout(6)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with sock.makefile('rb') as reader:
                hello = _read(reader)
                if not hmac.compare_digest(str(hello.get('code', '')).upper().encode(), self.code.encode()):
                    raise ValueError("Неверный код комнаты")
                count = hello.get('count', 0)
                if type(count) is not int or not 0 <= count < 2**53:
                    raise ValueError('Неверный счётчик')
                user = dict(id=uid, nick=_label(hello.get('nick'), 48),
                            model=_label(hello.get('model'), 256), count=count, pose='idle',
                            cursor=[0.0, 0.0], toggles=0, speaking=False, afk=False)
                with self._lock:
                    if self._closed or len(self._peers) >= ROOM_LIMIT:
                        raise ValueError("В комнате нет свободных мест")
                    _send(sock, {'id': uid, 'chat': True})
                    mailbox = queue.Queue(maxsize=1)
                    assets = queue.Queue(maxsize=32)
                    self._peers[uid] = (user, mailbox, assets, sock)
                    threading.Thread(target=self._write_states, args=(sock, mailbox, assets), daemon=True).start()
                    self._broadcast()
                sock.settimeout(None)
                while True:
                    msg = _read(reader)
                    with self._lock:
                        if isinstance(msg.get("asset"), dict):
                            peer = self._peers.get(str(msg.get("to", "")))
                            if peer and peer[0]["id"] != uid:
                                try:
                                    peer[2].put_nowait(dict(asset=msg["asset"], source=uid))
                                except queue.Full:
                                    pass
                            continue
                        if "chat" in msg:
                            text = chat_text(msg['chat'])
                            entry = dict(id=uuid.uuid4().hex, text=text, time=time.time())
                            bubble = sanitize_bubble(msg.get('bubble'))
                            if bubble is not None:
                                entry['bubble'] = bubble
                            user['chat'] = (user.get('chat', []) + [entry])[-3:]
                        elif "move" in msg:
                            user["cursor"] = _cursor(msg["move"])
                            user["afk"] = False
                        elif isinstance(msg.get("presence"), dict):
                            pres = msg["presence"]
                            if "speaking" in pres:
                                user["speaking"] = bool(pres["speaking"])
                                if user["speaking"]:
                                    user["afk"] = False
                            if "afk" in pres:
                                user["afk"] = False if user.get("speaking") else bool(pres["afk"])
                        elif msg.get("tap") in POSES:
                            user["count"] += 1
                            user["pose"] = msg["tap"]
                            user["afk"] = False
                            mask = msg.get("effects", 0)
                            user["effects"] = mask if type(mask) is int and 0 <= mask < 2**32 else 0
                            toggles = msg.get("toggles", 0)
                            user["toggles"] = toggles if type(toggles) is int and 0 <= toggles < 2**32 else 0
                        else:
                            raise ValueError("Неизвестное движение")
                        self._broadcast()
        except (ValueError, OSError, RecursionError) as exc:
            event("lan_host_peer_disconnected", joined=uid in self._peers, **error_details(exc))
            with self._lock:
                if uid not in self._peers:
                    try:
                        _send(sock, {'error': str(exc)})
                    except OSError:
                        pass
        finally:
            _close(sock)
            with self._lock:
                self._connections.discard(sock)
                peer = self._peers.pop(uid, None)
                if peer:
                    mailbox = peer[1]
                    try:
                        mailbox.get_nowait()
                    except queue.Empty:
                        pass
                    mailbox.put_nowait(None)
                    if not self._closed:
                        self._broadcast()

    def close(self):
        self._closed = True
        event("lan_host_closed", peers=len(self._peers))
        _close(self._server)
        # Release pending writes before acquiring the state lock.
        for sock in self._connections.copy():
            _close(sock)


class Client:
    def __init__(self, host, port, code, nick, model, count=0):
        self.events = queue.Queue(maxsize=1)
        self._event_lock = threading.Lock()
        self.assets = queue.Queue(maxsize=32)
        self._closed = False
        self._outgoing = queue.Queue(maxsize=1024)
        event("lan_connect_start")
        try:
            self._sock = socket.create_connection((host, port), timeout=5)
        except OSError as exc:
            event("lan_connect_error", **error_details(exc))
            raise
        self._reader = self._sock.makefile('rb')
        try:
            self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            _send(self._sock, dict(code=code, nick=nick, model=model, count=count))
            hello = _read(self._reader)
            if 'id' not in hello:
                raise ValueError(hello.get('error', 'Сервер отклонил подключение'))
            self.id = hello['id']
            self.chat_supported = hello.get('chat') is True
            self._sock.settimeout(None)
        except Exception as exc:
            event("lan_handshake_error", **error_details(exc))
            self._reader.close()
            self._sock.close()
            raise
        threading.Thread(target=self._receive, daemon=True).start()
        threading.Thread(target=self._write_taps, daemon=True).start()
        event("lan_connect_ready")

    def _receive(self):
        try:
            with self._reader as reader:
                while True:
                    msg = _read(reader)
                    if isinstance(msg.get("asset"), dict) and isinstance(msg.get("source"), str):
                        try:
                            self.assets.put_nowait((msg["source"], msg["asset"]))
                        except queue.Full:
                            pass
                        continue
                    state = msg.get('state')
                    if not isinstance(state, list) or len(state) > ROOM_LIMIT:
                        raise ValueError("Неверное состояние комнаты")
                    for player in state:
                        if not isinstance(player, dict) or type(player.get('count')) is not int or player['count'] < 0:
                            raise ValueError("Неверный счётчик")
                        for key, limit in [('id', 48), ('nick', 48), ('model', 256)]:
                            _label(player.get(key), limit)
                        if 'cursor' in player:
                            player['cursor'] = _cursor(player['cursor'])
                        player['speaking'] = bool(player.get('speaking', False))
                        player['afk'] = bool(player.get('afk', False))
                        player['chat'] = chat_messages(player.get('chat'))
                        if player.get('pose') not in ('idle', *POSES):
                            raise ValueError("Неизвестное движение")
                    with self._event_lock:
                        if not self._closed:
                            _offer(self.events, ('state', state))
        except (OSError, ValueError, RecursionError) as exc:
            if not self._closed:
                event("lan_receive_error", **error_details(exc))
            with self._event_lock:
                if not self._closed:
                    _offer(self.events, ('error', str(exc)))
        finally:
            self.close()

    def tap(self, pose, effects=0, toggles=0):
        if pose not in POSES:
            raise ValueError("Неизвестное движение")
        if not self._closed:
            try:
                self._outgoing.put_nowait({'tap': pose, 'effects': effects, 'toggles': toggles})
            except queue.Full:
                event("lan_send_queue_full", pending=self._outgoing.qsize())
                with self._event_lock:
                    _offer(self.events, ('error', 'Сервер не успевает принимать нажатия'))
                    self.close()

    def move(self, x, y):
        if not self._closed:
            try:
                self._outgoing.put_nowait({"move": _cursor((x, y))})
            except queue.Full:
                pass

    def set_presence(self, speaking=None, afk=None):
        if self._closed:
            return
        payload = {}
        if speaking is not None:
            payload["speaking"] = bool(speaking)
        if afk is not None:
            payload["afk"] = bool(afk)
        if payload:
            try:
                self._outgoing.put_nowait({"presence": payload})
            except queue.Full:
                pass

    def chat(self, text, bubble=None):
        text = chat_text(text)
        if self._closed:
            raise ConnectionError("Нет подключения к комнате")
        if not self.chat_supported:
            raise ValueError('Хозяину локальной комнаты нужно обновить BongoParty для чата')
        payload = {'chat': text}
        clean_bubble = sanitize_bubble(bubble)
        if clean_bubble is not None:
            payload['bubble'] = clean_bubble
        self._outgoing.put_nowait(payload)

    def send_asset(self, target, frame):
        if not self._closed:
            try:
                self._outgoing.put_nowait(dict(to=target, asset=frame))
            except queue.Full:
                pass

    def _write_taps(self):
        try:
            while not self._closed:
                message = self._outgoing.get()
                if message is None:
                    break
                _send(self._sock, message)
        except OSError as exc:
            if not self._closed:
                event("lan_send_error", **error_details(exc))
            # The receive thread reports loss of the same socket.
            _close(self._sock)

    def close(self):
        self._closed = True
        _close(self._sock)
        try:
            self._outgoing.put_nowait(None)
        except queue.Full:
            pass
