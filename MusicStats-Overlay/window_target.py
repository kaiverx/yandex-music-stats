"""Read-only foreground-window tracking. The player runs in its own process."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
import ntpath
import os
import re

from PyQt5.QtCore import QRect


def matches_player(path, bound=''):
    if not path:
        return False
    if bound:
        return ntpath.normcase(path) == ntpath.normcase(bound)
    name = ntpath.basename(path).casefold()
    return re.fullmatch(r'(?:yandex[. _-]*music|music[. _-]*yandex|яндекс[. _-]*музыка)\.exe', name) is not None


@dataclass
class Target:
    hwnd: int
    path: str
    area: QRect


class MonitorInfo(C.Structure):
    _fields_ = [('size', W.DWORD), ('monitor', W.RECT), ('work', W.RECT),
                ('flags', W.DWORD), ('device', W.WCHAR * 32)]


def screen_rect(rect, monitor, screens):
    """Map native pixels relative to one monitor to Qt logical coordinates."""
    origin = monitor.monitor
    screen = next((s for s in screens if s.name().casefold() == monitor.device.casefold()), None)
    if screen is None:
        screen = next((s for s in screens if s.geometry().x() == origin.left
                       and s.geometry().y() == origin.top), None)
    if screen is None:
        return QRect()
    scale = screen.devicePixelRatio()
    g = screen.geometry()
    result = QRect(g.x() + round((rect.left - origin.left) / scale),
                   g.y() + round((rect.top - origin.top) / scale),
                   round((rect.right - rect.left) / scale), round((rect.bottom - rect.top) / scale))
    return result.intersected(screen.availableGeometry())


class Foreground:
    def __init__(self):
        user, kernel = C.WinDLL('user32'), C.WinDLL('kernel32')

        def api(lib, name, result, *args):
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, result
            return fn

        self.active = api(user, 'GetForegroundWindow', W.HWND)
        self.visible = api(user, 'IsWindowVisible', W.BOOL, W.HWND)
        self.minimized = api(user, 'IsIconic', W.BOOL, W.HWND)
        self.owner = api(user, 'GetWindowThreadProcessId', W.DWORD, W.HWND, C.POINTER(W.DWORD))
        self.open = api(kernel, 'OpenProcess', W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        self.image = api(kernel, 'QueryFullProcessImageNameW', W.BOOL, W.HANDLE, W.DWORD,
                         W.LPWSTR, C.POINTER(W.DWORD))
        self.close = api(kernel, 'CloseHandle', W.BOOL, W.HANDLE)
        self.client = api(user, 'GetClientRect', W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.to_screen = api(user, 'ClientToScreen', W.BOOL, W.HWND, C.POINTER(W.POINT))
        self.monitor = api(user, 'MonitorFromWindow', W.HANDLE, W.HWND, W.DWORD)
        self.info = api(user, 'GetMonitorInfoW', W.BOOL, W.HANDLE, C.POINTER(MonitorInfo))
        self.cached = None

    def executable(self, hwnd, pid):
        if self.cached and self.cached[:2] == (hwnd, pid):
            return self.cached[2]
        handle = self.open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ''
        try:
            buf, size = C.create_unicode_buffer(32768), W.DWORD(32768)
            if self.image(handle, 0, buf, C.byref(size)):
                self.cached = (hwnd, pid, buf.value)
                return buf.value
            return ''
        finally:
            self.close(handle)

    def read(self, screens, bound='', capture=False, *, previous=None, overlay_hwnds=()):
        hwnd = self.active()
        # A non-activating tool can leave Windows without a foreground HWND
        # throughout a click. Revalidate the player instead of losing the release.
        if previous and not capture and (not hwnd or hwnd in overlay_hwnds):
            hwnd = previous.hwnd
        if not hwnd or not self.visible(hwnd) or self.minimized(hwnd):
            return None
        pid = W.DWORD()
        self.owner(hwnd, C.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return None
        path = self.executable(hwnd, pid.value)
        if not path or (not capture and not matches_player(path, bound)):
            return None
        r, pos, m = W.RECT(), W.POINT(), MonitorInfo()
        m.size = C.sizeof(m)
        if not (self.client(hwnd, C.byref(r)) and self.to_screen(hwnd, C.byref(pos))
                and self.info(self.monitor(hwnd, 0), C.byref(m))):
            return None
        r.left += pos.x
        r.right += pos.x
        r.top += pos.y
        r.bottom += pos.y
        area = screen_rect(r, m, screens)
        return Target(hwnd, path, area) if area.isValid() else None
