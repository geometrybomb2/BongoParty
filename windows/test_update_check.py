import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

import update_check


class Response(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# 1. Startup, hourly checks, and one prompt per release + asset extraction + notes
checker = update_check.Checker.__new__(update_check.Checker)
checker.message, checker.busy, checker.available = '', False, False
checker.latest, checker.notified, checker.next_check = None, set(), 0
checker.notes = ''
checker.installer_url, checker.installer_name, checker.installer_size = None, None, 0
checker.appimage_url, checker.appimage_name, checker.appimage_size = None, None, 0
checker.downloading, checker.progress = False, None
checker.lock = threading.Lock()
payload = json.dumps({
    'tag_name': 'v999.0.0',
    'body': '## Что нового\n- **Фикс** Hyprland\n- `Пузырьки`',
    'assets': [
        {
            'name': 'BongoParty-Windows-x64.zip',
            'browser_download_url': 'https://github.com/geometrybomb2/BongoParty/releases/download/v999.0.0/BongoParty-Windows-x64.zip',
            'size': 5000,
        },
        {
            'name': 'BongoParty-Setup-x64.exe',
            'browser_download_url': 'https://github.com/geometrybomb2/BongoParty/releases/download/v999.0.0/BongoParty-Setup-x64.exe',
            'size': 4200,
        },
        {
            'name': 'BongoParty-Wayland-x86_64.AppImage',
            'browser_download_url': 'https://github.com/geometrybomb2/BongoParty/releases/download/v999.0.0/BongoParty-Wayland-x86_64.AppImage',
            'size': 6100,
        },
    ],
}).encode()

with patch.object(update_check.urllib.request, 'urlopen', side_effect=lambda *a, **k: Response(payload)):
    with patch.object(update_check.time, 'monotonic', return_value=100):
        checker.check()
        while checker.busy:
            threading.Event().wait(.01)
        assert checker.next_check == 3700
        assert checker.poll() == 'v999.0.0'
        assert checker.poll() is None
        assert checker.installer_name == 'BongoParty-Setup-x64.exe'
        assert checker.installer_size == 4200
        assert checker.appimage_name == 'BongoParty-Wayland-x86_64.AppImage'
        assert checker.appimage_size == 6100
        assert 'Фикс Hyprland' in checker.notes
    with patch.object(update_check.time, 'monotonic', return_value=3700):
        checker.poll()
        while checker.busy:
            threading.Event().wait(.01)
        assert checker.next_check == 7300
        assert checker.poll() is None

# 2. Asset selection rejects non-GitHub URLs
url, name, size = update_check._select_installer_asset([
    {'name': 'BongoParty-Setup-x64.exe', 'browser_download_url': 'https://evil.example/Setup.exe', 'size': 10},
    {'name': 'BongoParty-Wayland-x86_64.AppImage', 'browser_download_url': 'https://github.com/x/y.AppImage', 'size': 20},
])
assert url is None and name is None and size == 0

# 3. Installed Windows vs portable detection
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'BongoParty.exe'
    exe.write_bytes(b'MZ')
    with patch.object(sys, 'platform', 'win32'), \
         patch.object(sys, 'frozen', True, create=True), \
         patch.object(sys, 'executable', str(exe)):
        assert not update_check.is_installed_windows()
        assert not checker.can_auto_update()
        (Path(tmp) / update_check.INSTALLER_MARKER).write_text('installed\n', encoding='utf-8')
        assert update_check.is_installed_windows()
        assert checker.can_auto_update()

# 4. Windows installer download happy path & invalid payload rejection
ready_paths = []
done_event = threading.Event()


def on_ready(path):
    ready_paths.append(path)
    done_event.set()


fake_exe = b'MZ' + b'\x90' * 128
with patch.object(
    update_check.urllib.request,
    'urlopen',
    side_effect=lambda *a, **k: Response(fake_exe, {'Content-Length': str(len(fake_exe))}),
):
    assert checker.download_installer(on_ready)
    assert done_event.wait(timeout=3), 'download_installer did not finish in time'
    assert len(ready_paths) == 1
    assert ready_paths[0].is_file()
    assert ready_paths[0].read_bytes() == fake_exe
    assert checker.progress == 100
    assert checker.message == 'Запуск установки…'
    ready_paths[0].unlink(missing_ok=True)

checker.downloading = False
checker.progress = None
with patch.object(
    update_check.urllib.request,
    'urlopen',
    side_effect=lambda *a, **k: Response(b'NOT_PE', {'Content-Length': '6'}),
):
    assert checker.download_installer(lambda _p: None)
    while checker.downloading:
        threading.Event().wait(.01)
    assert checker.progress is None
    assert checker.message == 'Не удалось скачать обновление'

# 5. Linux AppImage detection and atomic replacement
with tempfile.TemporaryDirectory() as tmp:
    appimage = Path(tmp) / 'BongoParty-Wayland-x86_64.AppImage'
    appimage.write_bytes(b'\x7fELF-old')
    fake_elf = b'\x7fELF-new-' + b'\x00' * 64
    app_done = threading.Event()
    app_paths = []
    with patch.object(sys, 'platform', 'linux'), \
         patch.dict(os.environ, {'APPIMAGE': str(appimage)}):
        assert update_check.is_appimage_linux()
        assert checker.can_auto_update()
        with patch.object(
            update_check.urllib.request,
            'urlopen',
            side_effect=lambda *a, **k: Response(fake_elf, {'Content-Length': str(len(fake_elf))}),
        ):
            assert checker.download_installer(lambda p: (app_paths.append(p), app_done.set()))
            assert app_done.wait(timeout=3), 'AppImage download did not finish in time'
            assert app_paths == [appimage]
            assert appimage.read_bytes() == fake_elf
            assert checker.message == 'Перезапуск…'

print('PASS: startup, hourly checks, release notes, Windows Setup and Linux AppImage updater')
