import ctypes as C
from ctypes import wintypes as W
from pathlib import Path

import os
os.environ["OPENBLAS_NUM_THREADS"] = "1"
import json
import math
import queue
import runpy
import socket
import subprocess
import sys
import threading
import time
import uuid
import tkinter as tk
from tkinter import filedialog, ttk
import preferences

BASE = Path(__file__).resolve().parent
MODELS = BASE / "models"
USER_MODELS = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else BASE) / "Модели"
WIDTH = 200
HEIGHT = 160
INTERNET = "Интернет"
LOCAL = "Локальная сеть / VPN"


def reset_layout(area, pets):
    """Arrange scaled pets inside a monitor's work area, including their badges."""
    x, bottom, row_height = area.right - 8, area.bottom - 8, 0
    result = []
    for pet in pets:
        width = max(pet.width, 172)
        height = pet.height + 28
        if x != area.right - 8 and x - width < area.left:
            x = area.right - 8
            bottom -= row_height + 8
            row_height = 0
        left = max(area.left, x - width)
        top = max(area.top, bottom - height)
        result.append((left + max(0, (width - pet.width) // 2), top))
        x = left - 8
        row_height = max(row_height, height)
    return result


def cursor_monitor_work_area():
    class MonitorInfo(C.Structure):
        _fields_ = [("size", W.DWORD), ("monitor", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]
    user = C.windll.user32
    user.MonitorFromPoint.argtypes = [W.POINT, W.DWORD]
    user.MonitorFromPoint.restype = W.HANDLE
    user.GetMonitorInfoW.argtypes = [W.HANDLE, C.POINTER(MonitorInfo)]
    user.GetMonitorInfoW.restype = W.BOOL
    point = W.POINT()
    info = MonitorInfo()
    info.size = C.sizeof(info)
    if user.GetCursorPos(C.byref(point)) and user.GetMonitorInfoW(user.MonitorFromPoint(point, 2), C.byref(info)):
        return info.work
    area = W.RECT()
    user.SystemParametersInfoW(48, 0, C.byref(area), 0)
    return area


class RawInput:
    """Count hardware presses without retaining key identities or typed text."""
    def __init__(self, root, tap):
        self.user = C.windll.user32
        self.hwnd = root.winfo_id()
        self.tap = tap
        self.held_keys = set()
        self.last_cursor = None
        self.next_sample = 0.0
        # The callback stays alive until the original procedure is restored.
        proc_type = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        self.callback = proc_type(self.receive)
        self.setter = self.user.SetWindowLongPtrW if C.sizeof(C.c_void_p) == 8 else self.user.SetWindowLongW
        self.setter.argtypes = [W.HWND, C.c_int, C.c_void_p]
        self.setter.restype = C.c_void_p
        self.user.CallWindowProcW.argtypes = [C.c_void_p, W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        self.user.CallWindowProcW.restype = C.c_ssize_t
        self.user.GetRawInputData.argtypes = [W.HANDLE, W.UINT, C.c_void_p, C.POINTER(W.UINT), W.UINT]
        self.original = self.setter(self.hwnd, -4, self.callback)
        class Device(C.Structure):
            _fields_ = [('page', W.USHORT), ('usage', W.USHORT), ('flags', W.DWORD), ('target', W.HWND)]
        self.Device = Device
        devices = (Device * 2)(Device(1, 2, 0x100, self.hwnd), Device(1, 6, 0x100, self.hwnd))
        if not self.user.RegisterRawInputDevices(devices, 2, C.sizeof(Device)):
            self.close()
            raise OSError("Windows не включила обработку нажатий")

    def receive(self, hwnd, message, wp, lp):
        if message == 0x00FF:
            header = 8 + 2 * C.sizeof(C.c_void_p)
            size = W.UINT(1024)
            buf = C.create_string_buffer(size.value)
            n = self.user.GetRawInputData(lp, 0x10000003, buf, C.byref(size), header)
            if header + 6 <= n <= size.value:
                kind = C.c_uint32.from_buffer(buf).value
                if kind == 1 and n >= header + 16:
                    flags = C.c_uint16.from_buffer(buf, header + 2).value
                    scan = C.c_uint16.from_buffer(buf, header).value
                    virtual_key = C.c_uint16.from_buffer(buf, header + 6).value
                    device = C.c_void_p.from_buffer(buf, 8).value
                    key = (device, scan or (0x10000 + virtual_key), flags & 6)
                    if flags & 1:
                        self.held_keys.discard(key)
                    elif virtual_key != 255 and key not in self.held_keys:
                        self.held_keys.add(key)
                        self.tap("left", f"vk:{virtual_key}")
                elif kind == 0:
                    buttons = C.c_uint16.from_buffer(buf, header + 4).value
                    if buttons & 0x001:
                        self.tap("right", "0")
                    if buttons & 0x004:
                        self.tap("mouse2", "2")
                    for flag, code in ((0x010, "1"), (0x040, "3"), (0x100, "4")):
                        if buttons & flag:
                            self.tap("mouse2", code)
        return self.user.CallWindowProcW(self.original, hwnd, message, wp, lp)

    def sample_cursor(self):
        now = time.monotonic()
        if now < self.next_sample:
            return None
        self.next_sample = now + 0.05
        point = W.POINT()
        if not self.user.GetCursorPos(C.byref(point)):
            return None
        metrics = self.user.GetSystemMetrics
        def normalized(value, origin, length):
            return round(max(-1, min(1, 2 * (value - origin) / max(1, length - 1) - 1)), 3)
        pos = (normalized(point.x, metrics(76), metrics(78)),
               normalized(point.y, metrics(77), metrics(79)))
        if pos == self.last_cursor:
            return None
        self.last_cursor = pos
        return pos

    def close(self):
        D = self.Device
        self.user.RegisterRawInputDevices((D * 2)(D(1, 2, 1, None), D(1, 6, 1, None)), 2, C.sizeof(D))
        self.setter(self.hwnd, -4, self.original)


class GamepadInput:
    def __init__(self):
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        self.pygame = pygame
        pygame.display.init()
        pygame.display.set_mode((1, 1), pygame.HIDDEN)
        pygame.joystick.init()
        from pygame._sdl2 import controller
        controller.init()
        self.controller = controller
        self.devices = {}
        self.controllers = {}
        self.buttons = {}
        self.triggers = {}

    def poll(self):
        pygame = self.pygame
        pygame.event.pump()
        pygame.event.clear()
        active = set()
        presses = 0
        for index in range(pygame.joystick.get_count()):
            joystick = pygame.joystick.Joystick(index)
            instance = joystick.get_instance_id()
            active.add(instance)
            if instance not in self.devices:
                joystick.init()
                self.devices[instance] = joystick
                if self.controller.is_controller(index):
                    self.controllers[instance] = self.controller.Controller(index)
            joystick = self.devices[instance]
            current = {button for button in range(joystick.get_numbuttons()) if joystick.get_button(button)}
            previous = self.buttons.get(instance, current)
            presses += len(current - previous)
            self.buttons[instance] = current
            controller = self.controllers.get(instance)
            if controller:
                for trigger in (4, 5):
                    key = (instance, trigger)
                    value = controller.get_axis(trigger) / 32767
                    down = self.triggers.get(key, False)
                    if not down and value >= .30:
                        presses += 1
                        down = True
                    elif down and value <= .15:
                        down = False
                    self.triggers[key] = down
        for instance in set(self.devices) - active:
            self.devices.pop(instance).quit()
            self.buttons.pop(instance, None)
            self.controllers.pop(instance, None)
            for key in [key for key in self.triggers if key[0] == instance]:
                del self.triggers[key]
        return presses

    def close(self):
        self.pygame.joystick.quit()
        self.controller.quit()
        self.pygame.display.quit()


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


LIBRARY = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BongoCatParty" / "models.json"


class SharedRenderer:
    def __init__(self, native=False):
        self.proc = None
        self.native = native

    def send(self, action, pet_id, payload=None):
        if action == "open" and (self.proc is None or self.proc.poll() is not None):
            if self.native:
                binary = "sprite_worker.exe" if self.native == "sprite" else "party_worker.exe"
                cmd = [str(BASE / binary)]
                env = {**os.environ, "BONGOPARTY_SHARED_D3D": "1"}
            else:
                cmd = [sys.executable, "--render"] if getattr(sys, "frozen", False) else [sys.executable, str(BASE / "render.py")]
                cmd.append("--shared")
                env = None
            try:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, text=True, env=env,
                                             creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                return False
        if not self.proc or self.proc.poll() is not None:
            return False
        try:
            self.proc.stdin.write(json.dumps([action, pet_id, payload]) + "\n")
            self.proc.stdin.flush()
            return True
        except OSError:
            return False

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            self.proc = None


def model_paths():
    preferred_dir = os.environ.get("BONGOPARTY_MODEL_DIR")
    paths = []
    if preferred_dir:
        folder = Path(preferred_dir)
        if folder.is_absolute() and folder.is_dir():
            paths.extend(sorted(folder.rglob("*.model3.json")))
    paths.extend(sorted(MODELS.rglob("*.model3.json")))
    if USER_MODELS.is_dir():
        paths.extend(sorted(USER_MODELS.rglob("*.model3.json")))
    try:
        extra = json.loads(LIBRARY.read_text("utf-8"))
        paths.extend(Path(p) for p in extra if isinstance(p, str) and Path(p).is_file())
    except (OSError, ValueError, TypeError):
        pass
    return list(dict.fromkeys(paths))


def voice_bounce_offset(active, elapsed, start_y=0, scale=100):
    rise, settle, drop = 0.11, 0.10, 0.16
    hover = -max(6, round(8 * scale / 100))
    peak = -max(9, round(13 * scale / 100))
    if active:
        if elapsed <= 0.0:
            return round(start_y)
        if elapsed < rise:
            t = elapsed / rise
            return round(start_y + (peak - start_y) * math.sin(math.pi * 0.5 * t))
        if elapsed < rise + settle:
            t = (elapsed - rise) / settle
            eased = 0.5 - 0.5 * math.cos(math.pi * t)
            return round(peak + (hover - peak) * eased)
        return hover
    if start_y == 0 or elapsed >= drop:
        return 0
    if elapsed <= 0.0:
        return round(start_y)
    t = elapsed / drop
    eased = 0.5 - 0.5 * math.cos(math.pi * t)
    return round(start_y * (1.0 - eased))


class Pet:
    def __init__(self, root, path, x, y, show, renderer=None, scale=100):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", "#010203")
        badge = tk.Canvas(self.win, width=172, height=30, bg="#010203", highlightthickness=0, cursor="fleur")
        badge.pack()
        shade = "#fbf5e6"
        badge.create_rectangle(15, 0, 157, 30, fill=shade, outline="")
        badge.create_oval(0, 0, 30, 30, fill=shade, outline="")
        badge.create_oval(142, 0, 172, 30, fill=shade, outline="")
        self.name_label = badge.create_text(61, 15, fill="#895a42", font=("Segoe UI", 10, "bold"))
        self.speak_dot = badge.create_oval(7, 10, 17, 20, fill="#3ba55d", outline="", state="hidden")
        badge.create_line(110, 8, 110, 22, fill="#e1cfb9")
        self.count_label = badge.create_text(140, 15, fill="#895a42", font=("Segoe UI", 9, "bold"))
        self.badge = badge
        badge.bind("<ButtonPress-1>", self.start_drag)
        badge.bind("<B1-Motion>", self.drag)
        badge.bind("<ButtonRelease-1>", self.finish_drag)
        badge.bind("<ButtonRelease-3>", lambda _: show() if not self.game_mode else None)
        self.proc = None
        self.renderer = renderer
        self.renderer_id = uuid.uuid4().hex
        self.fallback = None
        self.root = root
        self.path = path
        self.x, self.y = x, y
        self.scale = scale
        self.width = round(WIDTH * scale / 100)
        self.height = round(HEIGHT * scale / 100)
        self.drag_enabled = True
        self.drag_origin = None
        self.on_move = None
        self.on_chat = None
        self.dragged = False
        self.seen_chat = set()
        self.chat_entries = []
        self.game_mode = False
        self.hit = tk.Toplevel(root)
        self.hit.overrideredirect(True)
        self.hit.attributes('-topmost', True)
        self.hit.attributes('-alpha', 0.01)
        self.hit.configure(bg='#000000', cursor='fleur')
        self.hit.bind('<ButtonPress-1>', self.start_drag)
        self.hit.bind('<B1-Motion>', self.drag)
        self.hit.bind('<ButtonRelease-1>', self.finish_drag)
        self.hit.bind('<ButtonRelease-3>', lambda _: show() if not self.game_mode else None)
        self.position_windows()
        self.count = None
        self.cursor = None
        self.toggles = None
        self.speaking = False
        self.afk = False
        self.bounce_y = 0
        self.bounce_active = False
        self.bounce_from = 0
        self.bounce_start = -1e9
        self.has_mic_layer = False
        if path:
            try:
                from pet_layers import has_mic_layer, read_document
                doc = read_document(path)
                self.has_mic_layer = has_mic_layer(doc) if doc else False
            except (OSError, ValueError, TypeError):
                self.has_mic_layer = False
        self.last = None
        if path and renderer:
            if not renderer.send("open", self.renderer_id, [str(path), x, y, scale]):
                self.placeholder()
            self.proc = renderer.proc
        elif path:
            cmd = [sys.executable, "--render"] if getattr(sys, "frozen", False) else [sys.executable, str(BASE / "render.py")]
            self.proc = subprocess.Popen([*cmd, str(path), str(x), str(y)], stdin=subprocess.PIPE, text=True,
                                          creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            self.placeholder()

    def position_windows(self):
        self.place_window(self.win, 172, 30, self.x + (self.width - 172)//2, self.y+self.height-2)
        self.place_window(self.hit, self.width, self.height, self.x, self.y)
        top = self.y - 4
        for _, window, bwidth, bheight in reversed(self.chat_entries):
            top -= bheight
            self.place_window(window, bwidth, bheight, self.x + (self.width - bwidth)//2, top)
            top -= 4
        if self.fallback:
            self.place_window(self.fallback, self.width, self.height, self.x, self.y)

    @staticmethod
    def place_window(window, width, height, x, y):
        if x >= 0 and y >= 0:
            window.geometry(f"{width}x{height}+{x}+{y}")
            return
        # Tk interprets negative offsets relative to the opposite screen edge.
        window.geometry(f"{width}x{height}+0+0")
        window.update_idletasks()
        user = C.windll.user32
        user.GetAncestor.argtypes = [W.HWND, W.UINT]
        user.GetAncestor.restype = W.HWND
        user.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
        user.SetWindowPos(user.GetAncestor(window.winfo_id(), 2), None, x, y, 0, 0, 0x0015)

    def start_drag(self, event):
        if not self.game_mode:
            self.bounce_y = 0
            self.bounce_active = False
            self.bounce_from = 0
            self.drag_origin = event.x_root - self.x, event.y_root - self.y
            self.drag_start = (self.x, self.y)
            self.dragged = False

    def drag(self, event):
        if self.game_mode or not self.drag_enabled or self.drag_origin is None:
            return
        x, y = event.x_root - self.drag_origin[0], event.y_root - self.drag_origin[1]
        if abs(x - self.drag_start[0]) + abs(y - self.drag_start[1]) > 3:
            self.dragged = True
        if self.dragged and (x, y) != (self.x, self.y):
            self.x, self.y = x, y
            self.position_windows()
            self.render(f"position {x} {y}")

    def finish_drag(self, _event):
        if self.drag_origin is not None:
            if self.dragged and self.on_move:
                self.on_move(self.x, self.y)
            elif not self.dragged and self.on_chat:
                self.on_chat()
        self.drag_origin = None

    def apply_click_through(self, window):
        window.update_idletasks()
        user = C.windll.user32
        user.GetAncestor.argtypes = [W.HWND, W.UINT]
        user.GetAncestor.restype = W.HWND
        hwnd = user.GetAncestor(window.winfo_id(), 2)
        get_style = user.GetWindowLongW
        get_style.argtypes = [W.HWND, C.c_int]
        set_style = user.SetWindowLongW
        set_style.argtypes = [W.HWND, C.c_int, C.c_long]
        style = get_style(hwnd, -20)
        set_style(hwnd, -20, (style | 0x20) if self.game_mode else (style & ~0x20))

    def set_game_mode(self, enabled):
        self.game_mode = enabled
        self.drag_origin = None
        self.apply_click_through(self.win)
        self.apply_click_through(self.hit)
        if self.fallback:
            self.apply_click_through(self.fallback)

    def placeholder(self):
        if self.fallback:
            return
        self.fallback = tk.Toplevel(self.root)
        self.fallback.overrideredirect(True)
        self.fallback.attributes("-topmost", True)
        self.fallback.configure(bg="#010203")
        self.fallback.attributes("-transparentcolor", "#010203")
        self.position_windows()
        self.icon = tk.Label(self.fallback, text="🐱", font=("Segoe UI Emoji", 50), bg="#010203", fg="#c5814b")
        self.icon.pack(side="bottom")
        self.apply_click_through(self.fallback)

    def render(self, line):
        if self.renderer and self.path:
            parts = line.split()
            command = line
            if parts[0] == "move":
                command = list(map(float, parts[1:]))
            elif parts[0] == "position":
                command = ["position", *map(int, parts[1:])]
            if not self.renderer.send("command", self.renderer_id, command):
                self.placeholder()
            return
        if self.proc:
            try:
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
            except OSError:
                self.placeholder()

    def update(self, info):
        from network import chat_messages
        for msg in chat_messages(info.get('chat')):
            if msg['id'] not in self.seen_chat:
                self.seen_chat.add(msg['id'])
                age = time.time() - msg['time']
                if -15 <= age < 15:
                    self.add_bubble(msg['text'], 15 - max(0, age), msg.get('bubble'))
        if self.proc and self.proc.poll() is not None:
            if not self.renderer:
                self.proc.stdin.close()
            self.proc = None
            self.placeholder()
        nick = info["nick"]
        self.badge.itemconfigure(self.name_label, text=nick if len(nick) <= 12 else nick[:11] + "…")
        self.badge.itemconfigure(self.count_label, text=str(info["count"]))
        cursor = info.get("cursor")
        toggles = info.get("toggles", 0)
        if type(toggles) is int and 0 <= toggles < 2**32 and toggles != self.toggles:
            if self.renderer and self.path:
                self.renderer.send("command", self.renderer_id, ["toggles", toggles])
            self.toggles = toggles
        if cursor and cursor != self.cursor:
            self.render(f"move {cursor[0]} {cursor[1]}")
            self.cursor = cursor
        speaking = bool(info.get("speaking", False))
        if speaking != self.speaking:
            self.speaking = speaking
            self.badge.itemconfigure(self.speak_dot, state="normal" if speaking else "hidden")
            if self.renderer and self.path:
                self.renderer.send("command", self.renderer_id, ["speaking", speaking])
        afk = bool(info.get("afk", False))
        if afk != self.afk:
            self.afk = afk
            if self.renderer and self.path:
                self.renderer.send("command", self.renderer_id, ["afk", afk])
        if self.count is not None and info['count'] != self.count and info['pose'] in ('left','right','mouse2'):
            self.render(info["pose"])
            if self.renderer and self.path:
                self.renderer.send("command", self.renderer_id, ["activity"])
            mask = info.get("effects", 0)
            if self.renderer and self.path and type(mask) is int and 0 < mask < 2**32:
                self.renderer.send("command", self.renderer_id, ["effects", mask])
            if self.fallback:
                self.icon.configure(text="😺")
                if self.last:
                    self.root.after_cancel(self.last)
                self.last = self.root.after(130, lambda: self.icon.configure(text="🐱"))
        self.count = info['count']

    def add_bubble(self, text, duration=15, bubble_info=None):
        bubble = tk.Toplevel(self.root)
        bubble.overrideredirect(True)
        bubble.attributes('-topmost', True)
        import webui
        from PIL import Image, ImageTk
        kind, *resolved = webui.resolve_bubble_render(bubble_info)
        bubble.attributes('-transparentcolor', '#010203')
        bubble.configure(bg='#010203')
        canvas = tk.Canvas(bubble, width=250, height=58, bg='#010203', highlightthickness=0, borderwidth=0)

        if kind == 'spec':
            from bubble_render import render_bubble_background
            spec = resolved[0]
            pt = max(9, round(spec['fontSize'] * 0.75))
            wrap_w = max(100, spec['maxWidth'] - 2 * spec['padX'])
            text_id = canvas.create_text(
                0, 0, text=text, width=wrap_w, justify='center', anchor='nw',
                fill=spec['textColor'], font=('Segoe UI', pt),
            )
            bbox = canvas.bbox(text_id)
            text_w = min(wrap_w, max(40, (bbox[2] - bbox[0]) if bbox else 40))
            text_h = max(18, min(190, (bbox[3] - bbox[1]) if bbox else 18))
            img, (tx, ty, tw, th) = render_bubble_background(spec, text_w, text_h, opaque_chroma='#010203')
            bwidth, bheight = img.width, img.height
            canvas.config(width=bwidth, height=bheight)
            canvas.itemconfigure(text_id, anchor='n')
            canvas.coords(text_id, tx + tw // 2, ty + max(0, (th - text_h) // 2))
            bubble._bg_image = ImageTk.PhotoImage(img)
            bg_id = canvas.create_image(0, 0, anchor='nw', image=bubble._bg_image)
            canvas.tag_lower(bg_id)
        else:
            background, color = resolved
            bwidth = 250
            text_id = canvas.create_text(
                125, 0, text=text, width=200, justify='center', anchor='n',
                fill=color, font=('Segoe UI', 10),
            )
            bbox = canvas.bbox(text_id)
            text_h = (bbox[3] - bbox[1]) if bbox else 18
            bheight = max(58, min(210, text_h + 28))
            canvas.config(height=bheight)
            canvas.coords(text_id, 125, max(10, (bheight - 8 - text_h) // 2))
            if background.is_file():
                try:
                    bubble._bg_image = ImageTk.PhotoImage(
                        Image.open(background).convert('RGBA').resize((250, bheight), Image.Resampling.LANCZOS)
                    )
                    bg_id = canvas.create_image(0, 0, anchor='nw', image=bubble._bg_image)
                    canvas.tag_lower(bg_id)
                except (OSError, ValueError):
                    pass

        canvas.pack(fill='both', expand=True)
        self.chat_entries.append((time.monotonic() + duration, bubble, bwidth, bheight))
        while len(self.chat_entries) > 3:
            self.chat_entries.pop(0)[1].destroy()
        self.position_windows()
        self.root.after(max(1, int(duration * 1000)), lambda: self.expire_bubble(bubble))

    def expire_bubble(self, bubble):
        self.chat_entries = [(end, win, w, h) for end, win, w, h in self.chat_entries if win != bubble]
        try:
            if bubble.winfo_exists():
                bubble.destroy()
            if self.win.winfo_exists():
                self.position_windows()
        except tk.TclError:
            pass

    def close(self):
        for _, bubble, _, _ in self.chat_entries:
            bubble.destroy()
        self.hit.destroy()
        if self.last:
            self.root.after_cancel(self.last)
        if self.renderer and self.path:
            self.renderer.send("remove", self.renderer_id)
        elif self.proc:
            self.proc.terminate()
            self.proc.stdin.close()
        if self.fallback:
            self.fallback.destroy()
        self.win.destroy()


class App:
    def __init__(self, root):
        self.root = root
        root.title("BongoCat · Комната")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.client = self.relay = self.raw = None
        self.gamepad = None
        self.share = self.desktop = self.tray = None
        self.renderer = SharedRenderer()
        self.native_renderer = SharedRenderer(native=True)
        self.sprite_renderer = SharedRenderer(native="sprite")
        self.native_renderer_failed = False
        self.sprite_renderer_failed = False
        self.saved_room = self.read_room()
        self.settings_path = LIBRARY.with_name("settings.json")
        self.saved_settings = preferences.load(self.settings_path)
        positions = self.saved_settings.get("positions")
        self.saved_positions = positions if isinstance(positions, dict) else {}
        self.settings_save_job = None
        self.click_count = self.read_click_count()
        self.count_dirty = False
        self.count_last_saved = time.monotonic()
        self.game_mode = preferences.boolean(self.saved_settings, "game_mode", False)
        self.drag_enabled = preferences.boolean(self.saved_settings, "drag_enabled", True)
        self.pets_visible = preferences.boolean(self.saved_settings, "visible", True)
        self.next_topmost = 0.0
        self.f9_down = False
        self.opacity = preferences.integer(self.saved_settings, "opacity", 100, 10, 100)
        self.pet_scale = preferences.integer(self.saved_settings, "scale", 100, 50, 200)
        self.mic_enabled = preferences.boolean(self.saved_settings, "mic_enabled", False)
        self.mic_device = preferences.integer(self.saved_settings, "mic_device", -1, -1, 64)
        self.mic_threshold = preferences.integer(self.saved_settings, "mic_threshold", 18, 1, 100)
        raw_mic_mode = self.saved_settings.get("mic_mode")
        self.mic_mode = raw_mic_mode if raw_mic_mode in ("vad", "ptt") else "vad"
        self.mic_hotkey = preferences.string(self.saved_settings, "mic_hotkey", "", 24)
        self.mic_muted = preferences.boolean(self.saved_settings, "mic_muted", False)
        self.mic_bounce = preferences.boolean(self.saved_settings, "mic_bounce", True)
        self.discord_rpc_enabled = preferences.boolean(self.saved_settings, "discord_rpc_enabled", False)
        self.discord_client_id = preferences.string(self.saved_settings, "discord_client_id", "", 24)
        from internet_room import normalize_broker, normalize_custom_broker
        self.internet_broker = normalize_broker(preferences.string(self.saved_settings, "internet_broker", "auto", 24))
        self.custom_broker = normalize_custom_broker(self.saved_settings.get("custom_broker"))
        self.mic_hotkey_down = False
        self.last_own_activity = time.monotonic()
        self.own_afk_config = None
        self.last_sent_speaking = False
        self.last_sent_afk = False
        from voice_input import VoiceMonitor
        from discord_rpc import DiscordRPC
        self.voice = VoiceMonitor()
        self.discord = DiscordRPC()
        self.apply_voice_config()
        self.apply_discord_config()
        self.members = []
        self.asset_errors = set()
        self.pets = {}
        self.chat_input_window = None
        self.models = {}
        self.model_ids = {}
        self.identities = {}
        self.hidden_models = set(self.saved_settings.get("hidden_models", []))
        for path in model_paths():
            if str(path.resolve()) in self.hidden_models:
                continue
            try:
                self.register(path)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue
        self.pending = queue.Queue()
        self.generation = 0
        self.slots = {}
        default_nick = preferences.string(self.saved_room, "nick", os.environ.get("USERNAME", "Игрок")[:20], 48)
        self.nick = tk.StringVar(value=preferences.string(self.saved_settings, "nick", default_nick, 48))
        saved_model = self.saved_settings.get("model")
        self.model = tk.StringVar(value=saved_model if isinstance(saved_model, str) and saved_model in self.models else next(iter(self.models), "Кот"))
        saved_mode = self.saved_settings.get("mode")
        self.transport = tk.StringVar(value=saved_mode if saved_mode in (INTERNET, LOCAL) else INTERNET)
        self.address = tk.StringVar(value=preferences.string(self.saved_settings, "address", "", 200))
        self.code = tk.StringVar(value=preferences.string(self.saved_settings, "code", "", 512))
        for variable in (self.nick, self.model, self.transport, self.address, self.code):
            variable.trace_add("write", self.schedule_settings_save)
        self.status = tk.StringVar(value="Создайте комнату или вставьте приглашение друга.")
        box = ttk.Frame(root, padding=16)
        box.pack()
        self.address_label = ttk.Label(box, text="Адрес и порт")
        self.code_label = ttk.Label(box, text="Приглашение")
        for row, label in enumerate((ttk.Label(box,text="Имя"),ttk.Label(box,text="Персонаж"),
                                     self.address_label,self.code_label,ttk.Label(box,text="Соединение"))):
            label.grid(row=row,column=0,sticky="w",padx=(0,12),pady=4)
        self.mode = ttk.Combobox(box, textvariable=self.transport, values=[INTERNET, LOCAL],
                                 state="readonly", width=27)
        self.mode.grid(row=4, column=1, sticky="ew")
        self.mode.bind("<<ComboboxSelected>>", self.mode_changed)
        self.fields = []
        for row,var in ((0,self.nick),(2,self.address),(3,self.code)):
            field = ttk.Entry(box,textvariable=var,width=29)
            field.grid(row=row,column=1,sticky="ew",pady=4)
            self.fields.append(field)
        self.combo = ttk.Combobox(box,textvariable=self.model,values=list(self.models) or ["Кот"],state="readonly",width=27)
        self.combo.grid(row=1,column=1)
        self.pick = ttk.Button(box,text="Открыть модель…",command=self.choose)
        self.pick.grid(row=1,column=2,padx=(6,0))
        bar = ttk.Frame(box)
        bar.grid(row=5,column=0,columnspan=3,sticky="w",pady=10)
        self.create = ttk.Button(bar,text="Создать комнату",command=lambda:self.connect(True))
        self.join = ttk.Button(bar,text="Войти",command=lambda:self.connect(False))
        self.leave = ttk.Button(bar,text="Выйти",command=self.disconnect)
        self.copy = ttk.Button(bar,text="Копировать приглашение",command=self.invite)
        for b in (self.create,self.join,self.leave,self.copy):
            b.pack(side="left",padx=(0,4))
        ttk.Label(box,textvariable=self.status,wraplength=460).grid(row=6,column=0,columnspan=3,sticky="w")
        self.mode_changed(clear_code=False)
        self.controls(False)
        root.update_idletasks()
        root.after(30,self.tick)

    def schedule_settings_save(self, *_):
        if self.settings_save_job is not None:
            self.root.after_cancel(self.settings_save_job)
        self.settings_save_job = self.root.after(350, self.save_settings)

    def save_settings(self):
        self.settings_save_job = None
        data = dict(nick=self.nick.get(), model=self.model.get(), mode=self.transport.get(),
                    address=self.address.get(), code=self.code.get(), opacity=self.opacity,
                    scale=self.pet_scale, visible=self.pets_visible, game_mode=self.game_mode,
                    drag_enabled=self.drag_enabled, positions=self.saved_positions,
                    hidden_models=sorted(self.hidden_models),
                    mic_enabled=self.mic_enabled, mic_device=self.mic_device,
                    mic_threshold=self.mic_threshold, mic_mode=self.mic_mode,
                    mic_hotkey=self.mic_hotkey, mic_muted=self.mic_muted,
                    mic_bounce=self.mic_bounce,
                    discord_rpc_enabled=self.discord_rpc_enabled,
                    discord_client_id=self.discord_client_id,
                    internet_broker=self.internet_broker,
                    custom_broker=self.custom_broker)
        try:
            preferences.save(self.settings_path, data)
        except OSError:
            self.status.set("Не удалось сохранить настройки.")

    def remember_position(self, key, x, y):
        self.saved_positions[key] = [x, y]
        self.schedule_settings_save()

    def reset_positions(self):
        self.saved_positions.clear()
        area = cursor_monitor_work_area()
        ordered = sorted(self.pets.items(), key=lambda item: self.slots[item[0]])
        for (_, pet), (x, y) in zip(ordered, reset_layout(area, [pet for _, pet in ordered])):
            pet.x, pet.y = x, y
            pet.drag_origin = None
            pet.bounce_y = 0
            pet.bounce_active = False
            pet.bounce_from = 0
            pet.position_windows()
            pet.render(f"position {pet.x} {pet.y}")
            self.saved_positions[pet.position_key] = [pet.x, pet.y]
        self.save_settings()

    def register(self, path):
        from model_share import model_key
        identity = model_key(path)
        key = f"{path.name.removesuffix('.model3.json')} · {identity[:8]}"
        self.models.setdefault(key, path)
        self.model_ids.setdefault(identity, path)
        self.identities[path] = identity
        return key

    def select_model(self, path):
        self.hidden_models.discard(str(path.resolve()))
        key = self.register(path)
        try:
            LIBRARY.parent.mkdir(parents=True, exist_ok=True)
            registered = [str(path) for path in self.models.values() if not path.is_relative_to(MODELS)]
            LIBRARY.write_text(json.dumps(registered, ensure_ascii=False), encoding="utf-8")
        except OSError:
            self.status.set("Модель добавлена только для текущего запуска.")
        self.combo.configure(values=list(self.models))
        self.model.set(key)

    def choose(self):
        s=filedialog.askopenfilename(filetypes=[("Live2D","*.model3.json")])
        if s:
            p=Path(s)
            try:
                self.select_model(p)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                self.status.set(f"Ошибка модели: {exc}")
                return

    def mode_changed(self, event=None, *, clear_code=True):
        online = self.transport.get() == INTERNET
        for widget in (self.address_label, self.fields[1]):
            widget.grid_remove() if online else widget.grid()
        self.code_label.configure(text="Приглашение" if online else "Код комнаты")
        if clear_code:
            self.code.set("")
        self.status.set("Создайте комнату или вставьте приглашение друга." if online
                        else "Создайте комнату или введите адрес и код друга.")

    def controls(self, busy):
        for w in [*self.fields,self.create,self.join,self.pick]:
            w.configure(state="disabled" if busy else "normal")
        if self.relay:
            self.fields[1].configure(state="normal")
        self.mode.configure(state="disabled" if busy else "readonly")
        self.combo.configure(state="disabled" if busy else "readonly")
        self.leave.configure(state="normal" if busy else "disabled")
        self.copy.configure(state="normal" if self.client else "disabled")

    def connect(self, hosting):
        self.open_room(hosting)

    def read_click_count(self):
        try:
            count = json.loads(LIBRARY.with_name("count.json").read_text("utf-8"))["count"]
            return count if type(count) is int and 0 <= count < 2**53 else 0
        except (OSError, ValueError, TypeError, KeyError):
            return 0

    def save_click_count(self):
        if not self.count_dirty:
            return
        path = LIBRARY.with_name("count.json")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(json.dumps({"count": self.click_count}), "utf-8")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            self.count_dirty = False
            self.count_last_saved = time.monotonic()
        except OSError as exc:
            self.status.set(f"Не удалось сохранить счётчик: {exc}")

    def read_room(self):
        try:
            data = json.loads(LIBRARY.with_name("room.json").read_text("utf-8"))
            return data if isinstance(data, dict) and data.get("mode") in (INTERNET, LOCAL) else {}
        except (OSError, ValueError):
            return {}

    def restore_room(self):
        if not self.saved_room or self.client or self.leave.cget("state") == "normal":
            return
        self.transport.set(self.saved_room["mode"])
        if isinstance(self.saved_room.get("nick"), str):
            self.nick.set(self.saved_room["nick"])
        model = self.saved_room.get("model")
        if isinstance(model, str) and model in self.models:
            self.model.set(model)
        self.mode_changed()
        self.open_room(True, self.saved_room.copy())

    def save_room(self, data):
        self.saved_room = data
        path = LIBRARY.with_name("room.json")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(json.dumps(data), "utf-8")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError as exc:
            self.status.set(f"Комната открыта, но не удалось сохранить её для перезапуска: {exc}")

    def open_room(self, hosting, saved=None):
        from network import Relay, Client
        from diagnostics import event, error_details
        nick, model = self.nick.get().strip(), self.model.get()
        if model in self.models:
            model = self.identities[self.models[model]]
        addr, code = self.address.get().strip(), self.code.get().strip()
        online = self.transport.get() == INTERNET
        if not hosting and not code:
            self.status.set("Введите приглашение друга." if online else "Введите код комнаты.")
            return
        if not nick:
            self.status.set("Введите имя.")
            return
        self.controls(True)
        self.status.set("Подключение…")
        event("room_connect_requested", transport="internet" if online else "lan", host=hosting)
        self.generation += 1
        gen=self.generation
        saved = saved or {}
        count = self.click_count
        def start():
            relay=client=None
            try:
                if online:
                    from internet_room import InternetClient
                    client=InternetClient(nick,model,invite=None if hosting else code,
                                          host_credentials=saved.get("credentials"), count=count,
                                          broker=self.internet_broker,
                                          custom_broker=self.custom_broker)
                elif hosting:
                    relay=Relay(port=saved.get("port", 0), code=saved.get("code"))
                    host,port,key="127.0.0.1",relay.port,relay.code
                else:
                    host,p=addr.rsplit(":",1)
                    port,key=int(p),code
                if not online:
                    client=Client(host,port,key,nick,model,count=count)
                self.pending.put((gen,relay,client,None,hosting))
            except Exception as exc:
                event("room_connect_error", **error_details(exc))
                if relay: relay.close()
                self.pending.put((gen,None,None,str(exc),hosting))
        threading.Thread(target=start,daemon=True).start()

    def invite(self):
        self.root.clipboard_clear()
        online = self.transport.get() == INTERNET
        self.root.clipboard_append(self.code.get() if online else f"{self.address.get()}   Код: {self.code.get()}")
        self.status.set("Приглашение скопировано.")

    def show(self):
        if self.desktop:
            self.desktop.show()
            return
        self.root.deiconify()
        self.root.lift()

    def show_pet_menu(self):
        if self.tray and getattr(self.tray, "window", None):
            self.root.after(0, self.tray.menu)
        else:
            self.show()

    def set_game_mode(self, enabled):
        self.game_mode = bool(enabled)
        self.schedule_settings_save()
        for pet in self.pets.values():
            pet.set_game_mode(self.game_mode)

    def apply_pet_options(self, pet):
        pet.drag_enabled = self.drag_enabled
        pet.set_game_mode(self.game_mode)
        pet.win.attributes("-alpha", self.opacity / 100)
        if pet.renderer and pet.path:
            pet.renderer.send("command", pet.renderer_id, ["opacity", self.opacity])
            pet.renderer.send("command", pet.renderer_id, ["visible", self.pets_visible])
        if pet.fallback:
            pet.fallback.attributes("-alpha", self.opacity / 100)
        if self.pets_visible:
            pet.win.deiconify()
            pet.hit.deiconify()
            if pet.fallback:
                pet.fallback.deiconify()
        else:
            pet.win.withdraw()
            pet.hit.withdraw()
            if pet.fallback:
                pet.fallback.withdraw()
        for _, bubble, *_ in pet.chat_entries:
            bubble.deiconify() if self.pets_visible else bubble.withdraw()

    def set_opacity(self, value):
        self.opacity = value
        self.schedule_settings_save()
        for pet in self.pets.values():
            self.apply_pet_options(pet)

    def toggle_visible(self):
        self.pets_visible = not self.pets_visible
        self.schedule_settings_save()
        for pet in self.pets.values():
            self.apply_pet_options(pet)

    def set_scale(self, value):
        if value == self.pet_scale:
            return
        self.pet_scale = value
        self.schedule_settings_save()
        for uid, old in list(self.pets.items()):
            path, x, y = old.path, old.x, old.y
            old.close()
            self.pets[uid] = Pet(self.root, path, x, y, self.show_pet_menu, self.renderer_for(path), value)
            self.apply_pet_options(self.pets[uid])
        self.display(self.members)

    def restart(self):
        if getattr(sys, "frozen", False):
            cmd = [sys.executable]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve())]
        subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW)
        self.quit()

    def renderer_for(self, path):
        if path and not self.sprite_renderer_failed and (BASE / "sprite_worker.exe").is_file():
            try:
                sprite = Path(path).parent / "bongoparty-sprite.json"
                if sprite.is_file() and json.loads(sprite.read_text("utf-8")).get("frames"):
                    return self.sprite_renderer
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        builtin = MODELS / "standard" / "cat.model3.json"
        if (not self.native_renderer_failed and path and Path(path).resolve() == builtin.resolve()
                and (BASE / "party_worker.exe").is_file()
                and not (builtin.parent / "bongoparty.layers.json").exists()):
            return self.native_renderer
        return self.renderer

    def apply_voice_config(self):
        self.voice.configure(
            enabled=self.mic_enabled,
            device_id=self.mic_device,
            threshold=self.mic_threshold,
            muted=self.mic_muted,
        )

    def apply_discord_config(self):
        self.discord.configure(self.discord_rpc_enabled, self.discord_client_id)

    def toggle_mic_mute(self):
        self.mic_muted = not self.mic_muted
        self.voice.set_muted(self.mic_muted)
        self.schedule_settings_save()

    @staticmethod
    def _hotkey_vk(code):
        if not isinstance(code, str) or not code:
            return None
        if code.startswith("vk:"):
            try:
                vk = int(code[3:])
                return vk if 1 <= vk <= 254 else None
            except ValueError:
                return None
        if code.startswith("mouse:"):
            return {"0": 0x01, "1": 0x04, "2": 0x02, "3": 0x05, "4": 0x06}.get(code[6:])
        return None

    def hotkey_pressed(self, code):
        vk = self._hotkey_vk(code)
        if vk is None:
            return False
        try:
            return bool(C.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        except OSError:
            return False

    def tap(self, pose, code=""):
        self.last_own_activity = time.monotonic()
        if self.client:
            try:
                from pet_layers import matching
                kind = "key" if pose == "left" else "mouse"
                mask = sum(1 << i for i, layer in enumerate(getattr(self, "effect_layers", []))
                           if matching(layer, kind, code))
                self.toggle_state ^= mask & self.toggle_mask
                self.client.tap(pose, mask, self.toggle_state)
                self.click_count = min(self.click_count + 1, 2**53 - 1)
                self.count_dirty = True
            except OSError: pass

    def display(self, members):
        self.members = members
        active = {p["id"] for p in members}
        for uid in set(self.pets) - active:
            self.pets.pop(uid).close()
            del self.slots[uid]
        area = W.RECT()
        C.windll.user32.SystemParametersInfoW(48, 0, C.byref(area), 0)
        for p in members:
            uid = p["id"]
            position_key = getattr(self.pets.get(uid), "position_key", None)
            if position_key is None:
                base_key = preferences.position_key(p, self.client.id)
                position_key = base_key
                used_keys = {getattr(pet, "position_key", None) for pet in self.pets.values()}
                suffix = 2
                while position_key in used_keys:
                    position_key = f"{base_key}-{suffix}"
                    suffix += 1
            path = self.model_ids.get(p["model"])
            if not path and self.share and uid != self.client.id and p["model"] not in self.asset_errors:
                self.share.want(uid, p["model"])
            if uid not in self.pets:
                slot = next(i for i in range(len(self.pets) + 1) if i not in self.slots.values())
                columns = max(1, (area.right - area.left - 8) // WIDTH)
                row, column = divmod(slot, columns)
                x = max(area.left, area.right - WIDTH * (column + 1) - 8)
                y = max(area.top, area.bottom - (HEIGHT + 28) * (row + 1))
                saved_position = preferences.position(self.saved_positions, position_key)
                if saved_position:
                    metrics = C.windll.user32.GetSystemMetrics
                    left, top = metrics(76), metrics(77)
                    right, bottom = left + metrics(78), top + metrics(79)
                    sx, sy = saved_position
                    if left - WIDTH < sx < right and top - HEIGHT < sy < bottom:
                        x, y = sx, sy
                self.pets[uid] = Pet(self.root, path, x, y, self.show_pet_menu, self.renderer_for(path), self.pet_scale)
                self.apply_pet_options(self.pets[uid])
                self.slots[uid] = slot
            elif self.pets[uid].path != path:
                previous = self.pets[uid]
                previous.close()
                self.pets[uid] = Pet(self.root, path, previous.x, previous.y, self.show_pet_menu, self.renderer_for(path), self.pet_scale)
                self.apply_pet_options(self.pets[uid])
            self.pets[uid].position_key = position_key
            self.pets[uid].on_move = lambda x, y, key=position_key: self.remember_position(key, x, y)
            self.pets[uid].on_chat = lambda p=self.pets[uid]: self.ask_chat(p)
            self.pets[uid].update(p)

    def close_chat_input(self):
        if self.chat_input_window is not None:
            win = self.chat_input_window
            self.chat_input_window = None
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass

    def ask_chat(self, pet=None):
        if not self.client or self.game_mode:
            return
        self.close_chat_input()
        if pet is None:
            pet = self.pets.get(getattr(self.client, "id", None)) or next(iter(self.pets.values()), None)
        if pet is None:
            return

        import webui
        from PIL import Image, ImageTk
        kind, *resolved = webui.resolve_bubble_render(None)
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes('-topmost', True)
        win.attributes('-transparentcolor', '#010203')
        win.configure(bg='#010203')

        canvas = tk.Canvas(win, width=250, height=58, bg='#010203', highlightthickness=0, borderwidth=0)
        canvas.pack(fill='both', expand=True)

        spec = resolved[0] if kind == 'spec' else None
        src_bg = None
        if spec is not None:
            from bubble_render import render_bubble_background
            color = spec['textColor']
            entry_bg = spec['bg']
            pt = max(9, round(spec['fontSize'] * 0.75))
            wrap_w = max(120, min(260, spec['maxWidth'] - 2 * spec['padX']))
        else:
            background, color = resolved
            entry_bg = '#fcf5e6'
            pt = 10
            wrap_w = 204
            if background.is_file():
                try:
                    src_bg = Image.open(background).convert('RGBA')
                    r, g, b, a = src_bg.getpixel((src_bg.width // 2, src_bg.height // 2))
                    if a > 0:
                        entry_bg = f'#{r:02x}{g:02x}{b:02x}'
                except (OSError, ValueError):
                    src_bg = None

        text_widget = tk.Text(
            win, wrap='word', bg=entry_bg, fg=color, insertbackground=color,
            font=('Segoe UI', pt), relief='flat', borderwidth=0, highlightthickness=0, undo=False,
        )
        text_widget.tag_configure('center', justify='center')
        line_h = max(18, round(pt * 1.45))
        last_layout = {'dims': None}

        def layout(_event=None):
            if not win.winfo_exists():
                return
            raw = text_widget.get('1.0', 'end-1c')
            trimmed = raw[:180]
            if trimmed.count('\n') > 5:
                trimmed = '\n'.join(trimmed.split('\n')[:6])
            if trimmed != raw:
                text_widget.delete('1.0', 'end')
                text_widget.insert('1.0', trimmed)
            text_widget.tag_add('center', '1.0', 'end')

            try:
                count = text_widget.count('1.0', 'end-1c', 'displaylines')
                lines = int(count[0]) if count else len(trimmed.split('\n'))
            except (tk.TclError, TypeError, ValueError):
                lines = len(trimmed.split('\n'))
            lines = max(1, min(6, lines))
            inner_h = max(line_h, min(140, lines * line_h + 2))
            if last_layout['dims'] == inner_h:
                return
            last_layout['dims'] = inner_h

            canvas.delete('bg')
            if spec is not None:
                img, (tx, ty, tw, th) = render_bubble_background(spec, wrap_w, inner_h, opaque_chroma='#010203')
                bw, bh = img.width, img.height
                canvas.config(width=bw, height=bh)
                win._bubble_image = ImageTk.PhotoImage(img)
                canvas.create_image(0, 0, anchor='nw', image=win._bubble_image, tags='bg')
                text_widget.place(x=tx, y=ty + max(0, (th - inner_h) // 2), width=tw, height=inner_h)
            else:
                bw = 250
                bh = max(58, min(190, inner_h + 28))
                canvas.config(width=bw, height=bh)
                if src_bg is not None:
                    win._bubble_image = ImageTk.PhotoImage(src_bg.resize((bw, bh), Image.Resampling.LANCZOS))
                    canvas.create_image(0, 0, anchor='nw', image=win._bubble_image, tags='bg')
                else:
                    canvas.create_rectangle(6, 4, bw - 6, bh - 10, fill=entry_bg, outline=color, tags='bg')
                text_widget.place(x=23, y=max(10, (bh - 8 - inner_h) // 2), width=204, height=inner_h)

            bubbles_h = sum(h + 4 for _, _, _, h in pet.chat_entries)
            Pet.place_window(
                win, bw, bh,
                pet.x + (pet.width - bw) // 2,
                pet.y - 4 - bubbles_h - bh,
            )

        def submit(_event=None):
            text = text_widget.get('1.0', 'end-1c')
            self.close_chat_input()
            if text.strip():
                try:
                    self.client.chat(text, bubble=webui.bubble_payload())
                except (ValueError, ConnectionError, queue.Full) as error:
                    self.status.set(str(error))
            return 'break'

        def newline(_event=None):
            raw = text_widget.get('1.0', 'end-1c')
            if raw.count('\n') < 5 and len(raw) < 180:
                text_widget.insert('insert', '\n')
                layout()
            return 'break'

        text_widget.bind('<Return>', submit)
        text_widget.bind('<Shift-Return>', newline)
        text_widget.bind('<KeyRelease>', layout)
        text_widget.bind('<Escape>', lambda _e: self.close_chat_input())
        win.bind('<FocusOut>', lambda _e: self.root.after(50, lambda: self.close_chat_input() if win.winfo_exists() and win.focus_get() is None else None))

        self.chat_input_window = win
        layout()
        win.focus_force()
        text_widget.focus_set()

    def clear(self):
        self.close_chat_input()
        for pet in self.pets.values(): pet.close()
        self.pets.clear()
        self.slots.clear()
        self.renderer.close()
        self.native_renderer.close()
        self.sprite_renderer.close()

    def tick(self):
        if self.count_dirty and time.monotonic() - self.count_last_saved >= 1:
            self.save_click_count()
        try:
            while not self.pending.empty():
                gen,r,c,error,hosting=self.pending.get_nowait()
                if gen!=self.generation:
                    if c: c.close()
                    if r: r.close()
                    continue
                if error:
                    self.disconnect(error)
                    continue
                self.relay,self.client=r,c
                from model_share import ModelShare
                own_path = self.models.get(self.model.get())
                own_key = self.identities.get(own_path, self.model.get())
                self.share = ModelShare(c, own_key, own_path, LIBRARY.parent / "received")
                if r:
                    self.address.set(f"{lan_ip()}:{r.port}")
                    self.code.set(r.code)
                if self.transport.get() == INTERNET:
                    self.code.set(c.invite)
                from pet_layers import read_document
                own_doc = read_document(own_path) if own_path else None
                self.effect_layers = own_doc.get("layers", []) if own_doc else []
                self.own_afk_config = own_doc.get("afk") if own_doc else None
                self.last_own_activity = time.monotonic()
                self.last_sent_speaking = False
                self.last_sent_afk = False
                self.toggle_mask = sum(1 << i for i, layer in enumerate(self.effect_layers) if layer["mode"] == "toggle")
                self.toggle_state = 0
                self.raw=RawInput(self.root,self.tap)
                try:
                    self.gamepad = GamepadInput()
                except Exception:
                    self.gamepad = None
                self.controls(True)
                broker_label = getattr(c, "broker_name", "") if self.transport.get() == INTERNET else ""
                if broker_label:
                    self.status.set(f"Вы в комнате ({broker_label}). Скопируйте приглашение, чтобы позвать друга.")
                else:
                    self.status.set("Вы в комнате. Скопируйте приглашение, чтобы позвать друга.")
                if hosting:
                    data = {"mode": self.transport.get(), "nick": self.nick.get(), "model": self.model.get()}
                    if r:
                        data.update(port=r.port, code=r.code)
                    else:
                        data["credentials"] = c.host_credentials
                    self.save_room(data)
            if self.raw and self.client:
                if self.gamepad:
                    try:
                        for _ in range(self.gamepad.poll()):
                            self.tap("left")
                    except Exception:
                        self.gamepad.close()
                        self.gamepad = None
                if self.tray and not self.tray.hotkey_registered:
                    pressed = bool(C.windll.user32.GetAsyncKeyState(0x78) & 0x8000)
                    if pressed and not self.f9_down:
                        self.toggle_visible()
                    self.f9_down = pressed
                position = self.raw.sample_cursor()
                if position is not None:
                    self.last_own_activity = time.monotonic()
                    self.client.move(*position)
            now = time.monotonic()
            # Voice hotkey (Mute toggle in VAD mode, held key in Push-to-Talk mode)
            if self.mic_enabled:
                down = self.hotkey_pressed(self.mic_hotkey)
                if self.mic_mode == "vad":
                    if down and not self.mic_hotkey_down:
                        self.toggle_mic_mute()
                    self.voice.set_muted(self.mic_muted)
                else:
                    effective_muted = self.mic_muted or (bool(self.mic_hotkey) and not down)
                    self.voice.set_muted(effective_muted)
                self.mic_hotkey_down = down
            else:
                self.mic_hotkey_down = False
            speaking_now = self.mic_enabled and self.voice.speaking
            if speaking_now:
                self.last_own_activity = now
            afk_cfg = self.own_afk_config
            afk_now = bool(
                afk_cfg and afk_cfg.get("enabled") and afk_cfg.get("frames")
                and (now - self.last_own_activity >= afk_cfg.get("delay", 15) * 60)
            )
            if self.client and (speaking_now != self.last_sent_speaking or afk_now != self.last_sent_afk):
                if hasattr(self.client, "set_presence"):
                    self.client.set_presence(speaking=speaking_now, afk=afk_now)
                self.last_sent_speaking = speaking_now
                self.last_sent_afk = afk_now
            # Small jump and hover in air while speaking, smoothly lower back down when silent
            if self.pets_visible:
                for pet in self.pets.values():
                    want_bounce = self.mic_bounce and pet.speaking and pet.drag_origin is None
                    if want_bounce != pet.bounce_active:
                        pet.bounce_active = want_bounce
                        pet.bounce_from = pet.bounce_y
                        pet.bounce_start = now
                    target_by = voice_bounce_offset(pet.bounce_active, now - pet.bounce_start, pet.bounce_from, pet.scale)
                    if target_by != pet.bounce_y:
                        pet.bounce_y = target_by
                        pet.render(f"position {pet.x} {pet.y + pet.bounce_y}")
            # Discord Rich Presence update
            from network import ROOM_LIMIT
            self.discord.update_activity(
                connected=self.client is not None,
                count=len(self.pets),
                max_players=ROOM_LIMIT,
                clicks=self.click_count,
            )
            if self.pets_visible and now >= self.next_topmost:
                from topmost import ensure_topmost
                user = C.windll.user32
                user.GetAncestor.argtypes = [W.HWND, W.UINT]
                user.GetAncestor.restype = W.HWND
                for pet in self.pets.values():
                    ensure_topmost(user.GetAncestor(pet.win.winfo_id(), 2))
                    ensure_topmost(user.GetAncestor(pet.hit.winfo_id(), 2))
                    if pet.fallback:
                        ensure_topmost(user.GetAncestor(pet.fallback.winfo_id(), 2))
                self.next_topmost = now + .25
            native_pets = [pet for pet in self.pets.values() if pet.renderer is self.native_renderer]
            if (native_pets and not self.native_renderer_failed and
                    (not self.native_renderer.proc or self.native_renderer.proc.poll() is not None)):
                self.native_renderer_failed = True
                for uid, pet in list(self.pets.items()):
                    if pet.renderer is self.native_renderer:
                        pet.close()
                        self.pets[uid] = Pet(self.root, pet.path, pet.x, pet.y, self.show_pet_menu,
                                             self.renderer, self.pet_scale)
                        self.apply_pet_options(self.pets[uid])
                self.status.set("Нативный рендер завершился. Включён совместимый режим.")
                self.display(self.members)
            sprite_pets = [pet for pet in self.pets.values() if pet.renderer is self.sprite_renderer]
            if (sprite_pets and not self.sprite_renderer_failed and
                    (not self.sprite_renderer.proc or self.sprite_renderer.proc.poll() is not None)):
                self.sprite_renderer_failed = True
                for uid, pet in list(self.pets.items()):
                    if pet.renderer is self.sprite_renderer:
                        pet.close()
                        self.pets[uid] = Pet(self.root, pet.path, pet.x, pet.y, self.show_pet_menu,
                                             self.renderer, self.pet_scale)
                        self.apply_pet_options(self.pets[uid])
                self.status.set("Рендер Джейн завершился. Включён совместимый режим.")
                self.display(self.members)
            for _ in range(120):
                if not self.client: break
                try: typ,data=self.client.events.get_nowait()
                except queue.Empty: break
                if typ=='state': self.display(data)
                elif typ=='error':
                    from diagnostics import event
                    event("room_network_error")
                    self.disconnect(str(data))
            while self.share:
                try:
                    kind, (key, value) = self.share.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "ready":
                    self.model_ids[key] = value
                    self.display(self.members)
                elif kind == "retry":
                    self.status.set(value)
                elif kind == "error":
                    self.asset_errors.add(key)
                    self.status.set(f"Модель друга: {value}")
        except Exception as exc:
            from diagnostics import event, error_details
            event("room_runtime_error", **error_details(exc))
            self.disconnect(str(exc))
        self.root.after(25,self.tick)

    def disconnect(self, message="Вы вышли из комнаты."):
        from diagnostics import event
        if self.client or self.relay:
            event("room_disconnected", requested=message == "Вы вышли из комнаты.")
        self.save_click_count()
        self.generation+=1
        if self.raw: self.raw.close()
        self.raw=None
        if self.gamepad:
            self.gamepad.close()
            self.gamepad = None
        if self.share:
            self.share.close()
            self.share = None
        self.members = []
        self.asset_errors.clear()
        client,relay=self.client,self.relay
        self.client=self.relay=None
        self.clear()
        if client: client.close()
        if relay: relay.close()
        self.controls(False)
        self.status.set(message)

    def quit(self):
        self.disconnect()
        if self.settings_save_job is not None:
            self.root.after_cancel(self.settings_save_job)
            self.settings_save_job = None
        self.save_settings()
        if self.tray:
            self.tray.close()
        if self.desktop:
            self.desktop.close()
        if getattr(self, "voice", None):
            self.voice.close()
        if getattr(self, "discord", None):
            self.discord.close()
        self.root.destroy()


if __name__=="__main__":
    if "--render" in sys.argv:
        sys.argv.remove("--render")
        runpy.run_module("render", run_name="__main__")
    else:
        try: C.windll.user32.SetProcessDPIAware()
        except AttributeError: pass
        root=tk.Tk()
        controller = App(root)
        from tray import Tray
        try:
            controller.tray = Tray(controller)
            root.protocol("WM_DELETE_WINDOW", root.withdraw)
            from webui import DesktopUI
            controller.desktop = DesktopUI(controller)
        except OSError as exc:
            root.deiconify()
            controller.status.set(f"Не удалось запустить окно управления: {exc}")
        root.mainloop()

