import io
import json
import threading
from unittest.mock import patch

import update_check

checker = update_check.Checker.__new__(update_check.Checker)
checker.message, checker.busy, checker.available = '', False, False
checker.latest, checker.notified, checker.next_check = None, set(), 0
checker.lock = threading.Lock()
payload = json.dumps({'tag_name': 'v999.0.0'}).encode()

class Response(io.BytesIO):
    def __enter__(self):
        return self
    def __exit__(self, *_):
        self.close()

with patch.object(update_check.urllib.request, 'urlopen', side_effect=lambda *a, **k: Response(payload)):
    with patch.object(update_check.time, 'monotonic', return_value=100):
        checker.check()
        while checker.busy:
            threading.Event().wait(.01)
        assert checker.next_check == 3700
        assert checker.poll() == 'v999.0.0'
        assert checker.poll() is None
    with patch.object(update_check.time, 'monotonic', return_value=3700):
        checker.poll()
        while checker.busy:
            threading.Event().wait(.01)
        assert checker.next_check == 7300
        assert checker.poll() is None
print('PASS: startup, hourly checks and one prompt per release')
