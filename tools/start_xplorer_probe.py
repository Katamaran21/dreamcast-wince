"""Start a fresh, hidden xplorer test guest without host mouse or keyboard hooks."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from guest_debug import Guest, ROOT


def hide(pid):
    user = c.WinDLL("user32")
    callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user.EnumWindows.argtypes = [callback_type, w.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.ShowWindow.argtypes = [w.HWND, c.c_int]

    @callback_type
    def callback(window, parameter):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(window, c.byref(owner))
        if owner.value == pid:
            user.ShowWindow(window, 0)  # SW_HIDE; never activate a host window.
        return True

    user.EnumWindows(callback, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ram-mb", type=int, choices=(16, 32), default=16)
    args = parser.parse_args()
    source = ROOT / "run/XPLORER_SH4_TEST"
    target = ROOT / "run" / (f"xplorer-probe-{args.ram_mb}-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    target.resolve().relative_to((ROOT / "run").resolve())
    shutil.copytree(source / "disc", target / "disc")
    shutil.copy2(source / "NK.bin", target / "NK.bin")
    profile = target / "flycast"
    profile.mkdir()
    shutil.copy2(source / "flycast/flycast.exe", profile / "flycast.exe")
    config = (source / "flycast/emu.cfg.template").read_text(encoding="utf-8")
    config = config.replace("@PROFILE@", str(profile)).replace("@DISC@", str(target / "disc"))
    config = config.replace("Dreamcast.RamMod32MB = no", "Dreamcast.RamMod32MB = yes" if args.ram_mb == 32 else "Dreamcast.RamMod32MB = no")
    config = config.replace("Dreamcast.RamMod32MB = yes", "Dreamcast.RamMod32MB = no" if args.ram_mb == 16 else "Dreamcast.RamMod32MB = yes")
    (profile / "emu.cfg").write_text(config, encoding="utf-8")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    with (profile / "host.log").open("wb") as output:
        process = subprocess.Popen([str(profile / "flycast.exe"), str(target / "disc/disc.gdi")],
            cwd=profile, stdout=output, stderr=subprocess.STDOUT, startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (profile / "last.pid").write_text(str(process.pid))
    record = {"pid": process.pid, "profile": str(profile), "Flycast_RAM_MB": args.ram_mb,
        "NK_sha256": hashlib.sha256((target / "NK.bin").read_bytes()).hexdigest(),
        "mouse_helper_running": False, "host_focus_requested": False, "host_keyboard_input": False}
    guest = None
    try:
        end = time.monotonic() + 90
        last_error = None
        while time.monotonic() < end:
            hide(process.pid)
            if process.poll() is not None:
                raise RuntimeError(f"Flycast exited with code {process.returncode}")
            try:
                if guest is None:
                    guest = Guest(process.pid, write=True, profile=profile)
                state = guest.state()
                if state["explorer_exit"] == 259 and state["polls"] > 20:
                    break
            except (OSError, RuntimeError) as error:
                last_error = str(error)
                if guest:
                    guest.close()
                guest = None
            time.sleep(.25)
        else:
            raise TimeoutError("xplorer startup not ready: " + str(last_error))
        hide(process.pid)
        windows = guest.windows()
        visible = [entry for entry in windows["windows"] if entry["visible"]]
        assert sum(entry["class"] == "XplorerDesktop" for entry in visible) == 1, windows
        assert sum(entry["class"] == "XplorerTaskbar" for entry in visible) == 1, windows
        assert guest.ram_bytes == args.ram_mb * 1024 * 1024
        record.update(boot_passed=True, RAM_bytes=guest.ram_bytes, state=state, windows=windows)
        guest.framebuffer(ROOT / "reports" / f"xplorer-{args.ram_mb}-desktop.png")
        path = ROOT / "reports" / f"xplorer-{args.ram_mb}-boot.json"
        path.write_text(json.dumps(record, indent=2) + "\n")
        print(json.dumps({"boot_passed": True, "pid": process.pid, "profile": str(profile),
                          "RAM_bytes": guest.ram_bytes, "free_RAM_bytes": state["free_RAM_bytes"]}), flush=True)
    except Exception:
        process.terminate()
        raise
    finally:
        if guest:
            guest.close()


if __name__ == "__main__":
    main()
