"""Describe the kernel state and process names in a guest RAM snapshot."""
import argparse
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("ram", type=Path)
parser.add_argument("--cpu", type=Path)
args = parser.parse_args()
ram = args.ram.read_bytes()
log = (ROOT / "build/logs/makeimg-desktop.log").read_text(errors="replace")
maps = Path(r"D:\wince-dc\vendor\wcesdk\image\nkscifkd.map").read_text()
symbols = []
for match in re.finditer(r"^\s*(\d{4}):([0-9a-f]+)\s+(\S+)\s+([0-9a-f]{8})", maps, re.M | re.I):
    symbols.append((int(match[1]), int(match[2], 16), match[3], int(match[4], 16)))
if args.cpu:
    context = args.cpu.read_bytes()
    for name, offset in (("PC", 328), ("PR", 320), ("SP", 252), ("VBR", 316)):
        value = struct.unpack_from("<I", context, offset)[0]
        candidates = [item for item in symbols if item[0] == 1 and item[3] + 0x10000 <= value]
        near = max(candidates, key=lambda item: item[3]) if candidates else None
        detail = f"{near[2]}+0x{value - near[3] - 0x10000:X}" if near else ""
        print(f"{name}=0x{value:08X} {detail}")
data_match = re.search(r"nk\.exe\s+\.data[^\r\n]*FILLER>([0-9a-f]+)h", log, re.I)
if data_match:
    base = int(data_match[1], 16)
    for symbol in ("_kdProcArray", "_kdpKData", "_PtrKData", "_RunList", "_ProcArray"):
        matches = [item for item in symbols if item[2] == symbol]
        if matches and matches[0][0] == 3:
            address = base + matches[0][1]
            value = struct.unpack_from("<I", ram, address - 0x8C000000)[0]
            print(f"{symbol}@0x{address:08X}=0x{value:08X}")
for name in ("filesys.exe", "gwes.exe", "wdevice.exe", "sysstart.exe", "dcdesktop.exe", "explorer.exe"):
    encoded = name.encode("utf-16-le")
    locations = []
    offset = ram.find(encoded, 0x4B4000)
    while offset >= 0:
        locations.append(f"0x{offset + 0x8C000000:08X}")
        offset = ram.find(encoded, offset + len(encoded))
    print(f"{name}: {', '.join(locations[:20]) or 'no runtime name found'}")
