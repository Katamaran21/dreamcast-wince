"""Read the SH4 registers and selected guest memory through Flycast's GDB stub."""
import argparse
import json
from pathlib import Path
import socket
import struct

ROOT = Path(__file__).resolve().parents[1]


class Remote:
    def __init__(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.socket.settimeout(10)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buffer = b""

    def receive(self):
        while True:
            start = self.buffer.find(b"$")
            end = self.buffer.find(b"#", max(start, 0))
            if start >= 0 and end >= 0 and len(self.buffer) >= end + 3:
                payload = self.buffer[start + 1:end]
                checksum = int(self.buffer[end + 1:end + 3], 16)
                self.buffer = self.buffer[end + 3:]
                if sum(payload) & 255 != checksum:
                    self.socket.sendall(b"-")
                    continue
                self.socket.sendall(b"+")
                return payload.decode("ascii")
            data = self.socket.recv(16384)
            if not data:
                raise ConnectionError("GDB stub closed the connection")
            self.buffer += data

    def command(self, text):
        payload = text.encode("ascii")
        packet = b"$" + payload + b"#" + f"{sum(payload) & 255:02x}".encode("ascii")
        self.socket.sendall(packet)
        while True:
            reply = self.receive()
            if not reply.startswith("O") or reply == "OK":
                return reply

    def memory(self, address, length):
        output = bytearray()
        while len(output) < length:
            count = min(1024, length - len(output))
            reply = self.command(f"m{address + len(output):x},{count:x}")
            if reply.startswith("E") or len(reply) != count * 2:
                raise RuntimeError(f"Guest memory read failed at {address + len(output):08x}: {reply[:100]}")
            output.extend(bytes.fromhex(reply))
        return bytes(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3263)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/guest-probe.json")
    parser.add_argument("--dump-ram", type=Path)
    parser.add_argument("--read", nargs=2, metavar=("ADDRESS", "LENGTH"))
    parser.add_argument("--leave-paused", action="store_true")
    args = parser.parse_args()
    remote = Remote(args.port)
    remote.socket.sendall(b"\x03")
    stop = remote.receive()
    reply = remote.command("g")
    registers = list(struct.unpack("<" + "I" * (len(reply) // 8), bytes.fromhex(reply)))
    report = {"stop": stop, "registers": [f"0x{value:08X}" for value in registers]}
    if args.read:
        address, length = (int(item, 0) for item in args.read)
        data = remote.memory(address, length)
        report["memory"] = {"address": f"0x{address:08X}", "hex": data.hex()}
    if args.dump_ram:
        data = remote.memory(0x8C000000, 16 * 1024 * 1024)
        args.dump_ram.write_bytes(data)
        report["RAM_dump"] = str(args.dump_ram)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if not args.leave_paused:
        remote.command("D")
    remote.socket.close()


if __name__ == "__main__":
    main()
