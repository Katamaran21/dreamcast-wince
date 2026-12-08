"""Build the SH4 display/input service with a selectable CE test shell."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pefile

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
HOST = Path(r"D:\wince-dc\vendor\sh-toolchain\bin\I386")
SOURCES = Path(r"D:\wince-dc\shell")
OUT = ROOT / "build/modules"
LOG = ROOT / "build/logs"


def run(args, env, name):
    LOG.mkdir(parents=True, exist_ok=True)
    (LOG / (name + ".command.txt")).write_text(subprocess.list2cmdline(args) + "\n")
    process = subprocess.run(args, cwd=OUT, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
    output = process.stdout.decode("cp1252", errors="replace")
    (LOG / (name + ".log")).write_text(output, encoding="utf-8")
    if process.returncode:
        print(output, flush=True)
        raise RuntimeError(f"{name}: return code {process.returncode}")


def main():
    global OUT, LOG
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostics", action="store_true")
    parser.add_argument("--shell", choices=("explorer", "xplorer"), default="explorer")
    parser.add_argument("--out", type=Path, default=OUT)
    options = parser.parse_args()
    OUT = options.out.resolve()
    relative = OUT.relative_to((ROOT / "build").resolve())
    if not relative.parts:
        parser.error("Output must be a named directory inside this project's build folder")
    if OUT != ROOT / "build/modules":
        LOG = OUT / "logs"
    OUT.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PATH"] = str(HOST / "SH") + ";" + str(HOST) + ";" + env["PATH"]
    objects = []
    for source in ("dcdesktop", "dcgfx_adapter", "dcinput_adapter"):
        obj = OUT / (source + ".obj")
        args = [str(HOST / "SH/cl.exe"), "/nologo", "/c", "/W3", "/Gy", "/O1",
                "/QSsh4", "-DUNDER_CE=212", "-D_WIN32_WCE=212", "-DUNICODE",
                "-D_UNICODE", "-DSH4=1", "-DSHx=1", "/I" + str(SDK / "inc"),
                "/I" + str(SOURCES), "/I" + str(ROOT / "src"),
                "/Fo" + str(obj), str(ROOT / "src" / (source + ".c"))]
        if options.diagnostics:
            args.insert(1, "-DCE_DESKTOP_DIAGNOSTICS=1")
        if options.shell == "xplorer":
            args.insert(1, "-DCE_DESKTOP_XPLORER=1")
        run(args, env, source + ".compile")
        objects.append(obj)
    libs = [ROOT / "vendor/pb212/common/sdk-sh4-retail/coredll.lib",
            ROOT / "vendor/pb212/common/sdk-sh4-retail/corelibc.lib"]
    libs.extend(SDK / "lib/retail" / (name + ".lib") for name in
                ("ddraw", "d3dim", "dinput", "dxguid", "mapledev", "psguid", "wdm"))
    output = OUT / "dcdesktop.exe"
    args = [str(HOST / "link.exe"), "/nologo", "/machine:SH4",
            "/subsystem:windowsce,2.12", "/entry:WinMainCRTStartup", "/nodefaultlib",
            "/incremental:no", "/opt:ref", "/opt:icf", "/out:" + str(output),
            "/map:" + str(output.with_suffix(".map"))]
    args.extend(str(path) for path in objects + libs)
    run(args, env, "dcdesktop.link")
    pe = pefile.PE(str(output))
    if pe.FILE_HEADER.Machine != 0x1A6:
        raise ValueError("Wrong PE architecture")
    report = {"path": str(output), "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
              "bytes": output.stat().st_size, "architecture": "SH4", "subsystem": "CE2.12",
              "purpose": "GWES framebuffer, Maple keyboard/pad and Flycast mouse input; launches " + options.shell,
              "shell": options.shell,
              "shell_replacement": False,
              "host_mouse_mailbox": {"command": 8, "input_only": True},
              "diagnostic_mailbox": options.diagnostics,
              "imports": {dll.dll.decode("ascii"): [i.name.decode("ascii") if i.name else i.ordinal
                                                    for i in dll.imports]
                          for dll in pe.DIRECTORY_ENTRY_IMPORT}}
    report_path = (ROOT / "reports/bridge-build.json" if OUT == ROOT / "build/modules"
                   else OUT / "bridge-build.json")
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"dcdesktop.exe: {report['bytes']} bytes, SH4 / CE 2.12", flush=True)


if __name__ == "__main__":
    main()
