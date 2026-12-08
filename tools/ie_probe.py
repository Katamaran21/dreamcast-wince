"""Reproduce one CE browser launch in this project's isolated, minimized Flycast."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
from pathlib import Path
import subprocess
import struct
import time

from guest_debug import Guest, ROOT


def minimize(pid):
    user = c.WinDLL("user32", use_last_error=True)
    callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.ShowWindow.argtypes = [w.HWND, c.c_int]
    user.EnumWindows.argtypes = [callback_type, w.LPARAM]

    @callback_type
    def callback(window, parameter):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(window, c.byref(owner))
        if owner.value == pid:
            user.ShowWindow(window, 7)  # SW_SHOWMINNOACTIVE
        return True

    user.EnumWindows(callback, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", type=int, choices=(0, 1, 2, 3), default=1)
    parser.add_argument("--tag", default="ie-isolated")
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--exports", action="store_true")
    parser.add_argument("--browser-log", action="store_true")
    options = parser.parse_args()
    root = ROOT / "run/ie-repro"
    profile = root / "flycast"
    config = (profile / "emu.cfg.template").read_text(encoding="utf-8")
    config = config.replace("@PROFILE@", str(profile)).replace("@DISC@", str(root / "disc"))
    (profile / "emu.cfg").write_text(config, encoding="utf-8")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 7
    with (profile / "probe-host.log").open("wb") as log:
        process = subprocess.Popen([str(profile / "flycast.exe"), str(root / "disc/disc.gdi")],
                                   cwd=profile, stdout=log, stderr=subprocess.STDOUT,
                                   startupinfo=startup,
                                   creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (profile / "last.pid").write_text(str(process.pid), encoding="ascii")
    guest = None
    report = {"pid": process.pid, "launch_mode": options.mode,
              "mouse_helper_running": False, "host_input_injected": False,
              "NK_sha256": hashlib.sha256((ROOT / "build/image/NK.bin").read_bytes()).hexdigest(),
              "samples": []}
    output = ROOT / "reports" / (options.tag + ".json")
    try:
        deadline = time.monotonic() + 90
        start = time.monotonic()
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Flycast exited with code {process.returncode}")
            if time.monotonic() - start < 6:
                minimize(process.pid)
            try:
                if guest is None:
                    guest = Guest(process.pid, write=True, profile=profile)
                state = guest.state()
                if state["free_RAM_bytes"] and state["diagnostic_enabled"]:
                    break
            except (RuntimeError, OSError):
                if guest is not None:
                    guest.close()
                    guest = None
            time.sleep(0.1)
        else:
            raise TimeoutError("Diagnostic desktop did not start")
        minimize(process.pid)
        report["before"] = {"state": guest.state(), "windows": guest.windows()}
        ram = guest.read(guest.ram, 16 * 1024 * 1024)
        probe_magic = struct.pack("<II", 0xDC212EA5, 0x5A455850)
        probe = ram.find(probe_magic)
        while probe >= 0:
            values = struct.unpack_from("<20I", ram, probe)
            if values[3] == 0 and values[4] == 5 and values[5] <= 4 and 0 < values[19] <= 24:
                break
            probe = ram.find(probe_magic, probe + 8)
        if probe >= 0:
            names = "magic1 magic2 instance previous show load_calls load_result load_error proc_calls pie read write pie_error read_error write_error stored_instance stored_pie stored_read stored_write heartbeat".split()
            report["explorer_startup"] = dict(zip(names, struct.unpack_from("<20I", ram, probe)))
            report["explorer_startup"]["coInit"] = struct.unpack_from("<I", ram, probe + 336)[0]
            report["explorer_startup"]["dependencies"] = list(struct.unpack_from("<6I", ram, probe + 340))
            report["explorer_startup"]["retry_result"], report["explorer_startup"]["retry_error"] = struct.unpack_from("<2I", ram, probe + 364)
            print(json.dumps({"explorer_startup": report["explorer_startup"]}), flush=True)
        if options.browser_log:
            try:
                data = guest.read_file(r"\webview-probe.bin")
            except OSError:
                data = b""
            report["browser_initialization_before"] = [
                dict(zip("magic1 magic2 stage result error tick pid tid".split(), row))
                for row in struct.iter_unpack("<8I", data)]
            print(json.dumps({"browser_initialization": report["browser_initialization_before"]}), flush=True)
        if options.exports:
            report["browser_exports"] = [guest.command(11, index, path="webview.dll") for index in range(4)]
            print(json.dumps({"exports": [{"address": hex(s["result"]), "error": s["error"]}
                                           for s in report["browser_exports"]]}), flush=True)
        guest.framebuffer(ROOT / "reports" / (options.tag + "-before.png"))
        report["launch"] = guest.command(1, options.mode, path=r"\windows\iexplore.exe")
        print(json.dumps({"pid": process.pid, "launch_result": report["launch"]["result"],
                          "error": report["launch"]["error"]}), flush=True)
        launched = time.monotonic()
        for delay in sorted(set((0, 2, 5, 10, 20, options.seconds))):
            if delay > options.seconds:
                continue
            while time.monotonic() - launched < delay:
                time.sleep(min(0.2, delay - (time.monotonic() - launched)))
            sample = {"seconds": round(time.monotonic() - launched, 2),
                      "state": guest.state(), "windows": guest.windows()}
            report["samples"].append(sample)
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"seconds": sample["seconds"], "windows": sample["windows"]["total"],
                              "titles": [x["title"] for x in sample["windows"]["windows"] if x["visible"]],
                              "mouse_edges": sample["state"]["mouse_edges"]}), flush=True)
        guest.framebuffer(ROOT / "reports" / (options.tag + "-after.png"))
        if options.browser_log:
            try:
                data = guest.read_file(r"\webview-probe.bin")
            except OSError:
                data = b""
            report["browser_initialization_after"] = [
                dict(zip("magic1 magic2 stage result error tick pid tid".split(), row))
                for row in struct.iter_unpack("<8I", data)]
            output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"browser_initialization_after": report["browser_initialization_after"]}), flush=True)
    finally:
        if guest is not None:
            guest.close()
        if not options.keep and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    main()
