"""Optional Discord Rich Presence client over local IPC named pipes (no OAuth required)."""
import json
import os
import struct
import sys
import threading
import time
import uuid

OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4
MAX_FRAME_BYTES = 64 * 1024


def encode_frame(opcode, payload):
    """Encode a Discord IPC binary frame (little-endian uint32 opcode + uint32 length + JSON)."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError('Discord IPC payload too large')
    return struct.pack('<II', int(opcode), len(raw)) + raw


def decode_frame(stream):
    """Decode one Discord IPC frame from a binary stream."""
    header = stream.read(8)
    if len(header) != 8:
        raise EOFError('Discord IPC closed')
    opcode, length = struct.unpack('<II', header)
    if length > MAX_FRAME_BYTES:
        raise ValueError('Discord IPC frame exceeds limit')
    body = b''
    while len(body) < length:
        chunk = stream.read(length - len(body))
        if not chunk:
            raise EOFError('Discord IPC truncated')
        body += chunk
    return opcode, json.loads(body.decode('utf-8')) if body else {}


def _valid_client_id(value):
    return isinstance(value, str) and value.isdigit() and 17 <= len(value) <= 22


class DiscordRPC:
    """Background Rich Presence updater using local discord-ipc-0..9 pipes."""

    def __init__(self):
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._enabled = False
        self._client_id = ''
        self._activity_state = None
        self._last_sent_state = None
        self._last_sent_at = 0.0
        self._started_at = int(time.time())
        self.status = 'Выключено'
        self._thread = None

    def configure(self, enabled, client_id=''):
        with self._lock:
            new_enabled = bool(enabled)
            new_id = client_id.strip() if isinstance(client_id, str) else ''
            if new_enabled != self._enabled or new_id != self._client_id:
                self._last_sent_state = None
            self._enabled = new_enabled
            self._client_id = new_id
            if not new_enabled:
                self.status = 'Выключено'
            elif not _valid_client_id(new_id):
                self.status = 'Укажите Discord Application ID'
        if new_enabled and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        self._wake.set()

    def update_activity(self, *, connected=False, count=0, max_players=20, clicks=0):
        with self._lock:
            state = (bool(connected), int(count), int(max_players), int(clicks))
            if state != self._activity_state:
                self._activity_state = state
                self._wake.set()

    def _open_pipe(self):
        if sys.platform != 'win32':
            return None
        for idx in range(10):
            path = rf'\\.\pipe\discord-ipc-{idx}'
            try:
                return open(path, 'r+b', buffering=0)
            except OSError:
                continue
        return None

    def _build_activity_payload(self, state):
        if not state:
            return None
        connected, count, max_players, clicks = state
        details = f'В комнате ({count} из {max_players})' if connected else 'Вне комнаты'
        return {
            'details': details,
            'state': f'Нажатий: {clicks}',
            'timestamps': {'start': self._started_at},
        }

    def _send_activity(self, pipe, activity):
        payload = {
            'cmd': 'SET_ACTIVITY',
            'args': {'pid': os.getpid(), 'activity': activity},
            'nonce': uuid.uuid4().hex,
        }
        pipe.write(encode_frame(OP_FRAME, payload))
        pipe.flush()
        try:
            op, _ = decode_frame(pipe)
            if op == OP_PING:
                pipe.write(encode_frame(OP_PONG, {}))
                pipe.flush()
        except (EOFError, OSError, ValueError):
            pass

    def _run(self):
        pipe = None
        connected_id = ''
        while not self._stop.is_set():
            with self._lock:
                enabled = self._enabled
                client_id = self._client_id
                activity_state = self._activity_state

            if not enabled or not _valid_client_id(client_id):
                if pipe is not None:
                    try:
                        self._send_activity(pipe, None)
                    except OSError:
                        pass
                    try:
                        pipe.close()
                    except OSError:
                        pass
                    pipe = None
                    connected_id = ''
                self.status = 'Выключено' if not enabled else 'Укажите Discord Application ID'
                self._wake.wait(1.0)
                self._wake.clear()
                continue

            if pipe is not None and connected_id != client_id:
                try:
                    pipe.close()
                except OSError:
                    pass
                pipe = None
                connected_id = ''

            if pipe is None:
                pipe = self._open_pipe()
                if pipe is None:
                    self.status = 'Discord не запущен (ожидание…)'
                    self._wake.wait(4.0)
                    self._wake.clear()
                    continue
                try:
                    pipe.write(encode_frame(OP_HANDSHAKE, {'v': 1, 'client_id': client_id}))
                    pipe.flush()
                    decode_frame(pipe)
                    connected_id = client_id
                    self._last_sent_state = None
                    self.status = 'Подключено к Discord'
                except (EOFError, OSError, ValueError):
                    try:
                        pipe.close()
                    except OSError:
                        pass
                    pipe = None
                    self.status = 'Discord не запущен (ожидание…)'
                    self._wake.wait(4.0)
                    self._wake.clear()
                    continue

            now = time.monotonic()
            if activity_state != self._last_sent_state and (now - self._last_sent_at >= 4.0 or self._last_sent_state is None):
                try:
                    self._send_activity(pipe, self._build_activity_payload(activity_state))
                    self._last_sent_state = activity_state
                    self._last_sent_at = now
                    self.status = 'Подключено к Discord'
                except (OSError, ValueError):
                    try:
                        pipe.close()
                    except OSError:
                        pass
                    pipe = None
                    connected_id = ''
                    self.status = 'Discord не запущен (ожидание…)'
            self._wake.wait(1.0)
            self._wake.clear()

        if pipe is not None:
            try:
                self._send_activity(pipe, None)
            except OSError:
                pass
            try:
                pipe.close()
            except OSError:
                pass

    def close(self):
        self._stop.set()
        with self._lock:
            self._enabled = False
        self._wake.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
