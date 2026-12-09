"""Thin ctypes wrappers for the Windows APIs PickFill needs: clipboard, keyboard hook, synthetic input,
window enumeration and capture, monitors, and non-activating windows."""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


def set_dpi_aware():
    """Work in physical pixels so UI Automation coordinates and window positions agree."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ------------------------------------------------------------------ clipboard
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wt.UINT
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalSize.argtypes = [wt.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalFree.argtypes = [wt.HGLOBAL]
kernel32.GlobalFree.restype = wt.HGLOBAL

# Password managers mark what they copy with these formats; clipboard tools are expected to skip it.
FMT_EXCLUDE = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
FMT_HISTORY = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")


def _open_clipboard():
    for _ in range(25):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.015)
    return False


def clipboard_seq():
    return user32.GetClipboardSequenceNumber()


def read_clipboard():
    """Return (text or None, excluded). excluded=True means the source asked not to be recorded."""
    if not _open_clipboard():
        return None, False
    try:
        if FMT_EXCLUDE and user32.IsClipboardFormatAvailable(FMT_EXCLUDE):
            return None, True
        if FMT_HISTORY and user32.IsClipboardFormatAvailable(FMT_HISTORY):
            h = user32.GetClipboardData(FMT_HISTORY)
            if h:
                p = kernel32.GlobalLock(h)
                if p:
                    try:
                        if kernel32.GlobalSize(h) >= 4 and ctypes.c_uint32.from_address(p).value == 0:
                            return None, True
                    finally:
                        kernel32.GlobalUnlock(h)
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None, False
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None, False
        p = kernel32.GlobalLock(h)
        if not p:
            return None, False
        try:
            return ctypes.wstring_at(p), False
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def write_clipboard(text):
    data = (text + "\0").encode("utf-16-le")
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            return False
        return True
    finally:
        user32.CloseClipboard()


# ------------------------------------------------------------------ synthetic input
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, INPUT_KEYBOARD = 0x2, 0x4, 1
MARK = 0x5049434B  # "PICK": tags our own synthetic input

VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU, VK_ESCAPE = 0x09, 0x0D, 0x10, 0x11, 0x12, 0x1B
VK_LWIN, VK_RWIN, VK_V = 0x5B, 0x5C, 0x56
MODIFIERS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14}


def _key(vk, up=False, scan=0, flags=0):
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(vk, scan, flags | (KEYEVENTF_KEYUP if up else 0), 0, MARK)
    return i


def _send(events):
    if not events:
        return 0
    arr = (INPUT * len(events))(*events)
    return user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def type_text(text):
    """Type text as Unicode key events. Leaves the clipboard alone."""
    ev = []
    units = text.replace("\r\n", "\n").encode("utf-16-le")
    for i in range(0, len(units), 2):
        cu = int.from_bytes(units[i:i + 2], "little")
        if cu == 10:
            ev += [_key(VK_RETURN), _key(VK_RETURN, True)]
            continue
        ev += [_key(0, scan=cu, flags=KEYEVENTF_UNICODE), _key(0, True, scan=cu, flags=KEYEVENTF_UNICODE)]
    for j in range(0, len(ev), 200):
        _send(ev[j:j + 200])


def ctrl_v():
    _send([_key(VK_CONTROL), _key(VK_V), _key(VK_V, True), _key(VK_CONTROL, True)])


def ctrl_a():
    _send([_key(VK_CONTROL), _key(0x41), _key(0x41, True), _key(VK_CONTROL, True)])


def tap(vk, shift=False):
    ev = ([_key(VK_SHIFT)] if shift else []) + [_key(vk), _key(vk, True)] + ([_key(VK_SHIFT, True)] if shift else [])
    _send(ev)


def wait_modifiers_up(timeout=2.0):
    """Typing while the user still holds Alt or Ctrl would turn letters into shortcuts."""
    end = time.time() + timeout
    while time.time() < end:
        if not any(key_down(v) for v in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)):
            return True
        time.sleep(0.02)
    return False


def mask_key():
    """Tap an unassigned key so a released Alt does not open the app's menu bar."""
    _send([_key(0xE8), _key(0xE8, True)])


# ------------------------------------------------------------------ low-level keyboard hook
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE


class KeyboardHook:
    """handler(vk, is_down, alt_down) -> True to swallow the key. Runs on the hook thread: keep it fast."""

    def __init__(self, handler):
        self.handler, self.tid, self._proc = handler, None, None

    def start(self):
        threading.Thread(target=self._run, name="pickfill-hook", daemon=True).start()

    def _run(self):
        self.tid = kernel32.GetCurrentThreadId()

        def proc(n, wp, lp):
            if n == 0:
                k = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (k.flags & 0x10):  # skip injected input, including our own
                    try:
                        if self.handler(int(k.vkCode), wp in (0x100, 0x104), bool(k.flags & 0x20)):
                            return 1
                    except Exception:
                        pass
            return user32.CallNextHookEx(None, n, wp, lp)

        self._proc = HOOKPROC(proc)
        hook = user32.SetWindowsHookExW(13, self._proc, kernel32.GetModuleHandleW(None), 0)
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        if hook:
            user32.UnhookWindowsHookEx(hook)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, 0x0012, 0, 0)  # WM_QUIT


# ------------------------------------------------------------------ windows and processes
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]


def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def process_exe(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


def foreground():
    """(hwnd, pid, exe, title) of the window the user is working in."""
    hwnd = user32.GetForegroundWindow()
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return hwnd, pid.value, process_exe(pid.value), window_title(hwnd)


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND),
                ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]


user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]


def system_caret():
    """Caret rectangle (x, top, bottom) from classic Win32 apps, or None."""
    hwnd = user32.GetForegroundWindow()
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    gi = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if user32.GetGUIThreadInfo(tid, ctypes.byref(gi)) and gi.hwndCaret:
        r = gi.rcCaret
        a, b = wt.POINT(r.left, r.top), wt.POINT(r.left, r.bottom)
        user32.ClientToScreen(gi.hwndCaret, ctypes.byref(a))
        user32.ClientToScreen(gi.hwndCaret, ctypes.byref(b))
        if b.y > a.y:
            return a.x, a.y, b.y
    return None


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]


def work_area(x, y):
    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    hm = user32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2)  # MONITOR_DEFAULTTONEAREST
    if hm and user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
        r = mi.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# ------------------------------------------------------------------ a window that never takes focus
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]


def make_noactivate(hwnd):
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)


def raise_noactivate(hwnd):
    # HWND_TOPMOST, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE|SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, wt.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)


# ------------------------------------------------------------------ misc
def single_instance(name="PickFillSingleInstance"):
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
    kernel32.CreateMutexW.restype = wt.HANDLE
    h = kernel32.CreateMutexW(None, False, name)
    return h if ctypes.get_last_error() != 183 else None  # ERROR_ALREADY_EXISTS


def message_box(text, title="PickFill"):
    user32.MessageBoxW(None, text, title, 0x40)


def apps_use_light_theme():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except Exception:
        return True


# ------------------------------------------------------------------ top-level windows
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetWindowDisplayAffinity.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.PrintWindow.argtypes = [wt.HWND, ctypes.c_void_p, wt.UINT]
user32.PrintWindow.restype = wt.BOOL
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [wt.HWND, ctypes.c_void_p]
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HMONITOR
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]

GW_OWNER, GA_ROOT = 4, 2
WS_EX_APPWINDOW = 0x40000
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14


def top_windows():
    """All top-level window handles, front to back."""
    out = []
    cb = WNDENUMPROC(lambda h, _: out.append(h) or True)
    user32.EnumWindows(cb, 0)
    return out


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_pid(hwnd):
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def root_of(hwnd):
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def frame_rect(hwnd):
    """The visible window rectangle (without the invisible resize borders) as (l, t, r, b)."""
    r = wt.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def is_cloaked(hwnd):
    v = wt.DWORD(0)
    return dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v)) == 0 and v.value != 0


def capture_protected(hwnd):
    """True when the app asked Windows to keep this window out of screenshots (SetWindowDisplayAffinity)."""
    v = wt.DWORD(0)
    return bool(user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(v))) and v.value != 0


def window_info(hwnd):
    pid = window_pid(hwnd)
    return {"hwnd": hwnd, "title": window_title(hwnd), "cls": class_name(hwnd), "pid": pid, "exe": process_exe(pid).lower(),
            "rect": frame_rect(hwnd), "visible": bool(user32.IsWindowVisible(hwnd)), "minimized": bool(user32.IsIconic(hwnd)),
            "cloaked": is_cloaked(hwnd), "owner": user32.GetWindow(hwnd, GW_OWNER),
            "exstyle": user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)}


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def _print_window(hwnd, w, h):
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(dc, bmp)
    try:
        ok = user32.PrintWindow(hwnd, dc, 2)  # PW_RENDERFULLCONTENT: also works for Chrome and other GPU-drawn windows
        gdi32.SelectObject(dc, old)
        if not ok:
            return None
        bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(dc, bmp, 0, h, buf, ctypes.byref(bi), 0):
            return None
        from PIL import Image
        return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)


def _unobstructed(hwnd, rect):
    l, t, r, b = rect
    for fx in (0.15, 0.5, 0.85):
        for fy in (0.15, 0.5, 0.85):
            h = user32.WindowFromPoint(wt.POINT(int(l + (r - l) * fx), int(t + (b - t) * fy)))
            if root_of(h) != hwnd:
                return False
    return True


def capture(hwnd):
    """Image of a window's current contents, even when other windows cover it. None if Windows can't provide one."""
    wr = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    w, h = wr.right - wr.left, wr.bottom - wr.top
    if w < 50 or h < 50 or w > 16000 or h > 16000:
        return None
    img = _print_window(hwnd, w, h)
    l, t, r, b = frame_rect(hwnd)
    if img is not None:
        img = img.crop((max(0, l - wr.left), max(0, t - wr.top), min(w, r - wr.left), min(h, b - wr.top)))
        if img.convert("L").getextrema()[1] > 12:
            return img
    # Some apps paint nothing for PrintWindow. If the window is fully on top, a plain screen grab is the same thing.
    if _unobstructed(hwnd, (l, t, r, b)):
        try:
            from PIL import ImageGrab
            return ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
        except Exception:
            return None
    return None


def monitor_rect(hwnd):
    """(l, t, r, b) of the whole monitor showing this window."""
    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    hm = user32.MonitorFromWindow(hwnd, 2)
    if hm and user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
        r = mi.rcMonitor
        return r.left, r.top, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def dpi_of(hwnd):
    try:
        user32.GetDpiForWindow.argtypes = [wt.HWND]
        return user32.GetDpiForWindow(hwnd) or 96
    except Exception:
        return 96
