"""Read the display/input service's small diagnostic record from a RAM dump."""
import argparse
import json
from pathlib import Path
import struct

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("ram", type=Path)
parser.add_argument("--output", type=Path)
args = parser.parse_args()
data = args.ram.read_bytes()
magic = struct.pack("<II", 0xDC2125A5, 0x5A523144)
fields = "magic1 magic2 polls devices sent_keys accepted_keys last_vk last_down di_x di_y gwe_x gwe_y foreground left_down mouse_edges return_events free_RAM_bytes total_RAM_bytes explorer_exit shift raw_return framebuffer_PA framebuffer_pitch framebuffer_width framebuffer_height diagnostic_enabled command arg1 arg2 arg3 arg4 result error child_pid child_exit".split()
offset = data.find(magic)
states = []
while offset >= 0:
    values = struct.unpack_from("<" + "I" * len(fields), data, offset)
    if (values[2] and values[3] <= 7 and values[8] < 640 and values[9] < 480
            and values[16] <= 16 * 1024 * 1024 and values[17] <= 16 * 1024 * 1024
            and values[23:25] == (640, 480)):
        state = dict(zip(fields, values))
        title = data[offset + len(fields) * 4:offset + len(fields) * 4 + 256]
        state["foreground_title"] = title.decode("utf-16-le", errors="replace").split("\0", 1)[0]
        state["guest_PA"] = f"0x{offset + 0x0C000000:08X}"
        state["devices"] = {"keyboard": bool(values[3] & 1), "mouse": bool(values[3] & 2),
                            "controller": bool(values[3] & 4)}
        states.append(state)
    offset = data.find(magic, offset + 8)
text = json.dumps(states, indent=2)
if args.output:
    args.output.write_text(text + "\n")
print(text)
