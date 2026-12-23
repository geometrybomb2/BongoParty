"""Loopback-only desktop window for the room and layer editor."""
import base64
import ctypes as C
from ctypes import wintypes as W
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

WEB = Path(__file__).with_name("web")
DATA = Path(os.environ["LOCALAPPDATA"]) / "BongoCatParty"
MAX_BODY = 90 * 1024 * 1024
MAX_SYNCED_BUBBLE_B64 = 24000
MAX_SAVED_BUBBLES = 24
BUBBLE_STYLES = {'cream': '#6f4a35', 'lavender': '#5b3e78', 'night': '#f3efff', 'custom': '#654d42', 'constructed': '#f3efff'}
_bubble_payload_cache = None


def bubble_style():
    try:
        value = json.loads((DATA / 'bubble-style.json').read_text('utf-8')).get('style')
    except (OSError, ValueError, AttributeError):
        value = 'custom' if (DATA / 'bubble.png').is_file() else 'cream'
    return value if isinstance(value, str) and value in BUBBLE_STYLES else 'cream'


def set_bubble_style(value):
    if not isinstance(value, str) or value not in BUBBLE_STYLES:
        raise ValueError('Выберите доступный стиль пузырька')
    if value == 'custom' and not (DATA / 'bubble.png').is_file():
        raise ValueError('Выберите доступный стиль пузырька')
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'bubble-style.json').write_text(json.dumps({'style': value}), 'utf-8')


def bubble_design():
    from bubble_render import DEFAULT_BUBBLE_SPEC, sanitize_bubble_spec
    path = DATA / 'bubble-design.json'
    if path.is_file():
        try:
            raw = json.loads(path.read_text('utf-8'))
            return sanitize_bubble_spec(raw)
        except (OSError, ValueError, TypeError):
            pass
    return json.loads(json.dumps(DEFAULT_BUBBLE_SPEC))


def _write_saved_bubbles(lib):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATA / 'bubble-designs.tmp'
    tmp.write_text(json.dumps(lib, ensure_ascii=True), 'utf-8')
    tmp.replace(DATA / 'bubble-designs.json')


def saved_bubbles():
    from bubble_render import sanitize_bubble_spec
    path = DATA / 'bubble-designs.json'
    if path.is_file():
        try:
            raw = json.loads(path.read_text('utf-8'))
            items = []
            if isinstance(raw, dict) and isinstance(raw.get('items'), list):
                for idx, entry in enumerate(raw['items'][:MAX_SAVED_BUBBLES]):
                    if not isinstance(entry, dict):
                        continue
                    bid = entry.get('id')
                    bname = entry.get('name')
                    try:
                        spec = sanitize_bubble_spec(entry.get('spec'))
                    except (ValueError, TypeError):
                        continue
                    items.append({
                        'id': bid[:24] if isinstance(bid, str) and bid else f'b_{idx + 1}',
                        'name': bname.strip()[:32] if isinstance(bname, str) and bname.strip() else f'Свой {len(items) + 1}',
                        'spec': spec,
                    })
            active_id = raw.get('activeId') if isinstance(raw, dict) else None
            if active_id not in {item['id'] for item in items}:
                active_id = None
            return {'activeId': active_id, 'items': items}
        except (OSError, ValueError, TypeError):
            pass
    legacy = DATA / 'bubble-design.json'
    if legacy.is_file():
        try:
            spec = sanitize_bubble_spec(json.loads(legacy.read_text('utf-8')))
            active = 'b_initial' if bubble_style() == 'constructed' else None
            return {'activeId': active, 'items': [{'id': 'b_initial', 'name': 'Свой', 'spec': spec}]}
        except (OSError, ValueError, TypeError):
            pass
    return {'activeId': None, 'items': []}


def save_bubble_design(raw, *, name=None, bubble_id=None, save_to_library=True):
    global _bubble_payload_cache
    from bubble_render import sanitize_bubble_spec
    spec = sanitize_bubble_spec(raw, compact_images=True)
    lib = saved_bubbles()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'bubble-design.json').write_text(json.dumps(spec, ensure_ascii=True), 'utf-8')
    _bubble_payload_cache = None
    set_bubble_style('constructed')

    items = lib['items']
    if save_to_library:
        clean_name = name.strip()[:32] if isinstance(name, str) and name.strip() else ''
        target = next((item for item in items if item['id'] == bubble_id), None) if isinstance(bubble_id, str) else None
        if target is not None:
            target['spec'] = spec
            if clean_name:
                target['name'] = clean_name
            lib['activeId'] = target['id']
        else:
            if len(items) >= MAX_SAVED_BUBBLES:
                raise ValueError(f'Можно сохранить не более {MAX_SAVED_BUBBLES} пузырьков.')
            new_id = 'b_' + secrets.token_hex(4)
            items.append({'id': new_id, 'name': clean_name or f'Свой {len(items) + 1}', 'spec': spec})
            lib['activeId'] = new_id
    else:
        lib['activeId'] = None
    _write_saved_bubbles(lib)
    return spec


def select_saved_bubble(bubble_id):
    global _bubble_payload_cache
    lib = saved_bubbles()
    item = next((entry for entry in lib['items'] if entry['id'] == bubble_id), None)
    if item is None:
        raise ValueError('Пузырёк не найден.')
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'bubble-design.json').write_text(json.dumps(item['spec'], ensure_ascii=True), 'utf-8')
    _bubble_payload_cache = None
    set_bubble_style('constructed')
    lib['activeId'] = item['id']
    _write_saved_bubbles(lib)
    return item


def delete_saved_bubble(bubble_id):
    global _bubble_payload_cache
    from bubble_render import DEFAULT_BUBBLE_SPEC
    lib = saved_bubbles()
    remaining = [entry for entry in lib['items'] if entry['id'] != bubble_id]
    if len(remaining) == len(lib['items']):
        raise ValueError('Пузырёк не найден.')
    lib['items'] = remaining
    if lib['activeId'] == bubble_id:
        if remaining:
            lib['activeId'] = remaining[0]['id']
            (DATA / 'bubble-design.json').write_text(json.dumps(remaining[0]['spec'], ensure_ascii=True), 'utf-8')
        else:
            lib['activeId'] = None
            (DATA / 'bubble-design.json').write_text(json.dumps(DEFAULT_BUBBLE_SPEC, ensure_ascii=True), 'utf-8')
        _bubble_payload_cache = None
    _write_saved_bubbles(lib)
    return lib


def bubble_image_path():
    style = bubble_style()
    if style == 'constructed':
        style = 'night'
    return ((DATA / 'bubble.png') if style == 'custom' else (WEB / 'bubbles' / (style + '.png'))), BUBBLE_STYLES[style]


def bubble_payload():
    """Return a compact serializable bubble style (and image data for custom/constructed bubbles)."""
    global _bubble_payload_cache
    style = bubble_style()
    if style == 'constructed':
        return {'style': 'constructed', 'spec': bubble_design()}
    if style != 'custom':
        return {'style': style}
    path = DATA / 'bubble.png'
    if not path.is_file():
        return {'style': 'cream'}
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_mtime_ns, stat.st_size)
        if _bubble_payload_cache and _bubble_payload_cache[0] == stamp:
            return dict(_bubble_payload_cache[1])
        from io import BytesIO
        from PIL import Image
        with Image.open(path) as img:
            img.load()
            copy = img.convert('RGBA')
        copy.thumbnail((280, 140), Image.Resampling.LANCZOS)
        encoded = None
        for fmt, kw in (('WEBP', {'quality': 80, 'method': 4}), ('PNG', {'optimize': True})):
            buf = BytesIO()
            copy.save(buf, format=fmt, **kw)
            b64 = base64.b64encode(buf.getvalue()).decode('ascii')
            if len(b64) <= MAX_SYNCED_BUBBLE_B64:
                encoded = b64
                break
        if encoded is None:
            copy.thumbnail((200, 100), Image.Resampling.LANCZOS)
            buf = BytesIO()
            copy.quantize(colors=64).save(buf, format='PNG', optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode('ascii')
            if len(b64) <= MAX_SYNCED_BUBBLE_B64:
                encoded = b64
        if not encoded:
            return {'style': 'cream'}
        digest = hashlib.sha256(encoded.encode('ascii')).hexdigest()[:16]
        payload = {'style': 'custom', 'hash': digest, 'data': encoded}
        _bubble_payload_cache = (stamp, payload)
        return dict(payload)
    except (OSError, ValueError):
        return {'style': 'cream'}


def resolve_bubble(bubble_info):
    """Resolve a peer's bubble payload to a local image path and text color."""
    if not isinstance(bubble_info, dict):
        return bubble_image_path()
    style = bubble_info.get('style')
    if style in ('cream', 'lavender', 'night'):
        return WEB / 'bubbles' / f'{style}.png', BUBBLE_STYLES[style]
    if style == 'custom':
        digest = bubble_info.get('hash')
        data = bubble_info.get('data')
        if (isinstance(digest, str) and len(digest) == 16
                and all(c in '0123456789abcdef' for c in digest)
                and isinstance(data, str) and 0 < len(data) <= MAX_SYNCED_BUBBLE_B64):
            cache_dir = DATA / 'peer-bubbles'
            cached = cache_dir / f'{digest}.png'
            if cached.is_file():
                return cached, BUBBLE_STYLES['custom']
            try:
                from io import BytesIO
                from PIL import Image
                raw = base64.b64decode(data, validate=True)
                img = Image.open(BytesIO(raw))
                if img.width > 600 or img.height > 300 or img.width * img.height > 250_000:
                    raise ValueError('Изображение пузырька слишком большое')
                img.load()
                cache_dir.mkdir(parents=True, exist_ok=True)
                tmp = cached.with_suffix('.tmp')
                img.convert('RGBA').save(tmp, 'PNG')
                tmp.replace(cached)
                return cached, BUBBLE_STYLES['custom']
            except (OSError, ValueError, base64.binascii.Error):
                pass
    return bubble_image_path()


def resolve_bubble_render(bubble_info):
    """Resolve a bubble payload into ('spec', spec) or ('image', path, text_color)."""
    if isinstance(bubble_info, dict) and bubble_info.get('style') == 'constructed':
        try:
            from bubble_render import sanitize_bubble_spec
            return 'spec', sanitize_bubble_spec(bubble_info.get('spec'))
        except (ValueError, TypeError):
            pass
    if bubble_info is None and bubble_style() == 'constructed':
        return 'spec', bubble_design()
    path, color = resolve_bubble(bubble_info)
    return 'image', path, color


def resolve_bubble_render(bubble_info):
    """Resolve a bubble payload into ('spec', spec) or ('image', path, text_color)."""
    if isinstance(bubble_info, dict) and bubble_info.get('style') == 'constructed':
        try:
            from bubble_render import sanitize_bubble_spec
            return 'spec', sanitize_bubble_spec(bubble_info.get('spec'))
        except (ValueError, TypeError):
            pass
    if bubble_info is None and bubble_style() == 'constructed':
        return 'spec', bubble_design()
    path, color = resolve_bubble(bubble_info)
    return 'image', path, color


def save_bubble_image(value):
    from io import BytesIO
    from PIL import Image
    path = DATA / 'bubble.png'
    if value == '':
        set_bubble_style('cream')
        return
    if not isinstance(value, str) or not value.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,')):
        raise ValueError('Выберите PNG, JPEG или WebP')
    try:
        raw = base64.b64decode(value.split(',', 1)[1], validate=True)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError('Изображение не должно превышать 2 МБ')
        image = Image.open(BytesIO(raw))
        if image.width > 4096 or image.height > 4096 or image.width * image.height > 4_000_000:
            raise ValueError('Изображение слишком большое')
        image.load()
        image.thumbnail((600, 300))
        path.parent.mkdir(parents=True, exist_ok=True)
        image.convert('RGBA').save(path, 'PNG')
        set_bubble_style('custom')
    except (OSError, ValueError, base64.binascii.Error) as error:
        raise ValueError('Не удалось открыть изображение пузырька') from error


def autostart_enabled():
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                winreg.QueryValueEx(key, "BongoParty")
                return True
        except FileNotFoundError:
            return False
    return (Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) /
            "autostart" / "bongoparty.desktop").is_file()


def set_autostart(enabled):
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            if enabled:
                if not getattr(sys, "frozen", False):
                    raise ValueError("Автозапуск доступен в собранной версии Windows.")
                executable = sys.executable.replace("'", "''")
                script = f"Start-Process -FilePath '{executable}' -Verb RunAs"
                encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
                command = subprocess.list2cmdline([
                    "powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", encoded
                ])
                winreg.SetValueEx(key, "BongoParty", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "BongoParty")
                except FileNotFoundError:
                    pass
        return
    target = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "bongoparty.desktop"
    if not enabled:
        target.unlink(missing_ok=True)
        return
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        command = [appimage]
    else:
        root = Path(__file__).resolve().parents[1]
        launcher = root / "run.sh"
        command = (["/bin/sh", str(launcher)] if launcher.is_file()
                   else [sys.executable, str(root / "linux" / "bongoparty.py")])
    if any("\n" in arg or "\r" in arg for arg in command):
        raise ValueError("Путь к программе содержит недопустимые символы.")
    def desktop_quote(arg):
        return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$").replace("%", "%%") + '"'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("[Desktop Entry]\nType=Application\nName=BongoParty\nExec=" +
                      " ".join(map(desktop_quote, command)) + "\nTerminal=false\n", encoding="utf-8")


def migrate_windows_autostart():
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            command, _ = winreg.QueryValueEx(key, "BongoParty")
        if command == subprocess.list2cmdline([sys.executable]):
            set_autostart(True)
    except OSError:
        pass


class JobLimits(C.Structure):
    _fields_ = [
        ("process_time", C.c_longlong), ("job_time", C.c_longlong), ("flags", W.DWORD),
        ("min_working_set", C.c_size_t), ("max_working_set", C.c_size_t),
        ("process_limit", W.DWORD), ("affinity", C.c_size_t),
        ("priority", W.DWORD), ("scheduling", W.DWORD),
    ]


class JobInfo(C.Structure):
    _fields_ = [("limits", JobLimits), ("io_stats", C.c_ulonglong * 6),
                ("memory_limits_and_peaks", C.c_size_t * 4)]


class BrowserJob:
    """Keep the editor's private browser, helpers and GPU process together."""

    def __init__(self, process):
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
        self.kernel.CreateJobObjectW.restype = W.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [W.HANDLE, W.INT, C.c_void_p, W.DWORD]
        self.kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        self.kernel.OpenProcess.restype = W.HANDLE
        self.kernel.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
        self.kernel.CloseHandle.argtypes = [W.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise C.WinError(C.get_last_error())
        try:
            info = JobInfo()
            info.limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not self.kernel.SetInformationJobObject(self.handle, 9, C.byref(info), C.sizeof(info)):
                raise C.WinError(C.get_last_error())
            proc = self.kernel.OpenProcess(0x101, False, process.pid)  # TERMINATE | SET_QUOTA
            if not proc:
                raise C.WinError(C.get_last_error())
            try:
                if not self.kernel.AssignProcessToJobObject(self.handle, proc):
                    raise C.WinError(C.get_last_error())
            finally:
                self.kernel.CloseHandle(proc)
        except OSError:
            self.close()
            raise

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def browser_path():
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            for suffix in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                candidate = Path(base, suffix)
                if candidate.is_file():
                    return candidate
    return None


class BrowserProfile:
    def __init__(self):
        self.name = str(Path(tempfile.gettempdir()) / ("BongoParty-ui-" + secrets.token_hex(16)))

    def cleanup(self):
        shutil.rmtree(self.name, ignore_errors=True)


class DesktopUI:
    def __init__(self, app):
        self.app = app
        from update_check import Checker
        self.updates = Checker()
        self.pending_installer = None
        self.broker_probe = {}
        migrate_windows_autostart()
        self.root = app.root
        self.actions = queue.Queue(maxsize=24)
        self.token = secrets.token_urlsafe(24)
        self.tab = None
        self.browser_job = None
        self.close_browser_at = None
        self.show_after_close = False
        self.seen_window = False
        self.browser_start_deadline = None
        self.window_check = 0.
        self.profile = None
        self.closed = False
        self.preview = None
        self.port = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.url = f"{self.origin}/{self.token}/"
        self.root.withdraw()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.root.after(25, self.poll)
        self.show()

    def handler(self):
        ui = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, data, kind, status=200):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'")
                self.end_headers()
                self.wfile.write(data)

            def relative(self):
                prefix = "/" + ui.token + "/"
                if self.headers.get("Host") == ui.origin.removeprefix("http://") and self.path.startswith(prefix):
                    return self.path[len(prefix):]
                return None

            def do_GET(self):
                names = {"": "index.html", "style.css": "style.css", "main.js": "main.js",
                         "constructor.js": "constructor.js", "bubble_constructor.js": "bubble_constructor.js",
                         "bongoparty.png": "bongoparty.png", **{f'bubbles/{name}.png': f'bubbles/{name}.png' for name in ('cream', 'lavender', 'night')}}
                relative = self.relative()
                if relative not in names:
                    self.send_error(404)
                    return
                path = WEB / names[relative]
                kind = mimetypes.guess_type(path)[0] or 'application/octet-stream'
                self.answer(path.read_bytes(), kind + ('; charset=utf-8' if kind.startswith(('text/', 'application/javascript')) else ''))

            def do_POST(self):
                if (self.relative() != "api" or self.headers.get("Origin") != ui.origin or
                        self.headers.get("Content-Type") != "application/json"):
                    self.send_error(403)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= MAX_BODY:
                        self.send_error(413)
                        return
                    self.connection.settimeout(8)
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise ValueError()
                    result = queue.Queue(maxsize=1)
                    ui.actions.put_nowait((data, result))
                    response = result.get(timeout=180)
                except (ValueError, RecursionError, OSError, queue.Full, queue.Empty):
                    response = {"error": "Не удалось выполнить действие."}
                try:
                    self.answer(json.dumps(response, ensure_ascii=False).encode(), "application/json; charset=utf-8")
                except OSError:
                    pass

        return Handler

    def show(self):
        if self.closed:
            return
        if self.close_browser_at is not None:
            self.show_after_close = True
            return
        if self.tab and self.tab.poll() is None:
            window = self.browser_window()
            if window:
                C.windll.user32.ShowWindow(window, 9)
                C.windll.user32.SetForegroundWindow(window)
            elif self.seen_window:
                self.show_after_close = True
                self.hide()
            return
        self.release_browser()
        browser = browser_path()
        if browser:
            if self.profile is None:
                self.profile = BrowserProfile()
            self.seen_window = False
            self.browser_start_deadline = time.monotonic() + 8
            args = [
                str(browser), f"--user-data-dir={self.profile.name}", "--no-first-run",
                "--no-default-browser-check", "--disable-background-mode", "--disable-features=Translate",
                "--disable-extensions", "--disable-sync", "--disable-background-networking",
                "--window-size=1040,810", f"--app={self.url}",
            ]
            if C.windll.shell32.IsUserAnAdmin():
                try:
                    import desktop_browser
                    self.tab = desktop_browser.launch(args)
                except OSError:
                    self.show_fallback()
                    return
            else:
                self.tab = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                self.browser_job = BrowserJob(self.tab)
            except OSError:
                # The window can still close Chromium normally under a restricted host job.
                self.browser_job = None
        else:
            self.show_fallback()

    def show_fallback(self):
        self.browser_start_deadline = None
        self.app.status.set("Окно настроек не открылось. Доступно резервное управление комнатой.")
        self.root.deiconify()
        self.root.lift()

    def release_browser(self):
        if self.browser_job:
            self.browser_job.close()
            self.browser_job = None
        if self.tab and self.tab.poll() is not None:
            self.tab = None

    def browser_window(self):
        if not self.tab or self.tab.poll() is not None:
            return None
        import ctypes as c
        from ctypes import wintypes as w
        user = c.windll.user32
        found = []

        @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def pick(hwnd, arg):
            pid = w.DWORD()
            user.GetWindowThreadProcessId(hwnd, c.byref(pid))
            title = c.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            if pid.value == self.tab.pid and title.value.startswith("BongoParty"):
                found.append(hwnd)
                return False
            return True

        user.EnumWindows(pick, 0)
        if found:
            self.seen_window = True
        return found[0] if found else None

    def hide(self):
        if not self.tab or self.close_browser_at is not None:
            return
        window = self.browser_window()
        if window:
            C.windll.user32.ShowWindow(window, 0)
            C.windll.user32.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE
        self.close_browser_at = time.monotonic() + 1.5

    def poll_browser(self):
        if not self.tab:
            return
        if self.tab.poll() is not None:
            failed_start = not self.seen_window and self.close_browser_at is None
            self.release_browser()
            self.close_browser_at = None
            if self.show_after_close:
                self.show_after_close = False
                self.show()
            elif failed_start:
                self.show_fallback()
            return
        now = time.monotonic()
        if self.close_browser_at is not None:
            if now >= self.close_browser_at:
                if self.browser_job:
                    self.release_browser()
                if self.tab and self.tab.poll() is None:
                    self.tab.terminate()
                self.close_browser_at = now + .5
            return
        if now >= self.window_check:
            self.window_check = now + .2
            window = self.browser_window()
            if window:
                self.browser_start_deadline = None
                self.root.withdraw()
            elif self.browser_start_deadline is not None and now >= self.browser_start_deadline:
                self.hide()
                self.show_fallback()
                return
            if (window and C.windll.user32.IsIconic(window)) or (not window and self.seen_window):
                self.hide()

    def _on_installer_ready(self, path):
        self.pending_installer = path

    def start_auto_update(self):
        return self.updates.download_installer(self._on_installer_ready)

    def poll(self):
        if self.closed:
            return
        if self.pending_installer is not None:
            path = self.pending_installer
            self.pending_installer = None
            try:
                from update_check import launch_installer
                launch_installer(path)
                self.root.after(150, self.app.quit)
                return
            except Exception:
                self.updates.downloading = False
                self.updates.progress = None
                self.updates.message = 'Не удалось запустить установщик'
        release = self.updates.poll()
        if release:
            from tkinter import messagebox
            notes = getattr(self.updates, 'notes', '')
            notes_block = f'\n\nЧто нового:\n{notes}' if notes else ''
            if self.updates.can_auto_update():
                if messagebox.askyesno('Обновление BongoParty', f'Доступна версия {release}.{notes_block}\n\nУстановить обновление сейчас?', parent=self.root):
                    self.start_auto_update()
            else:
                from update_check import RELEASES
                if messagebox.askyesno('Обновление BongoParty', f'Доступна версия {release}.{notes_block}\n\nОткрыть страницу загрузки?', parent=self.root):
                    webbrowser.open(RELEASES)
        self.poll_browser()
        for _ in range(8):
            try:
                request, result = self.actions.get_nowait()
            except queue.Empty:
                break
            try:
                result.put(self.dispatch(request))
            except Exception as exc:
                result.put({"error": str(exc) or "Не удалось выполнить действие."})
        if not self.closed:
            self.root.after(40, self.poll)

    def state(self):
        from network import ROOM_LIMIT
        from voice_input import list_input_devices
        from internet_room import DEFAULT_CUSTOM_BROKER, broker_options
        app = self.app
        lib = saved_bubbles()
        voice = getattr(app, 'voice', None)
        discord = getattr(app, 'discord', None)
        return dict(nick=app.nick.get(), model=app.model.get(), models=list(app.models),
                    mode=app.transport.get(), modes=list(app.mode.cget("values")),
                    address=app.address.get(), code=app.code.get(), status=app.status.get(),
                    busy=str(app.leave.cget("state")) == "normal", connected=app.client is not None,
                    count=len(app.pets), savedRoom=bool(app.saved_room), maxPlayers=ROOM_LIMIT,
                    autostart=autostart_enabled(), updateStatus=self.updates.message,
                    updateAvailable=self.updates.available, canAutoUpdate=self.updates.can_auto_update(),
                    updateDownloading=self.updates.downloading, updateProgress=self.updates.progress,
                    updateNotes=getattr(self.updates, 'notes', ''), updateVersion=self.updates.latest,
                    bubbleStyle=bubble_style(),
                    bubbleDesign=bubble_design(),
                    savedBubbles=lib['items'],
                    activeBubbleId=lib['activeId'],
                    hasConstructedBubble=(DATA / 'bubble-design.json').is_file(),
                    hasCustomBubble=(DATA / 'bubble.png').is_file(), visible=app.pets_visible,
                    locked=not app.drag_enabled, gameMode=app.game_mode, opacity=app.opacity, scale=app.pet_scale,
                    micEnabled=bool(getattr(app, 'mic_enabled', False)),
                    micDevice=int(getattr(app, 'mic_device', -1)),
                    micDevices=list_input_devices(),
                    micThreshold=int(getattr(app, 'mic_threshold', 18)),
                    micMode=getattr(app, 'mic_mode', 'vad'),
                    micHotkey=getattr(app, 'mic_hotkey', ''),
                    micMuted=bool(getattr(app, 'mic_muted', False)),
                    micBounce=bool(getattr(app, 'mic_bounce', True)),
                    micLevel=int(getattr(voice, 'level', 0)) if voice else 0,
                    micSpeaking=bool(getattr(voice, 'speaking', False)) if voice else False,
                    micError=str(getattr(voice, 'error', '')) if voice else '',
                    discordRpcEnabled=bool(getattr(app, 'discord_rpc_enabled', False)),
                    discordClientId=str(getattr(app, 'discord_client_id', '')),
                    discordStatus=str(getattr(discord, 'status', 'Выключено')) if discord else 'Выключено',
                    internetBroker=getattr(app, 'internet_broker', 'auto'),
                    internetBrokers=broker_options(),
                    customBroker=dict(getattr(app, 'custom_broker', DEFAULT_CUSTOM_BROKER)),
                    brokerProbe=dict(getattr(self, 'broker_probe', {})))

    def dispatch(self, data):
        app = self.app
        command = data.get("action")
        status = self.state()
        if command == "state":
            return status
        if command == "check-update":
            self.updates.check()
            return self.state()
        if command == 'open-update':
            from update_check import RELEASES
            webbrowser.open(RELEASES)
            return self.state()
        if command == 'install-update':
            if self.updates.can_auto_update():
                self.start_auto_update()
            else:
                from update_check import RELEASES
                webbrowser.open(RELEASES)
            return self.state()
        if command == 'bubble-image':
            save_bubble_image(data.get('image'))
            return self.state()
        if command == 'bubble-style':
            set_bubble_style(data.get('style'))
            return self.state()
        if command == 'bubble-design-save':
            save_bubble_design(
                data.get('design'),
                name=data.get('name'),
                bubble_id=data.get('id'),
                save_to_library=data.get('saveToLibrary', True) is not False,
            )
            return self.state()
        if command == 'bubble-design-select':
            select_saved_bubble(data.get('id'))
            return self.state()
        if command == 'bubble-design-delete':
            delete_saved_bubble(data.get('id'))
            return self.state()
        if command == 'desktop-options':
            if 'visible' in data and app.pets_visible != (data['visible'] is not False):
                app.toggle_visible()
            if 'locked' in data: app.drag_enabled = not (data['locked'] is True)
            if 'gameMode' in data: app.set_game_mode(data['gameMode'] is True)
            if 'opacity' in data: app.set_opacity(min(100, max(10, int(data['opacity']))))
            if 'scale' in data: app.set_scale(min(200, max(50, int(data['scale']))))
            for pet in app.pets.values():
                app.apply_pet_options(pet)
            app.schedule_settings_save()
            return self.state()
        if command == 'voice-options':
            if 'micEnabled' in data: app.mic_enabled = data['micEnabled'] is True
            if 'micDevice' in data: app.mic_device = max(-1, min(64, int(data['micDevice'])))
            if 'micThreshold' in data: app.mic_threshold = max(1, min(100, int(data['micThreshold'])))
            if 'micMode' in data and data['micMode'] in ('vad', 'ptt'): app.mic_mode = data['micMode']
            if 'micHotkey' in data and isinstance(data['micHotkey'], str) and len(data['micHotkey']) <= 24:
                app.mic_hotkey = data['micHotkey'].strip()
            if 'micMuted' in data: app.mic_muted = data['micMuted'] is True
            if 'micBounce' in data: app.mic_bounce = data['micBounce'] is True
            if 'discordRpcEnabled' in data: app.discord_rpc_enabled = data['discordRpcEnabled'] is True
            if 'discordClientId' in data and isinstance(data['discordClientId'], str):
                app.discord_client_id = data['discordClientId'].strip()[:24]
            app.apply_voice_config()
            app.apply_discord_config()
            app.schedule_settings_save()
            return self.state()
        if command == 'reset-positions':
            app.reset_positions()
            return self.state()
        if command == 'internet-broker':
            from internet_room import normalize_broker, normalize_custom_broker
            app.internet_broker = normalize_broker(data.get('broker'))
            if 'customBroker' in data:
                app.custom_broker = normalize_custom_broker(data.get('customBroker'))
            app.schedule_settings_save()
            return self.state()
        if command == 'probe-brokers':
            from internet_room import probe_brokers
            self.broker_probe = probe_brokers(custom=getattr(app, 'custom_broker', None))
            return self.state()
        if command == "import-package":
            if status["busy"]: raise ValueError("Выйдите из комнаты перед импортом.")
            from model_import import import_package
            app.select_model(import_package(data, DATA / "imports"))
            return self.state()
        if command == "remove-model":
            if status["busy"]:
                raise ValueError("Выйдите из комнаты перед удалением модели.")
            name = data.get("model")
            if not isinstance(name, str) or name not in app.models:
                raise ValueError("Модель не найдена.")
            path = app.models[name]
            app.hidden_models.add(str(path.resolve()))
            app.save_settings()
            del app.models[name]
            if app.model.get() == name:
                app.model.set(next(iter(app.models), ""))
            app.combo.configure(values=list(app.models))
            app.save_settings()
            return self.state()
        if command == "preferences" and not status["busy"]:
            for key, limit in (("nick", 48), ("address", 200), ("code", 512)):
                value = data.get(key)
                if isinstance(value, str) and len(value) <= limit:
                    getattr(app, key).set(value)
            if data.get("mode") in status["modes"]:
                app.transport.set(data["mode"])
            model = data.get("model")
            if isinstance(model, str) and model in app.models:
                app.model.set(model)
            return self.state()
        if command == "autostart":
            set_autostart(data.get("enabled") is True)
            return self.state()
        if command == "logs-folder":
            from diagnostics import log_directory
            folder = log_directory()
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
            return self.state()
        if command in ("models-folder", "import-folder"):
            root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
            folder = DATA / "designs" if command == "models-folder" else root / "Модели"
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
            return self.state()
        if command == "model-folder":
            model_path = self.get_model(data.get("model") or app.model.get())
            folder = model_path.parent
            if not folder.is_dir():
                raise ValueError("Папка модели не найдена на диске.")
            os.startfile(str(folder))
            return dict(self.state(), path=str(folder))
        if command == "hide":
            self.root.after(100, self.hide)
        elif command == "leave":
            app.disconnect()
        elif command == "resume" and not status["busy"]:
            app.restore_room()
        elif command == "invite" and status["connected"]:
            text = status["code"]
            if status["mode"] == status["modes"][1]:
                text = f'{status["address"]}   Код: {text}'
            return {"invite": text}
        elif command == "pet-load" and not status["busy"]:
            return self.read_pet(self.get_model(data.get("model")))
        elif command == "pet-save" and not status["busy"]:
            self.write_pet(data.get("name"), data.get("layers"), data.get("afk"))
            return self.state()
        elif command == "layers" and not status["busy"]:
            return self.read_layers(self.get_model(data.get("model")))
        elif command == "preview" and not status["busy"]:
            return self.get_preview(self.get_model(data.get("model")))
        elif not status["busy"]:
            model = data.get("model")
            if isinstance(model, str) and model in app.models:
                app.model.set(model)
            if command == "pick":
                app.choose()
            elif command == "save":
                from pet_layers import read_document
                selected = self.get_model(model)
                if read_document(selected):
                    raise ValueError("Откройте этого питомца в Конструкторе.")
                self.write_layers(selected, data.get("layers"))
            elif command in ("host", "join"):
                mode = data.get("mode")
                if mode not in status["modes"]:
                    raise ValueError("Выберите способ подключения.")
                if mode != app.transport.get():
                    app.transport.set(mode)
                    app.mode_changed()
                for key, limit in (("nick", 48), ("address", 200), ("code", 512)):
                    value = data.get(key, "")
                    if not isinstance(value, str) or len(value) > limit:
                        raise ValueError("Проверьте параметры комнаты.")
                    getattr(app, key).set(value)
                app.connect(command == "host")
        return self.state()

    def get_model(self, key):
        if not isinstance(key, str) or key not in self.app.models:
            raise ValueError("Выберите модель питомца.")
        return self.app.models[key]

    def read_layers(self, model):
        from layers import load_layers
        from layers import image_path
        result = []
        for layer in load_layers(model):
            image = image_path(model, layer["file"])
            raw = base64.b64encode(image.read_bytes()).decode()
            result.append(dict(layer, image="data:image/png;base64," + raw))
        return {"layers": result}

    def read_pet(self, model):
        from pet_layers import read_document
        from layers import image_path
        document = read_document(model)
        if not document:
            raise ValueError("Выберите питомца, созданного в редакторе слоёв.")
        images = {}
        for layer in document["layers"]:
            for field in ("image", "alternate"):
                ref = layer[field]
                if ref and ref not in images:
                    images[ref] = "data:image/png;base64," + base64.b64encode(image_path(model, ref).read_bytes()).decode()
        afk = document.get("afk")
        if afk:
            afk = dict(
                interval=afk["interval"],
                enabled=afk["enabled"],
                delay=afk.get("delay", 15),
                frames=["data:image/png;base64," + base64.b64encode(image_path(model, frame).read_bytes()).decode() for frame in afk["frames"]],
            )
        return dict(afk=afk, name=model.name.removesuffix(".model3.json"), layers=[
            {**layer, "image": images[layer["image"]], "alternate": images.get(layer["alternate"])}
            for layer in document["layers"]])

    def write_pet(self, name, records, afk=None):
        from model_share import model_key, _safe_name
        from pet_layers import validate, MAX_LAYERS
        from layers import import_image
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
            raise ValueError("Введите имя питомца (до 60 символов).")
        filename = "".join("_" if ord(char) < 32 or char in '<>:"/\\|?*' else char
                           for char in name.strip()).rstrip(" .") + ".model3.json"
        filename = _safe_name(filename)
        if "/" in filename or not isinstance(records, list) or not 1 <= len(records) <= MAX_LAYERS:
            raise ValueError("Проверьте имя и количество слоёв.")
        variants = DATA / "designs"
        variants.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pet-", dir=variants) as temporary:
            stage = Path(temporary) / "model"
            stage.mkdir()
            model = stage / filename
            model.write_text('{"BongoPartyLayers":1}', "utf-8")
            layers = []
            for item in records:
                if not isinstance(item, dict):
                    raise ValueError("Некорректный слой.")
                layer = dict(item)
                for field in ("image", "alternate"):
                    data = layer.get(field)
                    if data is None and field == "alternate":
                        continue
                    if not isinstance(data, str) or not data.startswith("data:image/png;base64,"):
                        raise ValueError("Добавьте картинку для каждого слоя.")
                    layer[field] = import_image(model, base64.b64decode(data.partition(",")[2], validate=True))
                layers.append(layer)
            afk_saved = None
            if afk is not None:
                if not isinstance(afk, dict) or not isinstance(afk.get("frames"), list) or not 1 <= len(afk["frames"]) <= 24:
                    raise ValueError("Добавьте от 1 до 24 кадров АФК.")
                refs = []
                for data in afk["frames"]:
                    if not isinstance(data, str) or not data.startswith("data:image/png;base64,"):
                        raise ValueError("Неверное изображение АФК.")
                    refs.append(import_image(model, base64.b64decode(data.partition(",")[2], validate=True)))
                afk_saved = dict(
                    frames=refs,
                    interval=afk.get("interval", .5),
                    enabled=afk.get("enabled", True),
                    delay=afk.get("delay", 15),
                )
            document = validate({"version": 1, "layers": layers, "afk": afk_saved})
            (stage / "pet-layer-model.json").write_text(json.dumps(document, ensure_ascii=False), "utf-8")
            result = variants / model_key(model)
            if not result.exists():
                stage.rename(result)
            self.app.select_model(result / filename)

    def get_preview(self, model):
        from pet_layers import read_document, load_images, LayerState
        document = read_document(model)
        if document:
            from io import BytesIO
            stream = BytesIO()
            LayerState(document).render(load_images(model, document), (400, 320), 0).save(stream, format="PNG")
            return {"image": "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()}
        identity = self.app.identities[model]
        if self.preview is None:
            self.preview = tempfile.TemporaryDirectory(prefix="BongoParty-preview-")
        target = Path(self.preview.name, f"{identity}.png")
        if target.is_file():
            try:
                return {"image": "data:image/png;base64," + base64.b64encode(target.read_bytes()).decode()}
            except OSError:
                return {}
        if getattr(self, "preview_active", None) is None or self.preview_active.poll() is not None:
            args = [sys.executable, "--render"] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).with_name("render.py"))]
            self.preview_active = subprocess.Popen([
                *args, str(model), "0", "0", "400", "320", "--preview", str(target)
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
        return {}

    def write_layers(self, model, records):
        from layers import import_image, save_layers
        from model_share import model_files, model_key
        if not isinstance(records, list) or len(records) > 16:
            raise ValueError("Можно сохранить до 16 слоёв.")
        variants = DATA / "designs"
        variants.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="editing-", dir=variants) as temporary:
            stage = Path(temporary, "model")
            stage.mkdir()
            sprite_files = set()
            sprite = model.parent / "bongoparty-sprite.json"
            if sprite.is_file():
                spec = json.loads(sprite.read_text("utf-8"))
                sprite_files.update(spec.get("layers", []))
                sprite_files.update(spec.get("frames", {}).values())
                if spec.get("blink"):
                    sprite_files.add(spec["blink"])
            for source in model_files(model):
                relative = source.relative_to(model.parent)
                if relative.name == "bongoparty.layers.json" or (relative.parts[0] == "bongoparty-layers" and relative.as_posix() not in sprite_files):
                    continue
                destination = stage / relative
                destination.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(source, destination)
            copied = stage / model.name
            saved = []
            for item in records:
                image = item.get("image", "") if isinstance(item, dict) else ""
                if not isinstance(image, str) or not image.startswith("data:image/png;base64,"):
                    raise ValueError("Добавьте PNG для каждого слоя.")
                png = base64.b64decode(image.partition(",")[2], validate=True)
                saved.append(dict(file=import_image(copied, png), side=item.get("side"), trigger=item.get("trigger"),
                                  x=item.get("x"), y=item.get("y"), scale=item.get("scale")))
            save_layers(copied, saved)
            identity = model_key(copied)
            result = variants / identity
            if not result.exists():
                try:
                    stage.rename(result)
                except FileExistsError:
                    pass
            self.app.select_model(result / model.name)
            message = "Оформление сохранено. Выбрана новая версия питомца."
            if isinstance(self.app.status, str):
                self.app.status = message
            else:
                self.app.status.set(message)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.release_browser()
        self.server.shutdown()
        self.server.server_close()
        for proc in (self.tab, getattr(self, "preview_active", None)):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(1)
                except subprocess.TimeoutExpired:
                    pass
        for directory in (self.profile, self.preview):
            if directory:
                try:
                    directory.cleanup()
                except OSError:
                    pass

