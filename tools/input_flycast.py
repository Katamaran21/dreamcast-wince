"""Send a small, explicit test input to our isolated Flycast window."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("pid", type=int)
parser.add_argument("--key", choices=["enter", "escape", "tab", "space", "f1", "f12", "up", "down", "left", "right"])
parser.add_argument("--profile", type=Path, default=ROOT / "run/flycast")
parser.add_argument("--click", nargs=2, type=int, metavar=("X", "Y"))
parser.add_argument("--close", action="store_true")
parser.add_argument("--background", action="store_true", help="Post window events without taking host focus")
parser.add_argument("--hold", type=float, default=0.5)
parser.add_argument("--text", help="Send lower-case ASCII text to the background guest")
args = parser.parse_args()
kernel, user = c.WinDLL("kernel32"), c.WinDLL("user32")
kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel.OpenProcess.restype = w.HANDLE
kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
handle = kernel.OpenProcess(0x1000, False, args.pid)
name = c.create_unicode_buffer(32768)
size = w.DWORD(len(name))
if not kernel.QueryFullProcessImageNameW(handle, 0, name, c.byref(size)):
    raise RuntimeError("Process path unavailable")
profile = args.profile.resolve()
profile.relative_to((ROOT / "run").resolve())
if Path(name.value).resolve() != (profile / "flycast.exe").resolve():
    raise RuntimeError("The requested process is not our Flycast test instance")
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.CloseHandle(handle)
user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user.SetForegroundWindow.argtypes = [w.HWND]
user.GetForegroundWindow.restype = w.HWND
user.ShowWindow.argtypes = [w.HWND, c.c_int]
windows = []


@c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
def callback(hwnd, _):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    if pid.value == args.pid:
        title = c.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, title, len(title))
        if title.value.startswith("Flycast") and "Serial Output" not in title.value:
            windows.append(hwnd)
    return True


user.EnumWindows(callback, 0)
if not windows:
    raise RuntimeError("Flycast's game window was not found")
hwnd = windows[0]
if args.close:
    user.PostMessageW(hwnd, 0x0010, 0, 0)
    print(f"Sent close to our Flycast game window {hwnd}")
    raise SystemExit(0)
if not args.background:
    user.ShowWindow(hwnd, 9)
    user.SetForegroundWindow(hwnd)
    time.sleep(0.2)
    if user.GetForegroundWindow() != hwnd:
        raise RuntimeError("Flycast did not receive focus; input was not sent")


class MouseInput(c.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD),
               ("flags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t)]


class KeyboardInput(c.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
               ("time", w.DWORD), ("extra", c.c_size_t)]


class InputUnion(c.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput)]


class Input(c.Structure):
    _fields_ = [("type", w.DWORD), ("value", InputUnion)]


user.SendInput.argtypes = [w.UINT, c.POINTER(Input), c.c_int]


def send(event):
    if user.SendInput(1, c.byref(event), c.sizeof(Input)) != 1:
        raise RuntimeError("SendInput failed")


if args.key:
    vk, scan = {"enter": (13, 0x1c), "escape": (27, 1), "tab": (9, 15),
                "space": (32, 0x39), "f1": (112, 0x3b), "f12": (123, 0x58), "up": (38, 0x48),
                "down": (40, 0x50), "left": (37, 0x4b), "right": (39, 0x4d)}[args.key]
    flags = 1 if args.key in ("up", "down", "left", "right") else 0
    event = Input(type=1, value=InputUnion(keyboard=KeyboardInput(vk, scan, flags, 0, 0)))
    if args.background:
        parameter = 1 | (scan << 16) | ((flags & 1) << 24)
        user.PostMessageW(hwnd, 0x0100, vk, parameter)
        time.sleep(args.hold)
        user.PostMessageW(hwnd, 0x0101, vk, parameter | 0xC0000000)
    else:
        send(event)
        time.sleep(args.hold)
        event.value.keyboard.flags |= 2
        send(event)
    print(f"Sent {args.key} to Flycast window {hwnd}")
if args.click:
    rect = w.RECT()
    user.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
    user.GetClientRect(hwnd, c.byref(rect))
    scale = min(rect.right / 640, rect.bottom / 480)
    x = int((rect.right - 640 * scale) / 2 + args.click[0] * scale)
    y = int((rect.bottom - 480 * scale) / 2 + args.click[1] * scale)
    point = w.POINT(x, y)
    user.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
    user.ClientToScreen(hwnd, c.byref(point))
    if args.background:
        parameter = (x & 0xFFFF) | ((y & 0xFFFF) << 16)
        user.PostMessageW(hwnd, 0x0200, 0, parameter)
        time.sleep(0.2)
        user.PostMessageW(hwnd, 0x0201, 1, parameter)
        time.sleep(args.hold)
        user.PostMessageW(hwnd, 0x0202, 0, parameter)
    else:
        user.SetCursorPos(point.x, point.y)
        time.sleep(0.2)
        event = Input(type=0, value=InputUnion(mouse=MouseInput(0, 0, 0, 2, 0, 0)))
        send(event)
        time.sleep(args.hold)
        event.value.mouse.flags = 4
        send(event)
    print(f"Sent guest click {args.click} to Flycast window {hwnd}")
if args.text:
    if not args.background:
        raise RuntimeError("Text testing requires --background")
    user.MapVirtualKeyW.argtypes = [w.UINT, w.UINT]
    for char in args.text:
        if char.isascii() and (char.islower() or char.isdigit()):
            vk = ord(char.upper())
        else:
            vk = {" ": 32, ".": 190, "-": 189, "\\": 220, "/": 191}.get(char)
        if vk is None:
            raise ValueError("Only lower-case ASCII is supported by this test helper")
        scan = user.MapVirtualKeyW(vk, 0)
        parameter = 1 | (scan << 16)
        user.PostMessageW(hwnd, 0x0100, vk, parameter)
        time.sleep(0.15)
        user.PostMessageW(hwnd, 0x0101, vk, parameter | 0xC0000000)
        time.sleep(0.1)
    print(f"Sent {len(args.text)} text characters to the background guest")
