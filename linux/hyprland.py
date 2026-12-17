import json
import subprocess
import time


class Cursor:
    def __init__(self):
        self.refresh_at = 0.0
        self.bounds = None
        self._monitors = []

    @staticmethod
    def query(command):
        return json.loads(subprocess.check_output(
            ["hyprctl", "-j", command], timeout=.5, stderr=subprocess.DEVNULL
        ))

    def monitors(self, force=False):
        """Return active Hyprland monitors with logical coordinates and sizes."""
        now = time.monotonic()
        if force or not self._monitors or now >= self.refresh_at:
            self.refresh_at = now + 2.0
            screens = []
            try:
                raw = self.query("monitors")
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                return list(self._monitors)
            for item in raw:
                if item.get("disabled"):
                    continue
                w, h = item.get("width", 0), item.get("height", 0)
                if item.get("transform", 0) % 2:
                    w, h = h, w
                scale = float(item.get("scale") or 1.0) or 1.0
                x, y = float(item.get("x", 0)), float(item.get("y", 0))
                lw, lh = w / scale, h / scale
                screens.append({
                    "name": item.get("name") or "",
                    "x": x,
                    "y": y,
                    "width": lw,
                    "height": lh,
                    "scale": scale,
                    "focused": bool(item.get("focused")),
                })
            if screens:
                self._monitors = screens
                self.bounds = (
                    min(s["x"] for s in screens),
                    min(s["y"] for s in screens),
                    max(s["x"] + s["width"] for s in screens),
                    max(s["y"] + s["height"] for s in screens),
                )
        return list(self._monitors)

    def cursor_xy(self):
        """Return current global logical cursor coordinates (x, y) in Hyprland."""
        try:
            point = self.query("cursorpos")
            return float(point["x"]), float(point["y"])
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            return None

    def monitor_at(self, x, y):
        """Return the Hyprland monitor containing (x, y), or the nearest one."""
        screens = self.monitors()
        if not screens:
            return None
        for mon in screens:
            if mon["x"] <= x < mon["x"] + mon["width"] and mon["y"] <= y < mon["y"] + mon["height"]:
                return mon

        def dist2(mon):
            cx = min(max(x, mon["x"]), mon["x"] + mon["width"])
            cy = min(max(y, mon["y"]), mon["y"] + mon["height"])
            return (x - cx) ** 2 + (y - cy) ** 2

        return min(screens, key=dist2)

    def position(self):
        try:
            self.monitors()
            if not self.bounds:
                return None
            point = self.cursor_xy()
            if point is None:
                return None
            left, top, right, bottom = self.bounds
            return tuple(
                round(max(-1, min(1, 2 * (v - lo) / max(1, hi - lo) - 1)), 3)
                for v, lo, hi in ((point[0], left, right), (point[1], top, bottom))
            )
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            return None
