"""Lightweight Windows microphone level monitor and voice activity gate (winmm.dll)."""
import array
import ctypes as C
from ctypes import wintypes as W
import math
import sys
import threading
import time

SAMPLE_RATE = 16000
CHANNELS = 1
BITS_PER_SAMPLE = 16
CHUNK_SAMPLES = 320  # 20 ms at 16 kHz
CHUNK_BYTES = CHUNK_SAMPLES * (BITS_PER_SAMPLE // 8)
NUM_BUFFERS = 4
WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001
WAIT_OBJECT_0 = 0x00000000


def rms_level(pcm16_bytes):
    """Return normalized RMS amplitude (0.0..1.0) for signed 16-bit mono PCM bytes."""
    if not pcm16_bytes or len(pcm16_bytes) < 2:
        return 0.0
    usable = len(pcm16_bytes) - (len(pcm16_bytes) % 2)
    samples = array.array('h')
    samples.frombytes(pcm16_bytes[:usable])
    if not samples:
        return 0.0
    mean_sq = sum(s * s for s in samples) / len(samples)
    return min(1.0, math.sqrt(mean_sq) / 32768.0)


def rms_to_meter(rms):
    """Map raw RMS (0.0..1.0) to a perceptual UI meter value (0..100)."""
    return max(0, min(100, round(math.sqrt(max(0.0, rms)) * 140)))


class VoiceGate:
    """Threshold gate with release hold to prevent rapid mouth chatter."""

    def __init__(self, threshold=0.18, hold_seconds=0.18):
        self.threshold = float(threshold)
        self.hold_seconds = float(hold_seconds)
        self.last_above = -1e9
        self.speaking = False

    def update(self, level, now, muted=False):
        if muted:
            self.speaking = False
            self.last_above = -1e9
            return False
        if level >= self.threshold:
            self.last_above = now
            self.speaking = True
            return True
        if self.speaking and (now - self.last_above) < self.hold_seconds:
            return True
        self.speaking = False
        return False


class _WAVEFORMATEX(C.Structure):
    _fields_ = [
        ('wFormatTag', W.WORD),
        ('nChannels', W.WORD),
        ('nSamplesPerSec', W.DWORD),
        ('nAvgBytesPerSec', W.DWORD),
        ('nBlockAlign', W.WORD),
        ('wBitsPerSample', W.WORD),
        ('cbSize', W.WORD),
    ]


class _WAVEHDR(C.Structure):
    _fields_ = [
        ('lpData', C.c_void_p),
        ('dwBufferLength', W.DWORD),
        ('dwBytesRecorded', W.DWORD),
        ('dwUser', C.c_size_t),
        ('dwFlags', W.DWORD),
        ('dwLoops', W.DWORD),
        ('lpNext', C.c_void_p),
        ('reserved', C.c_size_t),
    ]


class _WAVEINCAPSW(C.Structure):
    _fields_ = [
        ('wMid', W.WORD),
        ('wPid', W.WORD),
        ('vDriverVersion', W.DWORD),
        ('szPname', W.WCHAR * 32),
        ('dwFormats', W.DWORD),
        ('wChannels', W.WORD),
        ('wReserved1', W.WORD),
    ]


def list_input_devices():
    """List available microphone input devices (Windows winmm)."""
    devices = [{'id': -1, 'name': 'По умолчанию'}]
    if sys.platform != 'win32':
        return devices
    try:
        winmm = C.windll.winmm
        winmm.waveInGetNumDevs.restype = W.UINT
        winmm.waveInGetDevCapsW.argtypes = [C.c_size_t, C.POINTER(_WAVEINCAPSW), W.UINT]
        winmm.waveInGetDevCapsW.restype = W.UINT
        count = winmm.waveInGetNumDevs()
        for idx in range(count):
            caps = _WAVEINCAPSW()
            if winmm.waveInGetDevCapsW(idx, C.byref(caps), C.sizeof(caps)) == 0:
                name = caps.szPname.strip() or f'Микрофон {idx + 1}'
                devices.append({'id': idx, 'name': name})
    except OSError:
        pass
    return devices


class VoiceMonitor:
    """Background microphone monitor using Windows winmm waveIn."""

    def __init__(self):
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._enabled = False
        self._device_id = -1
        self._threshold = 18
        self._muted = False
        self._restart = False
        self.level = 0
        self.speaking = False
        self.error = ''
        self._thread = None

    def configure(self, *, enabled=False, device_id=-1, threshold=18, muted=False):
        with self._lock:
            new_enabled = bool(enabled)
            new_device = int(device_id) if isinstance(device_id, (int, float)) else -1
            new_threshold = max(1, min(100, int(threshold)))
            new_muted = bool(muted)
            if new_device != self._device_id or new_enabled != self._enabled:
                self._restart = True
            self._enabled = new_enabled
            self._device_id = new_device
            self._threshold = new_threshold
            self._muted = new_muted
            if not new_enabled:
                self.level = 0
                self.speaking = False
                self.error = ''
            if new_muted:
                self.speaking = False
        if new_enabled and (self._thread is None or not self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        self._wake.set()

    def set_muted(self, muted):
        with self._lock:
            flag = bool(muted)
            self._muted = flag
            if flag:
                self.speaking = False

    def _run(self):
        if sys.platform != 'win32':
            self.error = 'Захват микрофона доступен только в Windows.'
            return
        winmm = C.windll.winmm
        kernel32 = C.windll.kernel32
        winmm.waveInOpen.argtypes = [C.POINTER(W.HANDLE), W.UINT, C.POINTER(_WAVEFORMATEX), C.c_size_t, C.c_size_t, W.DWORD]
        winmm.waveInOpen.restype = W.UINT
        winmm.waveInPrepareHeader.argtypes = [W.HANDLE, C.POINTER(_WAVEHDR), W.UINT]
        winmm.waveInUnprepareHeader.argtypes = [W.HANDLE, C.POINTER(_WAVEHDR), W.UINT]
        winmm.waveInAddBuffer.argtypes = [W.HANDLE, C.POINTER(_WAVEHDR), W.UINT]
        winmm.waveInStart.argtypes = [W.HANDLE]
        winmm.waveInReset.argtypes = [W.HANDLE]
        winmm.waveInClose.argtypes = [W.HANDLE]
        kernel32.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
        kernel32.CreateEventW.restype = W.HANDLE
        kernel32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
        kernel32.WaitForSingleObject.restype = W.DWORD
        kernel32.CloseHandle.argtypes = [W.HANDLE]

        gate = VoiceGate(threshold=18, hold_seconds=0.18)

        while not self._stop.is_set():
            with self._lock:
                enabled = self._enabled
                device_id = self._device_id
                self._restart = False
            if not enabled:
                self.level = 0
                self.speaking = False
                self._wake.wait(0.25)
                self._wake.clear()
                continue

            event = kernel32.CreateEventW(None, False, False, None)
            if not event:
                self.error = 'Не удалось создать событие аудио.'
                self._wake.wait(1.0)
                self._wake.clear()
                continue

            hwave = W.HANDLE()
            fmt = _WAVEFORMATEX(
                wFormatTag=WAVE_FORMAT_PCM,
                nChannels=CHANNELS,
                nSamplesPerSec=SAMPLE_RATE,
                nAvgBytesPerSec=SAMPLE_RATE * CHANNELS * (BITS_PER_SAMPLE // 8),
                nBlockAlign=CHANNELS * (BITS_PER_SAMPLE // 8),
                wBitsPerSample=BITS_PER_SAMPLE,
                cbSize=0,
            )
            dev = WAVE_MAPPER if device_id < 0 else device_id
            opened = False
            buffers = []
            headers = []
            prepared = []
            try:
                rc = winmm.waveInOpen(C.byref(hwave), dev, C.byref(fmt), C.cast(event, C.c_void_p).value or 0, 0, CALLBACK_EVENT)
                if rc != 0:
                    self.error = f'Не удалось открыть микрофон (код {rc}).'
                    self.level = 0
                    self.speaking = False
                    self._wake.wait(1.5)
                    self._wake.clear()
                    continue
                opened = True
                self.error = ''

                for _ in range(NUM_BUFFERS):
                    buf = C.create_string_buffer(CHUNK_BYTES)
                    hdr = _WAVEHDR(lpData=C.cast(buf, C.c_void_p).value, dwBufferLength=CHUNK_BYTES)
                    buffers.append(buf)
                    headers.append(hdr)
                    if winmm.waveInPrepareHeader(hwave, C.byref(hdr), C.sizeof(hdr)) == 0:
                        prepared.append(hdr)
                        winmm.waveInAddBuffer(hwave, C.byref(hdr), C.sizeof(hdr))
                winmm.waveInStart(hwave)

                while not self._stop.is_set():
                    with self._lock:
                        if not self._enabled or self._restart:
                            break
                        threshold = self._threshold
                        muted = self._muted
                    gate.threshold = float(threshold)
                    kernel32.WaitForSingleObject(event, 100)
                    now = time.monotonic()
                    saw_audio = False
                    max_meter = 0
                    for hdr, buf in zip(headers, buffers):
                        if hdr.dwFlags & WHDR_DONE:
                            recorded = int(hdr.dwBytesRecorded)
                            if recorded > 0:
                                raw = buf.raw[:recorded]
                                meter = rms_to_meter(rms_level(raw))
                                if meter > max_meter:
                                    max_meter = meter
                                saw_audio = True
                            hdr.dwBytesRecorded = 0
                            winmm.waveInAddBuffer(hwave, C.byref(hdr), C.sizeof(hdr))
                    if saw_audio:
                        self.level = 0 if muted else max_meter
                        self.speaking = gate.update(max_meter, now, muted=muted)
                    elif muted:
                        self.level = 0
                        self.speaking = False
                    else:
                        self.speaking = gate.update(0, now, muted=False)
            except OSError as exc:
                self.error = str(exc) or 'Ошибка захвата микрофона.'
                self.level = 0
                self.speaking = False
            finally:
                if opened:
                    try:
                        winmm.waveInReset(hwave)
                    except OSError:
                        pass
                    for hdr in prepared:
                        try:
                            winmm.waveInUnprepareHeader(hwave, C.byref(hdr), C.sizeof(hdr))
                        except OSError:
                            pass
                    try:
                        winmm.waveInClose(hwave)
                    except OSError:
                        pass
                kernel32.CloseHandle(event)

    def close(self):
        self._stop.set()
        with self._lock:
            self._enabled = False
            self.level = 0
            self.speaking = False
        self._wake.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
