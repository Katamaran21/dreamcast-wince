"""Link full Microsoft CE 2.12 core/GWES components for the Dreamcast experiment."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pefile
from coff_archive import machine, members, rename_definitions, symbols


ROOT = Path(__file__).resolve().parents[1]
PB = ROOT / "vendor/pb212/common"
OUT = ROOT / "build/modules"
TOOLCHAIN = Path(r"D:\wince-dc\vendor\sh-toolchain\bin\I386")
CORE_COMPONENTS = """coremain coreloc locusa lmem thunks serdev rectapi wmgr_c accel_c
tapilib wavelib fmtmsg cryptapi rsa32 mgdi_c corecrt coreimm coresip
shexec shcore shortcut shmisc fileopen fileinfo corestub""".split()
GWES_COMPONENTS = """pmstub wmbase immthunk gwesmain msgque loadstr gsetwinlong uibase kbdui
journal hotkey foregnd idle msgbeep audio mgbase mgblt mgblt2 mgbitmap mgdc
mgdibsec mgdraw mgrgn mgwinmgr mgtt mgfntfix mgpal mgprint
mgdrwtxt mgpalnat mgdx mgtci mgfe mgalias tchui iconcmn icon iconcurs winmgr defwndproc
gcache nclient sbcmn syscolor loadimg loadbmp caret accel clipbd timer gwectrl btnctl
cmbctl cdlctl edctl imgctl lbctl scbctl stcctl cursor mcursor msgbox column menuscrl
menubc moverlap mnotapui cascade oom startup dlgmgr dlgmnem notify notifpub notifmin
gweshare calibrui oomui menu startui""".split()
FILESYS_COMPONENTS = "fsysram fsdbase fsreg fsheap fspass fsmain".split()


def build(name, directory, components, entry, dll=False):
    OUT.mkdir(parents=True, exist_ok=True)
    logs = ROOT / "build/logs"
    logs.mkdir(parents=True, exist_ok=True)
    inputs = [directory / (component + ".lib") for component in components]
    inputs.extend(sorted(directory.glob("*.res")))
    if not dll:
        inputs.extend([PB / "sdk-sh4-retail/coredll.lib", PB / "sdk-sh4-retail/corelibc.lib"])
    definition = directory / (name + ".def")
    output = OUT / (name + (".dll" if dll else ".exe"))
    args = [str(TOOLCHAIN / "link.exe"), "/nologo", "/machine:SH4",
            "/subsystem:windowsce,2.12", "/nodefaultlib", "/incremental:no",
            "/opt:ref", "/opt:icf", "/entry:" + entry,
            "/out:" + str(output), "/map:" + str(output.with_suffix(".map"))]
    if dll:
        # This SH4 disc has no ASYNCIO component. Keep the original conditional
        # export contract, rather than invent an implementation for ordinal 1188.
        lines, active = [], []
        for line in definition.read_text(encoding="ascii").splitlines():
            tag = re.match(r"\s*;\s*@CESYSGEN\s+(IF|ELSE|ENDIF)\b(.*)", line)
            if tag:
                kind, expression = tag.groups()
                if kind == "IF":
                    tokens = re.findall(r"[A-Za-z_]\w*|&&|\|\||[!()]", expression)
                    if "".join(tokens) != "".join(expression.split()):
                        raise ValueError("Unsupported CESYSGEN expression")
                    operators = {"&&": "and", "AND": "and", "||": "or", "OR": "or", "!": "not", "NOT": "not"}
                    translated = " ".join(operators.get(token, token)
                                          if token in (*operators, "(", ")")
                                          else str(token not in ("COREDLL_ASYNCIO", "COREDLL_FPEMUL", "REMOVE_DRAGON"))
                                          for token in tokens)
                    active.append(bool(eval(translated, {"__builtins__": {}}, {})))
                elif kind == "ELSE":
                    active[-1] = not active[-1]
                else:
                    active.pop()
                continue
            if all(active):
                lines.append(line)
        if active:
            raise ValueError("Unclosed CESYSGEN condition")
        filtered_def = OUT / "coredll-full.def"
        filtered_def.write_text("\n".join(lines) + "\n", encoding="ascii")
        args.extend(["/dll", "/def:" + str(filtered_def)])
    missing = [str(path) for path in inputs if not path.exists()]
    if missing:
        raise FileNotFoundError("Missing original components: " + ", ".join(missing))
    if dll and not definition.exists():
        raise FileNotFoundError(definition)
    args.extend(str(path) for path in inputs)
    env = os.environ.copy()
    env["PATH"] = str(TOOLCHAIN) + ";" + str(TOOLCHAIN / "SH") + ";" + env["PATH"]
    if name in ("gwes", "filesys"):
        # PB first merges selected implementations into a single GWES library.
        # Raster-only and TrueType fonts are alternative implementations.
        libraries = [path for path in inputs if path.suffix.lower() == ".lib" and path.parent == directory]
        aggregate = OUT / (name + "-selected.lib")
        objects = []
        real_definitions = set()
        object_dir = OUT / (name + "-objects")
        object_dir.mkdir(parents=True, exist_ok=True)
        for library in libraries:
            for index, (member_name, payload) in enumerate(members(library)):
                if member_name.lower().endswith((".res", ".rbj")) or machine(payload) != 0x1A6:
                    # The cursor archive contains alternative 2/8-bpp RES files.
                    # PB selects resources separately from the implementation.
                    continue
                destination = object_dir / (library.stem + "-" + str(index) + ".obj")
                destination.write_bytes(payload)
                objects.append(destination)
                real_definitions.update(row["name"] for row in symbols(payload) if row["defined"])
        # The generic PB stubs contain complete fallback objects. A fallback
        # object may also define APIs implemented by selected components. Give
        # those redundant definitions private names so original implementations
        # remain the owners, and keep fallback code for unselected IME/LED parts.
        stub_changes = []
        stub_library = directory / ("gwestubs.lib" if name == "gwes" else "fsstubs.lib")
        for index, (member_name, payload) in enumerate(members(stub_library)):
            if member_name.lower().endswith((".res", ".rbj")) or machine(payload) != 0x1A6:
                continue
            filtered, changes = rename_definitions(payload, real_definitions)
            destination = object_dir / ("fallback-" + str(index) + ".obj")
            destination.write_bytes(filtered)
            objects.append(destination)
            if changes:
                stub_changes.append({"member": member_name, "symbols": changes})
        (logs / (name + "-stub-selection.json")).write_text(json.dumps(stub_changes, indent=2) + "\n", encoding="utf-8")
        merge = subprocess.run([str(TOOLCHAIN / "lib.exe"), "/nologo", "/machine:SH4",
                                "/out:" + str(aggregate)] + [str(path) for path in objects],
                               env=env, cwd=OUT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (logs / (name + ".merge.log")).write_bytes(merge.stdout)
        if merge.returncode:
            raise RuntimeError(name + " library merge failed")
        args = args[:args.index(str(inputs[0]))] + [str(aggregate)] + [str(path) for path in inputs if path not in libraries]
    (logs / (name + ".command.txt")).write_text(subprocess.list2cmdline(args) + "\n", encoding="utf-8")
    process = subprocess.run(args, env=env, cwd=OUT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = process.stdout.decode("cp1252", errors="replace")
    (logs / (name + ".link.log")).write_text(log, encoding="utf-8")
    if process.returncode:
        print(log, flush=True)
        raise RuntimeError(f"{name} link failed: {process.returncode}")
    pe = pefile.PE(str(output))
    if pe.FILE_HEADER.Machine != 0x1A6:
        raise ValueError("Core is not SH4")
    report = {"path": str(output), "bytes": output.stat().st_size,
              "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "PE_machine": "0x01A6",
              "inputs": [{"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                         for path in inputs + ([definition] if dll else [])],
              "import_DLLs": [item.dll.decode("ascii") for item in getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])],
              "export_count": len(getattr(getattr(pe, "DIRECTORY_ENTRY_EXPORT", None), "symbols", [])),
              "emulator_boot_verified": False}
    (ROOT / "reports" / (name + "-build.json")).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{output.name}: {report['bytes']} bytes; {report['export_count']} exports; SH4", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("components", nargs="*", choices=["coredll", "gwes", "filesys"],
                        default=["coredll", "gwes", "filesys"])
    args = parser.parse_args()
    if "coredll" in args.components:
        build("coredll", PB / "sh4-core", CORE_COMPONENTS, "CoreDllInit", True)
    if "gwes" in args.components:
        build("gwes", PB / "sh4-gwes", GWES_COMPONENTS, "WinMain")
    if "filesys" in args.components:
        build("filesys", PB / "sh4-filesys", FILESYS_COMPONENTS, "WinMain")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
