"""Start the UI browser with the desktop user's token when elevated."""
import ctypes as C
from ctypes import wintypes as W
import subprocess

kernel = C.WinDLL('kernel32', use_last_error=True)
advapi = C.WinDLL('advapi32', use_last_error=True)
user = C.WinDLL('user32', use_last_error=True)

class StartupInfo(C.Structure):
    _fields_ = [('cb', W.DWORD), ('reserved', W.LPWSTR), ('desktop', W.LPWSTR),
                ('title', W.LPWSTR), ('x', W.DWORD), ('y', W.DWORD), ('xsize', W.DWORD),
                ('ysize', W.DWORD), ('xcount', W.DWORD), ('ycount', W.DWORD),
                ('fill', W.DWORD), ('flags', W.DWORD), ('show', W.WORD),
                ('reserved2size', W.WORD), ('reserved2', C.c_void_p),
                ('stdin', W.HANDLE), ('stdout', W.HANDLE), ('stderr', W.HANDLE)]

class ProcessInfo(C.Structure):
    _fields_ = [('process', W.HANDLE), ('thread', W.HANDLE), ('pid', W.DWORD), ('tid', W.DWORD)]

user.GetShellWindow.restype = W.HWND
user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel.OpenProcess.restype = W.HANDLE
kernel.CloseHandle.argtypes = [W.HANDLE]
kernel.GetExitCodeProcess.argtypes = [W.HANDLE, C.POINTER(W.DWORD)]
kernel.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
kernel.WaitForSingleObject.restype = W.DWORD
advapi.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, C.POINTER(W.HANDLE)]
advapi.DuplicateTokenEx.argtypes = [W.HANDLE, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, C.POINTER(W.HANDLE)]
advapi.CreateProcessWithTokenW.argtypes = [W.HANDLE, W.DWORD, W.LPCWSTR, W.LPWSTR, W.DWORD,
                                          C.c_void_p, W.LPCWSTR, C.POINTER(StartupInfo), C.POINTER(ProcessInfo)]

class BrowserProcess:
    def __init__(self, handle, pid):
        self.handle = handle
        self.pid = pid
    def poll(self):
        if not self.handle:
            return 0
        code = W.DWORD()
        if not kernel.GetExitCodeProcess(self.handle, C.byref(code)):
            raise C.WinError(C.get_last_error())
        if code.value == 259:
            return None
        kernel.CloseHandle(self.handle)
        self.handle = None
        return code.value
    def terminate(self):
        if self.handle and not kernel.TerminateProcess(self.handle, 1):
            raise C.WinError(C.get_last_error())
    def wait(self, timeout=None):
        if not self.handle:
            return 0
        milliseconds = 0xFFFFFFFF if timeout is None else max(0, int(timeout * 1000))
        result = kernel.WaitForSingleObject(self.handle, milliseconds)
        if result == 0x102:
            raise subprocess.TimeoutExpired('browser', timeout)
        if result != 0:
            raise C.WinError(C.get_last_error())
        return self.poll()
    def __del__(self):
        if getattr(self, 'handle', None):
            kernel.CloseHandle(self.handle)

def launch(arguments):
    pid = W.DWORD()
    user.GetWindowThreadProcessId(user.GetShellWindow(), C.byref(pid))
    process = kernel.OpenProcess(0x1000, False, pid.value)
    if not process:
        raise C.WinError(C.get_last_error())
    token = W.HANDLE()
    primary = W.HANDLE()
    try:
        if not advapi.OpenProcessToken(process, 0x0002 | 0x0008, C.byref(token)):
            raise C.WinError(C.get_last_error())
        if not advapi.DuplicateTokenEx(token, 0x0001 | 0x0002 | 0x0008 | 0x0080 | 0x0100,
                                       None, 2, 1, C.byref(primary)):
            raise C.WinError(C.get_last_error())
        startup = StartupInfo()
        startup.cb = C.sizeof(startup)
        result = ProcessInfo()
        command = C.create_unicode_buffer(subprocess.list2cmdline(arguments))
        if not advapi.CreateProcessWithTokenW(primary, 0, None, command, 0, None, None,
                                               C.byref(startup), C.byref(result)):
            raise C.WinError(C.get_last_error())
        kernel.CloseHandle(result.thread)
        return BrowserProcess(result.process, result.pid)
    finally:
        if primary: kernel.CloseHandle(primary)
        if token: kernel.CloseHandle(token)
        kernel.CloseHandle(process)
