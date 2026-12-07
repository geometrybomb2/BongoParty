import json
import subprocess
import time


class Cursor:
    def __init__(self):
        self.refresh_at = 0
        self.bounds = None

    @staticmethod
    def query(command):
        return json.loads(subprocess.check_output(
            ["hyprctl", "-j", command], timeout=.5, stderr=subprocess.DEVNULL
        ))

    def position(self):
        try:
            now = time.monotonic()
            if now >= self.refresh_at:
                self.refresh_at = now + 2
                screens = []
                for item in self.query("monitors"):
                    w, h = item["width"], item["height"]
                    if item.get("transform", 0) % 2:
                        w, h = h, w
                    x, y, scale = item["x"], item["y"], item["scale"]
                    screens.append((x, y, x + w/scale, y + h/scale))
                if screens:
                    self.bounds = (min(s[0] for s in screens), min(s[1] for s in screens),
                                   max(s[2] for s in screens), max(s[3] for s in screens))
            if not self.bounds:
                return None
            point = self.query("cursorpos")
            left, top, right, bottom = self.bounds
            return tuple(round(max(-1, min(1, 2 * (v-lo) / max(1, hi-lo) - 1)), 3)
                         for v, lo, hi in ((point["x"], left, right), (point["y"], top, bottom)))
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            return None
