"""Stage a separate 16 MiB Dreamcast CE 2.12 image with the original Explorer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pefile
from complete_bin import complete_rom_files

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
SEED = SDK / "image"
BUILT = ROOT / "build/modules"
PB = ROOT / "vendor/pb212"
WORK = ROOT / "build/image"
LOG = ROOT / "build/logs"


def evaluate(expression, flags):
    tokens = re.findall(r"[A-Za-z_]\w*|&&|\|\||[!()]", expression)
    if "".join(tokens) != "".join(expression.split()):
        raise ValueError("Unsupported CESYSGEN expression: " + expression)
    operators = {"&&": "and", "AND": "and", "||": "or", "OR": "or", "!": "not", "NOT": "not"}
    code = " ".join(operators[token] if token in operators else token if token in ("(", ")")
                    else str(bool(flags.get(token, False))) for token in tokens)
    return bool(eval(code, {"__builtins__": {}}, {}))


def select(text, flags, values):
    stack, output = [], []
    for line in text.splitlines():
        tag = re.match(r"\s*;\s*@CESYSGEN\s+(IF|ELSE|ENDIF)\b(.*)", line)
        legacy = re.match(r"\s*(IF|ELSE|ENDIF)\b(.*)", line)
        if tag or legacy:
            kind, expression = (tag or legacy).groups()
            expression = expression.strip()
            if kind == "IF":
                if tag:
                    condition = evaluate(expression, flags)
                else:
                    negate = expression.endswith("!")
                    expression = expression.rstrip("! ")
                    if "=" in expression:
                        key, value = expression.split("=", 1)
                        condition = str(values.get(key, "")) == value
                    else:
                        condition = bool(values.get(expression, ""))
                    if negate:
                        condition = not condition
                stack.append(condition)
            elif kind == "ELSE":
                stack[-1] = not stack[-1]
            else:
                if not stack:
                    raise ValueError("Unbalanced input directives")
                stack.pop()
            continue
        if all(stack):
            output.append(line)
    if stack:
        raise ValueError("Unclosed input directives")
    return "\n".join(output) + "\n"


def localize(text, trees):
    definitions = {}
    strings = "\n".join((PB / tree / "intltrns-usa" / (tree + ".str")).read_text(encoding="cp1252")
                        for tree in trees)
    for match in re.finditer(r"^\s*#define\s+(LOC_\w+)\s+([^\r\n]+)", strings, re.M):
        value = match[2].strip()
        if value.startswith("~"):
            value = value[1:]
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
        definitions[match[1]] = value
    def translate(match):
        key = match[0]
        if key.startswith("ALOC_"):
            key = key[1:]
        if key not in definitions:
            raise ValueError("Absent original localization: " + key)
        return definitions[key]
    text = re.sub(r"\bA?LOC_\w+\b", translate, text)
    return text


def shell_registry(flags, values):
    text = (PB / "wceshell/files/wceshell.reg").read_text(encoding="cp1252")
    text = localize(select(text, flags, values), ["wceshell"])
    text = re.sub(r"\[HKEY_LOCAL_MACHINE\\init\][^\[]*", "", text, flags=re.I)
    return text


def exports(path):
    pe = pefile.PE(str(path))
    if pe.FILE_HEADER.Machine != 0x1A6:
        raise ValueError("Non-SH4 module: " + str(path))
    symbols = {}
    for item in getattr(getattr(pe, "DIRECTORY_ENTRY_EXPORT", None), "symbols", []):
        symbols[item.ordinal] = item
        if item.name:
            symbols[item.name.decode("ascii")] = item
    return pe, symbols


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args, name, env, cwd=WORK):
    LOG.mkdir(parents=True, exist_ok=True)
    (LOG / (name + ".command.txt")).write_text(subprocess.list2cmdline(args) + "\n")
    with (LOG / (name + ".log")).open("wb") as stream:
        process = subprocess.run(args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT)
    if process.returncode:
        print((LOG / (name + ".log")).read_text(encoding="cp1252", errors="replace")[-10000:])
        raise RuntimeError(f"{name} failed: {process.returncode}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", choices=["scif", "retail"], default="scif")
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    WORK.resolve().relative_to(ROOT.resolve())
    WORK.mkdir(parents=True, exist_ok=True)
    # Copy inputs only. Neither the SDK nor the existing Dreamcast build is modified.
    shutil.copytree(SEED, WORK, dirs_exist_ok=True)
    for path in SEED.iterdir():
        if path.is_file() and path.suffix.lower() in (".txt", ".inf", ".cfg", ".lex"):
            shutil.copy2(path, WORK / path.name)
    for name in ("nknodbg.exe", "nknodbg.map", "nkscifkd.exe", "nkscifkd.map", "wince.nls"):
        shutil.copy2(SEED / name, WORK / name)
    osdir = WORK / "OS"
    osdir.mkdir(exist_ok=True)
    modules = {}
    wanted = [path.name for path in BUILT.iterdir()
              if path.is_file() and path.suffix.lower() in (".exe", ".dll", ".cpl")]
    wanted.extend("sysstart.exe ddi.dll platutil.dll wdevice.exe wdmlib.dll wdmoem.dll wsegacd.dll timer.dll maple.dll mapledev.dll dinputx.dll ddraw.dll d3dim.dll ddhal.dll dsound.dll sndcore.dll toolhelp.dll wininet.dll winsock.dll oleaut32.dll".split())
    available = {}
    for directory in (SEED / "OS", SEED / "CoreOS_Standard", SEED / "CoreOS_HTML", BUILT):
        for path in directory.iterdir():
            if path.is_file() and path.suffix.lower() in (".exe", ".dll", ".cpl"):
                available[path.name.casefold()] = path
    available["nk.exe"] = WORK / ("nkscifkd.exe" if args.kernel == "scif" else "nknodbg.exe")
    wanted.insert(0, "nk.exe")
    pending = list(dict.fromkeys(name.casefold() for name in wanted))
    missing = []
    while pending:
        name = pending.pop(0)
        if name in modules:
            continue
        if name not in available:
            raise FileNotFoundError("Required module absent: " + name)
        source = available[name]
        pe, symbols = exports(source)
        modules[name] = {"source": str(source), "sha256": sha256(source), "bytes": source.stat().st_size,
                         "imports": {}, "exports": symbols, "pe": pe}
        for dll in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
            dependency = dll.dll.decode("ascii").casefold()
            imported = [item.name.decode("ascii") if item.name else item.ordinal for item in dll.imports]
            modules[name]["imports"][dependency] = imported
            pending.append(dependency)
    for name, module in modules.items():
        for dependency, symbols in module["imports"].items():
            for symbol in symbols:
                if symbol not in modules[dependency]["exports"]:
                    missing.append({"module": name, "dll": dependency, "symbol": symbol})
        if name != "nk.exe":
            shutil.copy2(module["source"], osdir / name)
    report = {"kernel": args.kernel, "main_RAM_bytes": 16 * 1024 * 1024,
              "unresolved_imports": missing,
              "modules": {name: {key: value for key, value in item.items() if key not in ("pe", "exports")}
                          for name, item in modules.items()}, "boot_verified": False}
    (ROOT / "reports/image-build.json").write_text(json.dumps(report, indent=2) + "\n")
    if missing:
        print(json.dumps(missing, indent=2))
        raise RuntimeError("Image has unresolved module imports")

    file_names = []
    for name in "arial.ttf tahoma.ttf cour.ttf times.ttf symbol.ttf wingding.ttf armcom.drv".split():
        shutil.copy2(SEED / "OS" / name, osdir / name)
        file_names.append(name)
    for directory in (PB / "wceshell/files", PB / "wceshell/intlfile-usa",
                      PB / "wceapps/files", PB / "wceapps/intlfile-usa"):
        for source in directory.iterdir():
            if source.suffix.lower() in (".lnk", ".2bp", ".gif", ".htm", ".pwt"):
                destination = osdir / source.name.lower()
                if source.suffix.lower() == ".lnk":
                    link = localize(source.read_text(encoding="cp1252"), ["wceshell", "wceapps"])
                    command = link.strip().split("#", 1)[1]
                    destination.write_text(f"{len(command)}#{command}", encoding="cp1252")
                else:
                    shutil.copy2(source, destination)
                file_names.append(source.name.lower())
    # Mark and localize only features whose modules are actually present.
    flags = {"CE_MODULES_GWES": True}
    for name in modules:
        stem = Path(name).stem.upper()
        flags["WCESHELL_MODULES_" + stem] = True
        flags["CE_MODULES_" + stem] = True
        flags["WCEAPPS_MODULES_" + stem] = True
    for component in "NETWORK COMM DIALING KEYBOARD PASSWORD OWNER POWER SYSTEM DISPLAY BACKLIGHT COLORSCHEME STYLUS MOUSE SOUNDS SIP REMOVE DATETIME".split():
        flags["CPLMAIN_" + component] = "cplmain.cpl" in modules
    values = {"COUNTRY": "USA", "DISPLAY_CX": "640", "INITNOCOMM": "1", "IMGNOCOMM": "1"}
    common = select((SEED / "common.reg").read_text(encoding="cp1252"), flags, values)
    for token, value in {"LOC_LCID": "409", "LOC_MENUBARFONTWEIGHT": "190", "LOC_BUTTONFONTWEIGHT": "190"}.items():
        common = common.replace(token, value)
    (WORK / "common.reg").write_text(common, encoding="cp1252")
    apps_reg = (PB / "wceapps/files/wceapps.reg").read_text(encoding="cp1252")
    apps_reg = localize(select(apps_reg, flags, values), ["wceshell", "wceapps"])
    (WORK / "gemini.reg").write_text(shell_registry(flags, values) + apps_reg, encoding="cp1252")
    platform = select((SEED / "platform.reg").read_text(encoding="cp1252"), flags, values)
    platform += '''
[HKEY_LOCAL_MACHINE\\init]
"Autorun"="dcdesktop.exe"
"Launch40"="wdevice.exe"
"Depend40"=hex:1e,00
"Launch60"="sysstart.exe"
"Depend60"=hex:28,00
[HKEY_LOCAL_MACHINE\\DisplaySettings]
"GDIWidth"=dword:280
"GDIHeight"=dword:1e0
[HKEY_LOCAL_MACHINE\\SYSTEM\\GDI\\FontAlias]
"MS Sans Serif"="Tahoma"
"System"="Tahoma"
'''
    (WORK / "platform.reg").write_text(platform, encoding="cp1252")

    dat = '''root:-Directory("Program Files")
root:-Directory("My Documents")
Directory("\\Windows"):-Directory("Desktop")
Directory("\\Windows"):-Directory("Programs")
Directory("\\Windows"):-Directory("Recent")
Directory("\\Windows"):-Directory("Favorites")
Directory("\\Windows"):-Directory("Help")
Directory("\\Windows\\Programs"):-File("Windows Explorer.lnk", "\\Windows\\explore.lnk")
Directory("\\Windows\\Programs"):-File("Internet Explorer.lnk", "\\Windows\\iexplore.lnk")
Directory("\\Windows\\Desktop"):-File("Internet Explorer.lnk", "\\Windows\\iexplore.lnk")
root:-File("Control Panel.lnk", "\\Windows\\control.lnk")
'''
    apps_dat = (PB / "wceapps/files/wceapps.dat").read_text(encoding="cp1252")
    dat += localize(select(apps_dat, flags, values), ["wceshell", "wceapps"])
    (WORK / "common.dat").write_text(dat, encoding="cp1252")
    for prefix in ("gemini", "platform"):
        (WORK / (prefix + ".dat")).write_text("", encoding="cp1252")
    for prefix in ("common", "gemini", "platform"):
        (WORK / (prefix + ".db")).write_text("", encoding="cp1252")
        (WORK / (prefix + ".loc")).write_text("", encoding="cp1252")
    databases = (PB / "wceshell/files/wceshell.db").read_text(encoding="cp1252")
    databases += (PB / "wceapps/files/wceapps.db").read_text(encoding="cp1252")
    databases = localize(select(databases, flags, values), ["wceshell", "wceapps"])
    (WORK / "common.db").write_text(databases, encoding="cp1252")
    (WORK / "config.bib").write_text('''MEMORY
NK       8C010000 005F0000 RAMIMAGE
RAM      8C600000 0093A000 RAM
DRIVGLOB 8CF3A000 000C6000 RESERVED
CONFIG
AUTOSIZE=ON
COMPRESSION=ON
PROFILE=OFF
KERNELFIXUPS=ON
ROMFLAGS=1
FSRAMPERCENT=0x10101011
''', encoding="ascii")
    (WORK / "common.bib").write_text("", encoding="ascii")
    (WORK / "gemini.bib").write_text("", encoding="ascii")
    kernel = "nkscifkd.exe" if args.kernel == "scif" else "nknodbg.exe"
    bib = "MODULES\nnk.exe $(_FLATRELEASEDIR)\\" + kernel + " NK SH\n"
    user_programs = set("explorer.exe control.exe ctlpnl.exe taskman.exe peghelp.exe iexplore.exe pword.exe pmail.exe".split())
    # CE 2.12 ShellExecute rejects EXEs carrying both HIDDEN and SYSTEM.
    bib += "".join(f"{name} $(_FLATRELEASEDIR)\\OS\\{name} NK {'S' if name in user_programs else 'SH'}\n"
                   for name in modules if name != "nk.exe")
    bib += "FILES\ndefault.fdf $(_FLATRELEASEDIR)\\default.fdf NK SH\n"
    bib += "initobj.dat $(_FLATRELEASEDIR)\\initobj.dat NK SH\n"
    bib += "initdb.ini $(_FLATRELEASEDIR)\\initdb.ini NK SH\n"
    bib += "wince.nls $(_FLATRELEASEDIR)\\wince.nls NK SH\n"
    bib += "".join(f"{name} $(_FLATRELEASEDIR)\\OS\\{name} NK {'U' if name.endswith('.lnk') else 'SHU'}\n"
                   for name in sorted(set(file_names)))
    (WORK / "platform.bib").write_text(bib, encoding="ascii")
    print(f"Staged {len(modules)} SH4 modules; all static imports resolved.", flush=True)
    if args.stage_only:
        return
    env = os.environ.copy()
    env.update({"CEVersion": "212", "CESubsystem": "windowsce,2.12", "CEConfigName": "DreamcastCE212",
                "COUNTRY": "USA", "_HOSTCPUTYPE": "i386", "_TGTPROJ": "DRAGON",
                "_DEPTREES": "winceos gemini", "_PUBLICROOT": str(SDK),
                "WCEDREAMCASTROOT": str(SDK), "_FLATRELEASEDIR": str(WORK),
                "IMGNOCOMM": "1", "IMGNOPCMCIA": "1", "IMGNOCEDDK": "1"})
    env["PATH"] = str(SDK / "tools") + ";" + env["PATH"]
    run([str(SDK / "tools/makeimg.exe")], "makeimg-desktop", env)
    nk = WORK / "NK.bin"
    if not nk.exists():
        raise RuntimeError("makeimg did not produce NK.bin")
    sources = {name: osdir / name for name in set(file_names)}
    sources.update({name: WORK / name for name in
                    ("default.fdf", "initobj.dat", "initdb.ini", "wince.nls")})
    report["BIN_file_completion"] = complete_rom_files(nk, sources)
    print(f"Verified ROM files; restored {report['BIN_file_completion']['added_payload_bytes']} "
          "file bytes omitted by ROMIMAGE's sparse records.", flush=True)
    report["NK_bin"] = {"path": str(nk), "bytes": nk.stat().st_size, "sha256": sha256(nk)}
    (ROOT / "reports/image-build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"NK.bin: {nk.stat().st_size} bytes; runtime boot is still unverified.", flush=True)


if __name__ == "__main__":
    main()
