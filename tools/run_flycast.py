"""Launch the test disc in an isolated Flycast profile with 16 MiB main RAM."""
import argparse
import configparser
import ctypes
from ctypes import wintypes
from pathlib import Path
import shutil
import subprocess
import time
import threading

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r"D:\DownloadNEW\flycast-x86_64-pc-windows-msvc\bin")
PROFILE = ROOT / "run/flycast"


def minimize_windows(pid):
    user = ctypes.WinDLL("user32")
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            user.ShowWindow(hwnd, 7)  # SW_SHOWMINNOACTIVE: never take host focus.
        return True
    for _ in range(40):
        user.EnumWindows(callback, 0)
        time.sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disc", type=Path, default=ROOT / "build/disc-test/disc.gdi")
    parser.add_argument("--gdb", action="store_true")
    parser.add_argument("--serial", action="store_true")
    parser.add_argument("--show-window", action="store_true")
    args = parser.parse_args()
    if not args.disc.is_file():
        raise FileNotFoundError(args.disc)
    PROFILE.mkdir(parents=True, exist_ok=True)
    executable = PROFILE / "flycast.exe"
    if not executable.exists():
        shutil.copy2(SOURCE / "flycast.exe", executable)
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read(SOURCE / "emu.cfg", encoding="utf-8")
    cfg = config["config"]
    cfg.update({"UseReios": "yes", "Dreamcast.RamMod32MB": "no",
                "Debug.SerialConsoleEnabled": "yes" if args.serial else "no", "Debug.SerialPTY": "no",
                "Debug.GDBEnabled": "yes" if args.gdb else "no", "Debug.GDBPort": "3263",
                "Debug.GDBWaitForConnection": "no", "DiscordPresence": "no",
                "UploadCrashLogs": "no", "FetchBoxart": "no", "Dreamcast.ContentPath": str(args.disc.parent),
                "Dreamcast.AutoLoadState": "no", "Dreamcast.AutoSaveState": "no",
                "Dreamcast.Region": "1", "Dreamcast.Cable": "0", "Dreamcast.Language": "1"})
    for name in ("SavePath", "SavestatePath", "VMUPath", "MappingsPath", "BiosPath"):
        directory = PROFILE / name
        directory.mkdir(exist_ok=True)
        cfg["Dreamcast." + name] = str(directory)
    inputs = config["input"]
    inputs.update({"device1": "0", "device1.1": "1", "device1.2": "10",
                   "device2": "5", "device2.1": "10", "device2.2": "10",
                   "device3": "6", "device3.1": "10", "device3.2": "10",
                   "device4": "10", "device4.1": "10", "device4.2": "10",
                   "maple_sdl_keyboard": "1", "maple_sdl_mouse": "2"})
    config["network"].update({"Enable": "no", "EmulateBBA": "no"})
    config["log"].update({"LogToFile": "yes", "LogToConsole": "yes", "Verbosity": "4"})
    config["window"].update({"fullscreen": "no", "maximized": "no", "left": "60", "top": "60",
                            "width": "800", "height": "600"})
    with (PROFILE / "emu.cfg").open("w", encoding="utf-8") as stream:
        config.write(stream)
    log = ROOT / "build/logs" / ("flycast-" + time.strftime("%Y%m%d-%H%M%S") + ".log")
    with log.open("wb") as stream:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 1 if args.show_window else 7
        process = subprocess.Popen([str(executable), str(args.disc.resolve())], cwd=PROFILE,
                                   stdout=stream, stderr=subprocess.STDOUT, startupinfo=startup,
                                   creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        if not args.show_window:
            threading.Thread(target=minimize_windows, args=(process.pid,), daemon=True).start()
        (PROFILE / "last.pid").write_text(str(process.pid))
        (PROFILE / "last.log").write_text(str(log))
        print(f"Flycast PID={process.pid}; log={log}; main RAM=16 MiB", flush=True)
        code = process.wait()
    print(f"Flycast exited: {code}", flush=True)


if __name__ == "__main__":
    main()
