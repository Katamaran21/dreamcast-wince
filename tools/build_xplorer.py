"""Build the supplied xplorer sources for a Dreamcast SH-4 graphics smoke test.

The available SDK and COREDLL are CE 2.12. This produces a CE 2.12 application,
not a CE 3.0 kernel or a Pocket PC 2000 image.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pefile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "xplorer"
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
TOOLCHAIN = Path(r"D:\wince-dc\vendor\sh-toolchain\bin\I386")
SDKLIB = ROOT / "vendor/pb212/common/sdk-sh4-retail"
OUT = ROOT / "build/xplorer-sh4"
SOURCES = ("main.c", "xplorer_view.c", "xplorer_icons.c", "xplorer_desktop.c",
           "xplorer_taskbar.c", "xplorer_taskmgr.c", "xplorer_run.c", "xplorer_navglyph.c")


def run(arguments, environment, label):
    logs = OUT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / (label + ".command.txt")).write_text(subprocess.list2cmdline(arguments) + "\n")
    result = subprocess.run(arguments, cwd=OUT, env=environment,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    output = result.stdout.decode("cp1252", errors="replace")
    (logs / (label + ".log")).write_text(output, encoding="utf-8")
    if result.returncode:
        print(output, flush=True)
        raise RuntimeError(f"{label}: return code {result.returncode}")


def main():
    OUT.resolve().relative_to((ROOT / "build").resolve())
    OUT.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["PATH"] = str(TOOLCHAIN / "SH") + ";" + str(TOOLCHAIN) + ";" + environment["PATH"]
    objects = []
    for name in SOURCES:
        source = SOURCE / name
        obj = OUT / (source.stem + ".obj")
        arguments = [str(TOOLCHAIN / "SH/cl.exe"), "/nologo", "/c", "/W3", "/Gy", "/O1",
                     "/QSsh4", "-DUNDER_CE=212", "-D_WIN32_WCE=212", "-DUNICODE", "-D_UNICODE",
                     "-DSH4=1", "-DSHx=1", "-DXPLORER_DREAMCAST_SDK=1", "-DXPLORER_KERNEL_TEST=1",
                     "/I" + str(SDK / "inc"), "/I" + str(SOURCE),
                     "/Fo" + str(obj), str(source)]
        run(arguments, environment, source.stem + ".compile")
        objects.append(obj)
    output = OUT / "xplorer.exe"
    arguments = [str(TOOLCHAIN / "link.exe"), "/nologo", "/machine:SH4",
                 "/subsystem:windowsce,2.12", "/entry:WinMain", "/nodefaultlib",
                 "/incremental:no", "/opt:ref", "/opt:icf", "/out:" + str(output),
                 "/map:" + str(output.with_suffix(".map"))]
    arguments.extend(str(path) for path in objects)
    arguments.extend(str(SDKLIB / (name + ".lib")) for name in ("coredll", "corelibc"))
    run(arguments, environment, "xplorer.link")
    pe = pefile.PE(str(output))
    if pe.FILE_HEADER.Machine != 0x1A6 or pe.OPTIONAL_HEADER.Subsystem != 9:
        raise ValueError("Expected a Windows CE SH-4 executable")
    imports = {dll.dll.decode("ascii").casefold():
               [item.name.decode("ascii") if item.name else item.ordinal for item in dll.imports]
               for dll in pe.DIRECTORY_ENTRY_IMPORT}
    if set(imports) != {"coredll.dll"}:
        raise ValueError(f"Unexpected dependencies: {list(imports)}")
    core_path = ROOT / "build/modules/coredll.dll"
    core = pefile.PE(str(core_path))
    exports = {symbol.ordinal for symbol in core.DIRECTORY_ENTRY_EXPORT.symbols}
    exports.update(symbol.name.decode("ascii") for symbol in core.DIRECTORY_ENTRY_EXPORT.symbols if symbol.name)
    missing = [symbol for symbol in imports["coredll.dll"] if symbol not in exports]
    if missing:
        raise ValueError(f"CE 2.12 COREDLL does not export: {missing}")
    report = {
        "path": str(output), "bytes": output.stat().st_size,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "architecture": "SH4", "PE_machine": "0x01A6", "subsystem": "Windows CE 2.12",
        "purpose": "xplorer test shell for initial GWES/GDI, filesystem and input checks",
        "imports": imports, "unresolved_imports": missing,
        "checked_coredll": {"path": str(core_path), "sha256": hashlib.sha256(core_path.read_bytes()).hexdigest()},
        "source_files": {name: hashlib.sha256((SOURCE / name).read_bytes()).hexdigest()
                         for name in SOURCES + ("xplorer.h", "dreamcast_compat.h")},
        "SDK": str(SDK), "import_libraries": str(SDKLIB),
        "runtime_verified": False, "CE3_kernel_included": False,
        "startup_logging": "XPLORER: starting / desktop and taskbar ready / class registration failure; CE version and RAM",
        "Pocket_PC_2000_components_included": False,
        "next_step": "Validate against CE 3.0 SH-4 COREDLL/import libraries when those components are available."
    }
    (ROOT / "reports/xplorer-sh4-build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"xplorer.exe: {report['bytes']} bytes; SH-4 / CE 2.12; COREDLL imports verified", flush=True)


if __name__ == "__main__":
    main()
