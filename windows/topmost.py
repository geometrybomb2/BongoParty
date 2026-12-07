"""Keep a pet above the active topmost window without taking focus."""
import ctypes as C
from ctypes import wintypes as W

user = C.windll.user32
user.GetForegroundWindow.restype = W.HWND
user.GetWindow.argtypes = [W.HWND, W.UINT]
user.GetWindow.restype = W.HWND
user.GetWindowLongPtrW.argtypes = [W.HWND, C.c_int]
user.GetWindowLongPtrW.restype = C.c_ssize_t
user.IsWindowVisible.argtypes = [W.HWND]
user.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
user.SetWindowPos.restype = W.BOOL


def ensure_topmost(hwnd):
    ensure_topmost_above(hwnd, user.GetForegroundWindow())


def ensure_topmost_above(hwnd, foreground):
    if not hwnd or not user.IsWindowVisible(hwnd):
        return
    target = int(hwnd) if isinstance(hwnd, int) else hwnd.value
    topmost = bool(user.GetWindowLongPtrW(target, -20) & 8)
    covered = False
    if foreground and foreground != target and user.GetWindowLongPtrW(foreground, -20) & 8:
        next_window = foreground
        for _ in range(1024):
            next_window = user.GetWindow(next_window, 2)
            if not next_window:
                break
            if next_window == target:
                covered = True
                break
    if not topmost or covered:
        user.SetWindowPos(target, W.HWND(-1), 0, 0, 0, 0, 0x0013)
