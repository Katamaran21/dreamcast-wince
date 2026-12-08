"""Link Microsoft's original CE 2.12 SH-4 desktop libraries in a separate build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import struct
import sys

import pefile


ROOT = Path(__file__).resolve().parents[1]
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
TOOLCHAIN = Path(r"D:\wince-dc\vendor\sh-toolchain\bin\I386")
PB = ROOT / "vendor/pb212"
COMMON = PB / "common/sh4-retail"
SHELL = PB / "wceshell/sh4-retail"
APPS = PB / "wceapps/sh4-retail"
SDKLIB = PB / "common/sdk-sh4-retail"
OUT = ROOT / "build/modules"


def control_panel_resources():
    """Merge the original landscape CPL resources and rebase icon image IDs."""
    components = "cplmain datetime display colorscheme keyboard mouse sounds system power owner password network comm dialing pointercmn backlight stylus sip remove".split()
    records = []
    next_icon = 1
    seen = set()
    for component in components:
        for suffix in ("l.res", "lnl.res"):
            path = SHELL / (component + suffix)
            data = path.read_bytes()
            current, icons = [], {}
            offset = 0
            while offset < len(data):
                size, header = struct.unpack_from("<II", data, offset)
                end = (offset + header + size + 3) & ~3
                if end > len(data) or header < 32:
                    raise ValueError(f"Bad RES record in {path}")
                record = bytearray(data[offset:end])
                def identifier(position):
                    first = struct.unpack_from("<H", record, position)[0]
                    if first == 0xFFFF:
                        return struct.unpack_from("<H", record, position + 2)[0], position + 4
                    start = position
                    while struct.unpack_from("<H", record, position)[0]:
                        position += 2
                    return record[start:position].decode("utf-16-le"), position + 2
                kind, position = identifier(8)
                name_position = position
                name, position = identifier(position)
                if size:
                    if kind == 3:
                        icons[name] = next_icon
                        struct.pack_into("<H", record, name_position + 2, next_icon)
                        name = next_icon
                        next_icon += 1
                    current.append((kind, name, header, size, record))
                offset = end
            for kind, name, header, size, record in current:
                if kind == 14:
                    count = struct.unpack_from("<H", record, header + 4)[0]
                    for i in range(count):
                        position = header + 6 + i * 14 + 12
                        old = struct.unpack_from("<H", record, position)[0]
                        if old not in icons:
                            raise ValueError(f"Group icon refers to absent image in {path}")
                        struct.pack_into("<H", record, position, icons[old])
                if (kind, name) in seen:
                    raise ValueError(f"Duplicate RES type/name {kind}/{name} in {path}")
                seen.add((kind, name))
                records.append(record)
    destination = OUT / "cplmain.res"
    destination.write_bytes(bytes.fromhex("0000000020000000ffff0000ffff000000000000000000000000000000000000") + b"".join(records))
    return destination


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def link_module(name, source, extension, entry, extras=(), resource=True):
    output = OUT / (name + extension)
    inputs = [source / (name + ".lib")]
    if resource:
        inputs.append(source / (name + ".res"))
    inputs.extend(extras)
    inputs.extend([SDKLIB / "coredll.lib", SDKLIB / "corelibc.lib"])
    definition = source / (name + ".def")
    args = [str(TOOLCHAIN / "link.exe"), "/nologo", "/machine:SH4",
            "/subsystem:windowsce,2.12", "/nodefaultlib", "/incremental:no",
            "/opt:ref", "/opt:icf", "/entry:" + entry, "/out:" + str(output),
            "/map:" + str(output.with_suffix(".map"))]
    if name == "explorer":
        # Load WEBVIEW/WININET before Explorer's InitApplication. The Dreamcast
        # SDK's WININET returns DLL_INIT_FAILED on its first dynamic load there;
        # Explorer otherwise falls back to launching IE again for every HTML file.
        args.append("/include:__imp__PieLoadRegistrySettings")
    if extension != ".exe":
        args.append("/dll")
        if not definition.exists():
            raise FileNotFoundError(definition)
        args.append("/def:" + str(definition))
        inputs.append(definition)
    for path in inputs:
        if not path.exists():
            raise FileNotFoundError(path)
    args.extend(str(path) for path in inputs if path != definition)
    env = os.environ.copy()
    env["PATH"] = str(TOOLCHAIN) + ";" + str(TOOLCHAIN / "SH") + ";" + env["PATH"]
    log_dir = ROOT / "build/logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / (name + ".command.txt")).write_text(subprocess.list2cmdline(args) + "\n", encoding="utf-8")
    process = subprocess.run(args, env=env, cwd=OUT, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
    log = process.stdout.decode("cp1252", errors="replace")
    (log_dir / (name + ".link.log")).write_text(log, encoding="utf-8")
    if process.returncode:
        print(log, flush=True)
        raise RuntimeError(f"{name} link failed: {process.returncode}")
    pe = pefile.PE(str(output))
    if pe.FILE_HEADER.Machine != 0x1A6 or pe.OPTIONAL_HEADER.Subsystem != 9:
        raise ValueError("Output is not an SH-4 Windows CE executable")
    imports = []
    for library in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
        imports.append({"dll": library.dll.decode("ascii"),
                        "symbols": [item.name.decode("ascii") if item.name else item.ordinal
                                    for item in library.imports]})
    report = {"name": output.name, "path": str(output), "bytes": output.stat().st_size,
              "sha256": sha256(output), "PE_machine": "0x01A6", "architecture": "SH4",
              "subsystem_version": [pe.OPTIONAL_HEADER.MajorSubsystemVersion,
                                    pe.OPTIONAL_HEADER.MinorSubsystemVersion],
              "original_Microsoft_library": str(inputs[0]),
              "inputs": [{"path": str(path), "sha256": sha256(path)} for path in inputs],
              "imports": imports}
    print(f"{output.name}: {report['bytes']} bytes, original CE 2.12 / SH4", flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", default=["explorer", "commdlg", "control", "ctlpnl"])
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    ole = [SDKLIB / "uuid.lib", SDK / "lib/retail/ole32.lib", SDK / "lib/retail/oleaut32.lib"]
    asf = [SHELL / "asfuuid.lib", OUT / "asform.lib"]
    mail = [OUT / (name + ".lib") for name in ("uicom", "msgstore", "tnefutil")]
    recipes = {
        "commctrl": (COMMON, ".dll", "DllEntry", [], True, []),
        "commdlg": (COMMON, ".dll", "DllEntry", [], True, []),
        "asform": (SHELL, ".dll", "DllMain", [SHELL / "asfuuid.lib"] + ole, True, []),
        "ceshell": (SHELL, ".dll", "DllMain", asf + [OUT / "commctrl.lib"] + ole,
                    True, ["asform", "commctrl"]),
        "explorer": (SHELL, ".exe", "WinMain", asf + [OUT / "ceshell.lib", OUT / "commctrl.lib",
                     OUT / "webview.lib"] + ole, True, ["ceshell", "webview"]),
        "control": (SHELL, ".exe", "WinMain", [OUT / "commctrl.lib"], True, ["commctrl"]),
        "ctlpnl": (SHELL, ".exe", "WinMain", [], True, []),
        "taskman": (SHELL, ".exe", "WinMain", [SHELL / "shellcb.lib"], True, []),
        "imgdecmp": (SHELL, ".dll", "DllMain", ole, False, []),
        "htmlview": (SHELL, ".dll", "DllMain", asf + ole, False, ["asform"]),
        "webview": (SHELL, ".dll", "DllMain", asf + [OUT / "ceshell.lib", OUT / "imgdecmp.lib",
                    OUT / "commctrl.lib", SDK / "lib/retail/winsock.lib", SDK / "lib/retail/wininet.lib"] + ole,
                    True, ["ceshell", "imgdecmp"]),
        "iexplore": (SHELL, ".exe", "WinMain", [OUT / "webview.lib"], True, ["webview"]),
        "peghelp": (SHELL, ".exe", "WinMain", [OUT / "commctrl.lib", OUT / "htmlview.lib"],
                    True, ["commctrl", "htmlview"]),
        "intll": (SHELL, ".cpl", "DllEntry", [OUT / "commctrl.lib"], True, ["commctrl"]),
        "intlp": (SHELL, ".cpl", "DllEntry", [OUT / "commctrl.lib"], True, ["commctrl"]),
        "cplmain": (SHELL, ".cpl", "DllEntry", [OUT / "cplmain.res", OUT / "commctrl.lib",
                    OUT / "commdlg.lib", COMMON / "libxy.lib"] + ole,
                    False, ["commctrl", "commdlg"]),
        "office": (APPS, ".dll", "DllMain", [OUT / "commctrl.lib", OUT / "commdlg.lib"] + ole,
                   True, ["commctrl", "commdlg"]),
        "pword": (APPS, ".exe", "WinMain", [OUT / "office.lib", OUT / "commctrl.lib",
                  OUT / "commdlg.lib"] + ole, True, ["office"]),
        "pwwiff": (APPS, ".dll", "DllMain", [APPS / "ww6.lib", APPS / "chmap.lib"] + ole, True, []),
        "pwd_res": (APPS, ".dll", "DllMain", [], True, []),
        "riched20": (APPS, ".dll", "DllMain", [], True, []),
        "uicom": (APPS, ".dll", "DllEntry", [OUT / "commctrl.lib"] + ole, False, ["commctrl"]),
        "msgstore": (APPS, ".dll", "DllEntry", [OUT / "uicom.lib"], True, ["uicom"]),
        "tnefutil": (APPS, ".dll", "DllEntry", [OUT / "uicom.lib"], False, ["uicom"]),
        "mailutil": (APPS, ".dll", "DllMain", [OUT / "msgstore.lib"], False, ["msgstore"]),
        "labledit": (APPS, ".dll", "DllEntry", [OUT / "commctrl.lib"], True, ["commctrl"]),
        "pimprint": (APPS, ".dll", "DllMain", [OUT / "commdlg.lib"], True, ["commdlg"]),
        "smtp": (APPS, ".dll", "DllEntry", [APPS / "fechrcnv.lib"] + mail +
                 [SDK / "lib/retail/winsock.lib"], True, ["uicom", "msgstore", "tnefutil"]),
        "imap4": (APPS, ".dll", "DllEntry", mail + [SDK / "lib/retail/winsock.lib", OUT / "commctrl.lib"],
                  True, ["uicom", "msgstore", "tnefutil", "commctrl"]),
        "pmail": (APPS, ".exe", "WinMainCRTStartup", mail + [OUT / "labledit.lib", OUT / "commctrl.lib"] + ole,
                  True, ["uicom", "msgstore", "tnefutil", "labledit"]),
    }
    report_path = ROOT / "reports/desktop-build.json"
    previous = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    results = {item["name"]: item for item in previous.get("modules", [])}
    visited = set()

    def build(name):
        if name in visited:
            return
        if name not in recipes:
            raise ValueError("Unknown module: " + name)
        source, extension, entry, extras, resource, dependencies = recipes[name]
        for dependency in dependencies:
            build(dependency)
        if name == "cplmain":
            control_panel_resources()
        result = link_module(name, source, extension, entry, extras, resource)
        results[result["name"]] = result
        visited.add(name)
        report_path.write_text(json.dumps({"modules": list(results.values()),
                                           "native_desktop_boot_verified": False}, indent=2) + "\n",
                               encoding="utf-8")

    for name in args.modules:
        build(name)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
