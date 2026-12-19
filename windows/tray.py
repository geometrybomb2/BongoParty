"""Native Windows notification icon for the desktop controller."""
import ctypes as C
from ctypes import wintypes as W
from collections import deque
from pathlib import Path
import uuid

WM_TRAY = 0x8001
WM_CONTEXTMENU = 0x007B
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203
WM_NULL = 0

OPEN, GAME, QUIT = 1, 2, 3
DRAG, HIDE, RESTART = 4, 5, 6
RESET_POSITIONS = 7
MIC_MUTE = 8
OPACITY, SIZE = 100, 200
WNDPROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WindowClass(C.Structure):
    _fields_ = [
        ("style", W.UINT), ("proc", WNDPROC), ("class_extra", C.c_int),
        ("window_extra", C.c_int), ("instance", W.HINSTANCE), ("icon", W.HICON),
        ("cursor", W.HANDLE), ("background", W.HBRUSH), ("menu", W.LPCWSTR),
        ("name", W.LPCWSTR),
    ]


class IconData(C.Structure):
    _fields_ = [
        ("size", W.DWORD), ("window", W.HWND), ("id", W.UINT), ("flags", W.UINT),
        ("message", W.UINT), ("icon", W.HICON), ("tip", W.WCHAR * 128),
        ("state", W.DWORD), ("state_mask", W.DWORD), ("info", W.WCHAR * 256),
        ("timeout_or_version", W.UINT), ("title", W.WCHAR * 64), ("info_flags", W.DWORD),
        ("guid", C.c_byte * 16), ("balloon_icon", W.HICON),
    ]


class Tray:
    def __init__(self, app):
        self.app = app
        self.pending = deque()
        self.user = C.windll.user32
        self.shell = C.windll.shell32
        self.kernel = C.windll.kernel32
        self.kernel.GetModuleHandleW.argtypes = [W.LPCWSTR]
        self.kernel.GetModuleHandleW.restype = W.HMODULE
        self.user.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        self.user.DefWindowProcW.restype = C.c_ssize_t
        self.user.RegisterClassW.argtypes = [C.POINTER(WindowClass)]
        self.user.RegisterClassW.restype = W.ATOM
        self.user.UnregisterClassW.argtypes = [W.LPCWSTR, W.HINSTANCE]
        self.user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int,
                                               C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        self.user.CreateWindowExW.restype = W.HWND
        self.user.LoadIconW.argtypes = [W.HINSTANCE, C.c_void_p]
        self.user.LoadIconW.restype = W.HICON
        self.user.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT]
        self.user.LoadImageW.restype = W.HANDLE
        self.user.DestroyIcon.argtypes = [W.HICON]
        self.user.CreatePopupMenu.restype = W.HMENU
        self.user.AppendMenuW.argtypes = [W.HMENU, W.UINT, W.WPARAM, W.LPCWSTR]
        self.user.AppendMenuW.restype = W.BOOL
        self.user.TrackPopupMenu.argtypes = [W.HMENU, W.UINT, C.c_int, C.c_int, C.c_int, W.HWND, W.LPVOID]
        self.user.TrackPopupMenu.restype = W.BOOL
        self.user.DestroyMenu.argtypes = [W.HMENU]
        self.user.RegisterHotKey.argtypes = [W.HWND, C.c_int, W.UINT, W.UINT]
        self.user.UnregisterHotKey.argtypes = [W.HWND, C.c_int]
        self.shell.Shell_NotifyIconW.argtypes = [W.DWORD, C.POINTER(IconData)]
        self.shell.Shell_NotifyIconW.restype = W.BOOL

        self.instance = self.kernel.GetModuleHandleW(None)
        self.name = f"BongoParty.Tray.{uuid.uuid4()}"
        self.taskbar_created = self.user.RegisterWindowMessageW("TaskbarCreated")
        self.callback = WNDPROC(self.window_proc)
        cls = WindowClass(proc=self.callback, instance=self.instance, name=self.name)
        if not self.user.RegisterClassW(C.byref(cls)):
            raise C.WinError()
        self.window = self.user.CreateWindowExW(0, self.name, "BongoParty · Tray", 0,
                                                0, 0, 0, 0, None, None, self.instance, None)
        if not self.window:
            self.user.UnregisterClassW(self.name, self.instance)
            raise C.WinError()
        icon_path = str(Path(__file__).resolve().parent / "assets" / "bongoparty.ico")
        # LR_LOADFROMFILE | LR_DEFAULTSIZE. Keep the handle alive until the tray is removed.
        self.owned_icon = self.user.LoadImageW(None, icon_path, 1, 0, 0, 0x10 | 0x40)
        icon_handle = self.owned_icon or self.user.LoadIconW(None, 32512)
        self.icon = IconData(C.sizeof(IconData), self.window, 1, 1 | 2 | 4, WM_TRAY,
                             icon_handle, "BongoParty")
        if not self.shell.Shell_NotifyIconW(0, C.byref(self.icon)):
            self.close()
            raise OSError("Не удалось добавить BongoParty в область уведомлений Windows.")
        self.hotkey_registered = bool(self.user.RegisterHotKey(self.window, 1, 0x4000, 0x78))
        self.timer = self.app.root.after(40, self.poll)

    def window_proc(self, hwnd, message, wp, lp):
        if message == WM_TRAY:
            if lp in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self.pending.append(self.menu)
            elif lp == WM_LBUTTONDBLCLK:
                self.pending.append(self.app.show)
            return 0
        if message == 0x0312 and wp == 1:
            self.pending.append(self.app.toggle_visible)
            return 0
        if message == self.taskbar_created and getattr(self, "icon", None):
            self.shell.Shell_NotifyIconW(0, C.byref(self.icon))
            return 0
        return self.user.DefWindowProcW(hwnd, message, wp, lp)

    def poll(self):
        self.timer = None
        while self.window and self.pending:
            self.pending.popleft()()
        if self.window:
            self.timer = self.app.root.after(40, self.poll)

    def menu(self):
        menu = self.user.CreatePopupMenu()
        if not menu:
            return
        try:
            self.user.AppendMenuW(menu, 0, OPEN, "Настройки")
            self.user.AppendMenuW(menu, 0 if self.app.drag_enabled else 8, DRAG, "Запретить перетаскивание")
            check = 8 if self.app.game_mode else 0
            self.user.AppendMenuW(menu, check, GAME, "Игровой режим")
            opacity_menu = self.user.CreatePopupMenu()
            size_menu = self.user.CreatePopupMenu()
            for value in (25, 50, 75, 100):
                self.user.AppendMenuW(opacity_menu, 8 if self.app.opacity == value else 0, OPACITY + value, f"{value}%")
            for value in (50, 75, 100, 125, 150, 200):
                self.user.AppendMenuW(size_menu, 8 if self.app.pet_scale == value else 0, SIZE + value, f"{value}%")
            self.user.AppendMenuW(menu, 0x10, opacity_menu, "Непрозрачность питомцев")
            self.user.AppendMenuW(menu, 0x10, size_menu, "Размер питомцев")
            self.user.AppendMenuW(menu, 0, HIDE, "Скрыть питомцев (F9)" if self.app.pets_visible else "Показать питомцев (F9)")
            if getattr(self.app, "mic_enabled", False):
                self.user.AppendMenuW(menu, 8 if getattr(self.app, "mic_muted", False) else 0, MIC_MUTE, "Мьют микрофона")
            self.user.AppendMenuW(menu, 0, RESET_POSITIONS, "Сбросить положение всех питомцев")
            self.user.AppendMenuW(menu, 0x800, 0, None)
            self.user.AppendMenuW(menu, 0, RESTART, "Перезапустить")
            self.user.AppendMenuW(menu, 0, QUIT, "Выход")
            point = W.POINT()
            self.user.GetCursorPos(C.byref(point))
            self.user.SetForegroundWindow(self.window)
            command = self.user.TrackPopupMenu(menu, 0x102, point.x, point.y, 0, self.window, None)
            self.user.PostMessageW(self.window, WM_NULL, 0, 0)
        finally:
            self.user.DestroyMenu(menu)
        if command == OPEN:
            self.app.show()
        elif command == GAME:
            self.app.set_game_mode(not self.app.game_mode)
        elif command == DRAG:
            self.app.drag_enabled = not self.app.drag_enabled
            self.app.schedule_settings_save()
            for pet in self.app.pets.values():
                self.app.apply_pet_options(pet)
        elif command == HIDE:
            self.app.toggle_visible()
        elif command == MIC_MUTE:
            self.app.toggle_mic_mute()
        elif command == RESET_POSITIONS:
            self.app.reset_positions()
        elif command == RESTART:
            self.app.restart()
        elif command in (OPACITY + value for value in (25, 50, 75, 100)):
            self.app.set_opacity(command - OPACITY)
        elif command in (SIZE + value for value in (50, 75, 100, 125, 150, 200)):
            self.app.set_scale(command - SIZE)
        elif command == QUIT:
            self.app.quit()

    def close(self):
        if getattr(self, "timer", None):
            self.app.root.after_cancel(self.timer)
            self.timer = None
        if self.window:
            if getattr(self, "hotkey_registered", False):
                self.user.UnregisterHotKey(self.window, 1)
            self.shell.Shell_NotifyIconW(2, C.byref(self.icon))
            self.user.DestroyWindow(self.window)
            self.user.UnregisterClassW(self.name, self.instance)
            self.window = None
        if getattr(self, "owned_icon", None):
            self.user.DestroyIcon(self.owned_icon)
            self.owned_icon = None
