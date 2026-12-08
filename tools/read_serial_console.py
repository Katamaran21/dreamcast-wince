"""Read Flycast's dedicated Windows serial console without injecting input."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("pid", type=int)
parser.add_argument("output", type=Path)
args = parser.parse_args()
kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.FreeConsole()
if not kernel.AttachConsole(args.pid):
    raise c.WinError(c.get_last_error())
kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
kernel.CreateFileW.restype = w.HANDLE
handle = kernel.CreateFileW("CONOUT$", 0x80000000, 3, None, 3, 0, None)
if handle == w.HANDLE(-1).value:
    raise c.WinError(c.get_last_error())


class Coord(c.Structure):
    _fields_ = [("X", w.SHORT), ("Y", w.SHORT)]


class SmallRect(c.Structure):
    _fields_ = [("Left", w.SHORT), ("Top", w.SHORT), ("Right", w.SHORT), ("Bottom", w.SHORT)]


class Info(c.Structure):
    _fields_ = [("size", Coord), ("cursor", Coord), ("attributes", w.WORD),
               ("window", SmallRect), ("maximum", Coord)]


kernel.GetConsoleScreenBufferInfo.argtypes = [w.HANDLE, c.POINTER(Info)]
kernel.ReadConsoleOutputCharacterW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, Coord, c.POINTER(w.DWORD)]
info = Info()
if not kernel.GetConsoleScreenBufferInfo(handle, c.byref(info)):
    raise c.WinError(c.get_last_error())
count = info.size.X * (info.cursor.Y + 1)
buffer = c.create_unicode_buffer(count + 1)
read = w.DWORD()
if not kernel.ReadConsoleOutputCharacterW(handle, buffer, count, Coord(0, 0), c.byref(read)):
    raise c.WinError(c.get_last_error())
text = "\n".join(buffer.value[offset:offset + info.size.X].rstrip()
                 for offset in range(0, read.value, info.size.X))
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(text + "\n", encoding="utf-8")
kernel.CloseHandle(handle)
kernel.FreeConsole()
print(text[-14000:])
