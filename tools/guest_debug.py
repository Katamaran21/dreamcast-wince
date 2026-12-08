"""Inspect only this project's guest; optional commands require a diagnostic build."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import re
import struct
import time

ROOT = Path(__file__).resolve().parents[1]
FIELDS = "magic1 magic2 polls devices sent_keys accepted_keys last_vk last_down di_x di_y gwe_x gwe_y foreground left_down mouse_edges return_events free_RAM_bytes total_RAM_bytes explorer_exit shift raw_return framebuffer_PA framebuffer_pitch framebuffer_width framebuffer_height diagnostic_enabled command arg1 arg2 arg3 arg4 result error child_pid child_exit".split()
MAGIC = struct.pack("<II", 0xDC2125A5, 0x5A523144)


class Guest:
    def __init__(self, pid, write=False, profile=None):
        profile = (Path(profile) if profile else ROOT / "run/flycast").resolve()
        profile.relative_to((ROOT / "run").resolve())
        self.kernel = k = c.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.OpenProcess.restype = w.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
        k.ReadProcessMemory.argtypes = [w.HANDLE, w.LPCVOID, w.LPVOID, c.c_size_t, c.POINTER(c.c_size_t)]
        k.WriteProcessMemory.argtypes = [w.HANDLE, w.LPVOID, w.LPCVOID, c.c_size_t, c.POINTER(c.c_size_t)]
        k.CloseHandle.argtypes = [w.HANDLE]
        self.handle = k.OpenProcess(0x1010 | (0x0028 if write else 0), False, pid)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        name, length = c.create_unicode_buffer(32768), w.DWORD(32768)
        if not k.QueryFullProcessImageNameW(self.handle, 0, name, c.byref(length)):
            self.close()
            raise c.WinError(c.get_last_error())
        if Path(name.value).resolve() != (profile / "flycast.exe").resolve():
            self.close()
            raise RuntimeError("Refusing to access an unrelated process")
        log = (profile / "flycast.log").read_text(encoding="utf-8", errors="replace")
        entries = re.findall(r"BASE ([0-9A-F]+) RAM\((16|32) MB\) ([0-9A-F]+) VRAM64\(8 MB\) ([0-9A-F]+)", log)
        if not entries:
            self.close()
            raise RuntimeError("16 or 32 MiB guest memory has not been reported")
        base, ram_mb, ram, vram = entries[-1]
        self.base, self.ram, self.vram = (int(value, 16) for value in (base, ram, vram))
        self.ram_bytes = int(ram_mb) * 1024 * 1024
        self.offset = None
        self.write_enabled = write

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

    def read(self, address, length):
        buffer, done = c.create_string_buffer(length), c.c_size_t()
        if not self.kernel.ReadProcessMemory(self.handle, address, buffer, length, c.byref(done)):
            raise c.WinError(c.get_last_error())
        if done.value != length:
            raise RuntimeError("Incomplete guest memory read")
        return buffer.raw

    def write(self, address, data):
        if not self.write_enabled:
            raise RuntimeError("This guest connection is read-only")
        buffer, done = c.create_string_buffer(data), c.c_size_t()
        if not self.kernel.WriteProcessMemory(self.handle, address, buffer, len(data), c.byref(done)):
            raise c.WinError(c.get_last_error())
        if done.value != len(data):
            raise RuntimeError("Incomplete diagnostic command write")

    def state(self):
        if self.offset is None:
            ram = self.read(self.ram, self.ram_bytes)
            offset = ram.find(MAGIC)
            while offset >= 0:
                values = struct.unpack_from("<35I", ram, offset)
                if (values[2] and values[3] <= 7 and values[23:25] == (640, 480)
                        and values[25] in (0, 1)):
                    self.offset = offset
                    break
                offset = ram.find(MAGIC, offset + 8)
            if self.offset is None:
                raise RuntimeError("Desktop diagnostic record is not ready")
        record = self.read(self.ram + self.offset, 140 + 512)
        values = struct.unpack_from("<35I", record)
        if record[:8] != MAGIC:
            self.offset = None
            raise RuntimeError("Desktop diagnostic record moved")
        state = dict(zip(FIELDS, values))
        state["guest_PA"] = 0x0C000000 + self.offset
        state["foreground_title"] = record[140:396].decode("utf-16-le", errors="replace").split("\0", 1)[0]
        return state

    def command(self, code, arg1=0, arg2=0, arg3=0, arg4=0, path=""):
        state = self.state()
        if not state["diagnostic_enabled"]:
            raise RuntimeError("Commands are disabled in this normal build")
        if state["command"]:
            raise RuntimeError("A diagnostic command is already pending")
        text = path.encode("utf-16-le")
        if len(text) > 254:
            raise ValueError("Diagnostic path is too long")
        address = self.ram + self.offset
        self.write(address + 396, text.ljust(256, b"\0"))
        self.write(address + 27 * 4, struct.pack("<4I", arg1, arg2, arg3, arg4))
        self.write(address + 26 * 4, struct.pack("<I", code))
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            state = self.state()
            if state["command"] == 0:
                return state
            time.sleep(0.03)
        raise TimeoutError("Guest did not complete the diagnostic command")

    def key(self, vk, char=0, shift=0):
        self.command(4, vk, 1, char, shift)
        time.sleep(0.08)
        return self.command(4, vk, 0, 0, shift)

    def windows(self):
        """Enumerate guest top-level windows in a diagnostic build only."""
        self.command(9)
        magic = struct.pack("<II", 0xDC2127A5, 0x5A57494E)
        ram = self.read(self.ram, self.ram_bytes)
        offset = ram.find(magic)
        while offset >= 0:
            _, _, generation, count, total = struct.unpack_from("<5I", ram, offset)
            if generation and count <= 64 and count <= total:
                entries = []
                for index in range(count):
                    start = offset + 20 + index * 424
                    values = struct.unpack_from("<6I4i", ram, start)
                    entry = dict(zip(("hwnd", "pid", "tid", "style", "visible", "owner",
                                      "left", "top", "right", "bottom"), values))
                    entry["class"] = ram[start + 40:start + 168].decode("utf-16-le", errors="replace").split("\0", 1)[0]
                    entry["title"] = ram[start + 168:start + 424].decode("utf-16-le", errors="replace").split("\0", 1)[0]
                    entries.append(entry)
                return {"generation": generation, "count": count, "total": total, "windows": entries}
            offset = ram.find(magic, offset + 8)
        raise RuntimeError("Guest window diagnostics are not ready")

    def read_file(self, path, offset=0):
        state = self.command(12, offset, path=path)
        if not state["result"]:
            raise OSError(state["error"], "Guest file read failed", path)
        ram = self.read(self.ram, self.ram_bytes)
        magic = struct.pack("<II", 0xDC212FA5, 0x5A46494C)
        start = ram.find(magic)
        while start >= 0:
            generation, length = struct.unpack_from("<II", ram, start + 8)
            if generation and length <= 4096:
                return ram[start + 16:start + 16 + length]
            start = ram.find(magic, start + 8)
        raise RuntimeError("Guest file diagnostics are not ready")

    def click(self, x, y):
        self.command(5, x, y)
        time.sleep(0.12)
        self.command(6, 2)
        time.sleep(0.08)
        return self.command(6, 4)

    def framebuffer(self, output):
        from PIL import Image
        state = self.state()
        physical = state["framebuffer_PA"] & 0x1FFFFFFF
        length = state["framebuffer_pitch"] * state["framebuffer_height"]
        if 0x0C000000 <= physical and physical + length <= 0x0C000000 + self.ram_bytes:
            address = self.ram + physical - 0x0C000000
        elif 0x04000000 <= physical and physical + length <= 0x04800000:
            address = self.vram + physical - 0x04000000
        else:
            raise RuntimeError(f"Unsupported framebuffer region 0x{physical:08X}")
        data = self.read(address, length)
        pixels = bytearray(640 * 480 * 3)
        for y in range(480):
            row = struct.unpack_from("<640H", data, y * state["framebuffer_pitch"])
            for x, value in enumerate(row):
                red, green, blue = (value >> 11) & 31, (value >> 5) & 63, value & 31
                offset = (y * 640 + x) * 3
                pixels[offset:offset + 3] = bytes((red * 255 // 31, green * 255 // 63, blue * 255 // 31))
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        Image.frombytes("RGB", (640, 480), bytes(pixels)).save(output)
        return state
