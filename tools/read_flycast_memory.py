"""Read guest RAM from our isolated Flycast process for boot diagnostics."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("pid", type=int)
parser.add_argument("output", type=Path)
parser.add_argument("--address", type=lambda text: int(text, 0))
parser.add_argument("--length", type=lambda text: int(text, 0), default=16 * 1024 * 1024)
args = parser.parse_args()
kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel.OpenProcess.restype = w.HANDLE
kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
kernel.ReadProcessMemory.argtypes = [w.HANDLE, w.LPCVOID, w.LPVOID, c.c_size_t, c.POINTER(c.c_size_t)]
kernel.CloseHandle.argtypes = [w.HANDLE]
handle = kernel.OpenProcess(0x1010, False, args.pid)
if not handle:
    raise c.WinError(c.get_last_error())
try:
    name = c.create_unicode_buffer(32768)
    count = w.DWORD(len(name))
    if not kernel.QueryFullProcessImageNameW(handle, 0, name, c.byref(count)):
        raise c.WinError(c.get_last_error())
    expected = ROOT / "run/flycast/flycast.exe"
    if Path(name.value).resolve() != expected.resolve():
        raise RuntimeError("Refusing to read an unrelated process")
    address = args.address
    if address is None:
        text = (ROOT / "run/flycast/flycast.log").read_text(encoding="utf-8", errors="replace")
        matches = re.findall(r"RAM\(16 MB\) ([0-9A-F]+)", text)
        if not matches:
            raise RuntimeError("The emulator has not reported its guest RAM address")
        address = int(matches[-1], 16)
    buffer = c.create_string_buffer(args.length)
    read = c.c_size_t()
    if not kernel.ReadProcessMemory(handle, address, buffer, args.length, c.byref(read)):
        raise c.WinError(c.get_last_error())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(buffer.raw[:read.value])
    print(f"Read {read.value} bytes from our Flycast process at 0x{address:X}: {args.output}")
finally:
    kernel.CloseHandle(handle)
