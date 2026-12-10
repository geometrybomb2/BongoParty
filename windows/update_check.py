"""Non-blocking GitHub release check shared by desktop platforms."""
import json
import re
import ssl
import sys
import threading
import time
import urllib.request

CURRENT = '0.6.0'
RELEASES = 'https://github.com/geometrybomb2/BongoParty/releases/latest'
API = 'https://api.github.com/repos/geometrybomb2/BongoParty/releases/latest'
CHECK_INTERVAL = 60 * 60


def version(value):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', value or '')
    return tuple(map(int, match.groups())) if match else None


class Checker:
    def __init__(self):
        self.message = 'Проверить обновления'
        self.busy = False
        self.available = False
        self.latest = None
        self.notified = set()
        self.next_check = 0.0
        self.lock = threading.Lock()
        self.check()

    def check(self):
        with self.lock:
            if self.busy:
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

    def _run(self):
        try:
            request = urllib.request.Request(API, headers={'User-Agent': 'BongoParty-update-check', 'Accept': 'application/vnd.github+json'})
            if sys.platform == 'win32':
                import certifi
                context = ssl.create_default_context(cafile=certifi.where())
            else:
                context = ssl.create_default_context()
            with urllib.request.urlopen(request, timeout=6, context=context) as response:
                data = json.loads(response.read(65536))
            latest = version(data.get('tag_name'))
            if latest is None:
                raise ValueError('Некорректная версия')
            with self.lock:
                self.available = latest > version(CURRENT)
                self.latest = data['tag_name'] if self.available else None
                self.message = ('Доступна версия ' + data['tag_name']) if self.available else 'Установлена последняя версия'
        except Exception:
            with self.lock:
                self.message = 'Не удалось проверить обновления'
        finally:
            with self.lock:
                self.busy = False
