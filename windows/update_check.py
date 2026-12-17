"""Non-blocking GitHub release check and Windows/Linux in-app updater."""
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

CURRENT = '0.8.0'
RELEASES = 'https://github.com/geometrybomb2/BongoParty/releases/latest'
API = 'https://api.github.com/repos/geometrybomb2/BongoParty/releases/latest'
CHECK_INTERVAL = 60 * 60
INSTALLER_MARKER = 'installed.flag'
INSTALLER_PATTERN = re.compile(r'^BongoParty-.*Setup.*\.exe$', re.IGNORECASE)
APPIMAGE_PATTERN = re.compile(r'^BongoParty-.*\.AppImage$', re.IGNORECASE)
ALLOWED_DOWNLOAD_PREFIXES = ('https://github.com/', 'https://objects.githubusercontent.com/')
MAX_INSTALLER_BYTES = 512 * 1024 * 1024


def version(value):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', value or '')
    return tuple(map(int, match.groups())) if match else None


def is_installed_windows():
    """Return True when running from a Windows Inno Setup installation."""
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        return False
    return (Path(sys.executable).resolve().parent / INSTALLER_MARKER).is_file()


def is_appimage_linux():
    """Return True when running as a writable Linux AppImage."""
    if not sys.platform.startswith('linux'):
        return False
    appimage = os.environ.get('APPIMAGE')
    if not appimage:
        return False
    target = Path(appimage)
    return target.is_file() and os.access(target.parent, os.W_OK)


def _ssl_context():
    if sys.platform == 'win32':
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()


def _select_asset(assets, pattern, preferred_name=None):
    """Pick a GitHub release asset matching pattern from an allowed GitHub host."""
    if not isinstance(assets, list):
        return None, None, 0
    candidates = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get('name')
        url = asset.get('browser_download_url')
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        if not pattern.match(name):
            continue
        if not url.startswith(ALLOWED_DOWNLOAD_PREFIXES):
            continue
        size = asset.get('size') if isinstance(asset.get('size'), int) and asset.get('size') > 0 else 0
        priority = 0 if preferred_name and name.lower() == preferred_name.lower() else 1
        candidates.append((priority, url, name, size))
    if not candidates:
        return None, None, 0
    candidates.sort(key=lambda item: item[0])
    _, url, name, size = candidates[0]
    return url, name, size


def _select_installer_asset(assets):
    """Pick the Windows setup executable asset from a GitHub release payload."""
    return _select_asset(assets, INSTALLER_PATTERN, 'BongoParty-Setup-x64.exe')


def _select_appimage_asset(assets):
    """Pick the Linux AppImage asset from a GitHub release payload."""
    return _select_asset(assets, APPIMAGE_PATTERN, 'BongoParty-Wayland-x86_64.AppImage')


def _format_release_notes(body):
    """Normalize GitHub release body into a concise human-readable summary."""
    if not isinstance(body, str):
        return ''
    lines = []
    for raw in body.splitlines():
        line = re.sub(r'^#{1,6}\s+', '', raw.strip())
        line = re.sub(r'\*\*(.*?)\*\*', r'\1', line)
        line = re.sub(r'`([^`]+)`', r'\1', line)
        if line:
            lines.append(line)
    text = '\n'.join(lines).strip()
    if len(text) > 600:
        text = text[:597].rstrip() + '…'
    return text


def launch_installer(path):
    """Launch the downloaded Inno Setup installer silently and restart after update."""
    return subprocess.Popen(
        [
            str(path),
            '/VERYSILENT',
            '/SUPPRESSMSGBOXES',
            '/NORESTART',
            '/CLOSEAPPLICATIONS',
            '/RESTARTAPPLICATIONS',
        ],
        close_fds=True,
    )


def relaunch_appimage(path):
    """Start the updated AppImage in a new session before exiting the old one."""
    return subprocess.Popen([str(path), *sys.argv[1:]], start_new_session=True, close_fds=True)


class Checker:
    def __init__(self):
        self.message = 'Проверить обновления'
        self.busy = False
        self.available = False
        self.latest = None
        self.notes = ''
        self.installer_url = None
        self.installer_name = None
        self.installer_size = 0
        self.appimage_url = None
        self.appimage_name = None
        self.appimage_size = 0
        self.downloading = False
        self.progress = None
        self.notified = set()
        self.next_check = 0.0
        self.lock = threading.Lock()
        self.check()

    def check(self):
        with self.lock:
            if self.busy or getattr(self, 'downloading', False):
                return
            self.busy = True
            self.next_check = time.monotonic() + CHECK_INTERVAL
            self.message = 'Проверяем обновления…'
        threading.Thread(target=self._run, daemon=True).start()

    def poll(self):
        """Schedule the hourly check and return each newly available version once."""
        if time.monotonic() >= self.next_check:
            self.check()
        with self.lock:
            if self.available and self.latest and self.latest not in self.notified:
                self.notified.add(self.latest)
                return self.latest
        return None

    def can_auto_update(self):
        """Return True when this platform supports one-click in-app updates."""
        with self.lock:
            if not self.available:
                return False
            if is_installed_windows() and getattr(self, 'installer_url', None):
                return True
            if is_appimage_linux() and getattr(self, 'appimage_url', None):
                return True
            return False

    def download_installer(self, on_ready):
        """Download the platform update package in the background and invoke on_ready(path)."""
        with self.lock:
            if getattr(self, 'downloading', False):
                return False
            tag = self.latest or 'latest'
            if is_appimage_linux() and getattr(self, 'appimage_url', None):
                mode = 'appimage'
                url = self.appimage_url
                name = getattr(self, 'appimage_name', None) or 'BongoParty-Wayland-x86_64.AppImage'
                size = getattr(self, 'appimage_size', 0)
            else:
                mode = 'windows'
                url = getattr(self, 'installer_url', None)
                name = getattr(self, 'installer_name', None) or 'BongoParty-Setup-x64.exe'
                size = getattr(self, 'installer_size', 0)
            if not url or not url.startswith(ALLOWED_DOWNLOAD_PREFIXES):
                return False
            self.downloading = True
            self.progress = 0
            self.message = 'Скачивание обновления…'
        threading.Thread(
            target=self._download_worker,
            args=(mode, url, name, size, tag, on_ready),
            daemon=True,
        ).start()
        return True

    download_update = download_installer

    def _run(self):
        try:
            request = urllib.request.Request(
                API,
                headers={'User-Agent': 'BongoParty-update-check', 'Accept': 'application/vnd.github+json'},
            )
            with urllib.request.urlopen(request, timeout=6, context=_ssl_context()) as response:
                data = json.loads(response.read(262144))
            latest = version(data.get('tag_name'))
            if latest is None:
                raise ValueError('Некорректная версия')
            assets = data.get('assets')
            inst_url, inst_name, inst_size = _select_installer_asset(assets)
            app_url, app_name, app_size = _select_appimage_asset(assets)
            notes = _format_release_notes(data.get('body'))
            with self.lock:
                self.available = latest > version(CURRENT)
                self.latest = data['tag_name'] if self.available else None
                self.notes = notes if self.available else ''
                self.installer_url = inst_url if self.available else None
                self.installer_name = inst_name if self.available else None
                self.installer_size = inst_size if self.available else 0
                self.appimage_url = app_url if self.available else None
                self.appimage_name = app_name if self.available else None
                self.appimage_size = app_size if self.available else 0
                if not getattr(self, 'downloading', False):
                    self.message = (
                        'Доступна версия ' + data['tag_name']
                        if self.available
                        else 'Установлена последняя версия'
                    )
        except Exception:
            with self.lock:
                if not getattr(self, 'downloading', False):
                    self.message = 'Не удалось проверить обновления'
        finally:
            with self.lock:
                self.busy = False

    def _download_worker(self, mode, url, name, expected_size, tag, on_ready):
        if mode == 'appimage':
            final_path = Path(os.environ['APPIMAGE'])
            target_dir = final_path.parent
            part_path = target_dir / ('.' + final_path.name + '.part')
            magic = b'\x7fELF'
            ready_msg = 'Перезапуск…'
        else:
            safe_tag = re.sub(r'[^0-9A-Za-z._-]', '_', tag)
            safe_name = Path(name).name
            target_dir = Path(tempfile.gettempdir()) / 'BongoParty-Updates' / safe_tag
            part_path = target_dir / (safe_name + '.part')
            final_path = target_dir / safe_name
            magic = b'MZ'
            ready_msg = 'Запуск установки…'

        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            part_path.unlink(missing_ok=True)
            request = urllib.request.Request(url, headers={'User-Agent': 'BongoParty-updater'})
            with urllib.request.urlopen(request, timeout=30, context=_ssl_context()) as response:
                header_len = response.headers.get('Content-Length') if response.headers else None
                total = int(header_len) if header_len and header_len.isdigit() else expected_size
                if total > MAX_INSTALLER_BYTES:
                    raise ValueError('Файл обновления превышает допустимый размер')
                downloaded = 0
                with open(part_path, 'wb') as out:
                    while True:
                        chunk = response.read(65536)
                        if not chunk:
                            break
                        downloaded += len(chunk)
                        if downloaded > MAX_INSTALLER_BYTES:
                            raise ValueError('Файл обновления превышает допустимый размер')
                        out.write(chunk)
                        with self.lock:
                            if total > 0:
                                pct = min(99, int(downloaded * 100 / total))
                                self.progress = pct
                                self.message = f'Скачивание обновления… {pct}%'
                            else:
                                mb = downloaded / (1024 * 1024)
                                self.message = f'Скачивание обновления… {mb:.1f} МБ'
            if downloaded == 0:
                raise ValueError('Пустой файл обновления')
            with open(part_path, 'rb') as check:
                if check.read(len(magic)) != magic:
                    raise ValueError('Повреждённый файл обновления')
            if mode == 'appimage':
                os.chmod(part_path, 0o755)
            part_path.replace(final_path)
            with self.lock:
                self.progress = 100
                self.message = ready_msg
            on_ready(final_path)
        except Exception:
            part_path.unlink(missing_ok=True)
            with self.lock:
                self.downloading = False
                self.progress = None
                self.message = 'Не удалось скачать обновление'
