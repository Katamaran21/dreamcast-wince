"""Capture only the specified Flycast process's window for runtime verification."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path

from PIL import Image, ImageGrab

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("pid", type=int)
parser.add_argument("output", type=Path)
display_options = parser.add_mutually_exclusive_group()
display_options.add_argument("--restore", action="store_true")
display_options.add_argument("--offscreen", action="store_true",
                             help="Render outside the desktop without activation, then hide the window")
args = parser.parse_args()
user, gdi = c.WinDLL("user32"), c.WinDLL("gdi32")
user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
user.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.GetDC.argtypes = [w.HWND]
user.GetDC.restype = w.HDC
user.ReleaseDC.argtypes = [w.HWND, w.HDC]
user.PrintWindow.argtypes = [w.HWND, w.HDC, w.UINT]
user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
user.ShowWindow.argtypes = [w.HWND, c.c_int]
user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
gdi.CreateCompatibleDC.argtypes = [w.HDC]
gdi.CreateCompatibleDC.restype = w.HDC
gdi.CreateCompatibleBitmap.argtypes = [w.HDC, c.c_int, c.c_int]
gdi.CreateCompatibleBitmap.restype = w.HBITMAP
gdi.SelectObject.argtypes = [w.HDC, w.HANDLE]
gdi.SelectObject.restype = w.HANDLE
gdi.GetDIBits.argtypes = [w.HDC, w.HBITMAP, w.UINT, w.UINT, w.LPVOID, w.LPVOID, w.UINT]
gdi.DeleteObject.argtypes = [w.HANDLE]
gdi.DeleteDC.argtypes = [w.HDC]
found = []


@c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
def callback(hwnd, _):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    if pid.value == args.pid and (user.IsWindowVisible(hwnd) or args.offscreen):
        title = c.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, title, 256)
        if "Serial Output" not in title.value and (not args.offscreen or title.value.startswith("Flycast")):
            found.append(hwnd)
    return True


user.EnumWindows(callback, 0)
if not found:
    raise RuntimeError("No visible Flycast window for that process")
hwnd = found[0]
window_bounds = w.RECT()
user.GetWindowRect(hwnd, c.byref(window_bounds))
print(f"Flycast window bounds: {window_bounds.left},{window_bounds.top},{window_bounds.right},{window_bounds.bottom}")
if args.offscreen:
    user.SetWindowPos(hwnd, None, -30000, -30000, 0, 0, 0x15)
    user.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE; the window stays outside the desktop.
    import time
    time.sleep(1)
if args.restore:
    user.ShowWindow(hwnd, 9)
    user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
    user.SetWindowPos(hwnd, None, 60, 60, 1100, 850, 0x14)
    import time
    time.sleep(1)
rect = w.RECT()
user.GetClientRect(hwnd, c.byref(rect))
dc = user.GetDC(hwnd)
memory = gdi.CreateCompatibleDC(dc)
bitmap = gdi.CreateCompatibleBitmap(dc, rect.right, rect.bottom)
old = gdi.SelectObject(memory, bitmap)


class Info(c.Structure):
    _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG),
               ("planes", w.WORD), ("bits", w.WORD), ("compression", w.DWORD),
               ("bytes", w.DWORD), ("xppm", w.LONG), ("yppm", w.LONG),
               ("colors", w.DWORD), ("important", w.DWORD)]


try:
    if not user.PrintWindow(hwnd, memory, 3):
        if args.offscreen:
            raise RuntimeError("PrintWindow failed; screen capture is disabled for an offscreen window")
        bounds = w.RECT()
        user.GetWindowRect(hwnd, c.byref(bounds))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab(bbox=(bounds.left, bounds.top, bounds.right, bounds.bottom),
                       all_screens=True).save(args.output)
        print(f"HWND={hwnd}, screen capture: {args.output}")
        raise SystemExit(0)
    gdi.SelectObject(memory, old)
    info = Info(c.sizeof(Info), rect.right, -rect.bottom, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = c.create_string_buffer(rect.right * rect.bottom * 4)
    if not gdi.GetDIBits(memory, bitmap, 0, rect.bottom, pixels, c.byref(info), 0):
        raise RuntimeError("GetDIBits failed")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    Image.frombytes("RGB", (rect.right, rect.bottom), pixels.raw, "raw", "BGRX").save(args.output)
    print(f"HWND={hwnd}, {rect.right}x{rect.bottom}: {args.output}")
finally:
    gdi.SelectObject(memory, old)
    gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    user.ReleaseDC(hwnd, dc)
    if args.offscreen:
        user.ShowWindow(hwnd, 0)
        user.SetWindowPos(hwnd, None, window_bounds.left, window_bounds.top, 0, 0, 0x15)
