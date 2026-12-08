"""Build an isolated CE 2.12 xplorer test image and a Flycast run folder."""
import argparse
import configparser
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from complete_bin import complete_rom_files

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
BUILD = ROOT / "build/xplorer-test"
WORK = BUILD / "image"
RUN = ROOT / "run/XPLORER_SH4_TEST"


def command(arguments, cwd=ROOT):
    result = subprocess.run([str(value) for value in arguments], cwd=cwd,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    if result.stdout:
        print(result.stdout.decode("utf-8", errors="replace"), end="", flush=True)
    result.check_returncode()


def manifest():
    paths = [RUN / name for name in ("NK.bin", "START_XPLORER.exe", "MOUSE_CE212.exe", "README.txt")]
    paths += [RUN / "flycast/flycast.exe", RUN / "flycast/emu.cfg.template"]
    paths += [path for path in (RUN / "disc").iterdir() if path.is_file()]
    data = {path.relative_to(RUN).as_posix(): {"bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in paths}
    (RUN / "manifest.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ram-mb", type=int, choices=(16, 32), default=16)
    args = parser.parse_args()
    WORK.resolve().relative_to((ROOT / "build").resolve())
    RUN.resolve().relative_to((ROOT / "run").resolve())
    WORK.mkdir(parents=True, exist_ok=True)
    command([sys.executable, ROOT / "tools/build_xplorer.py"])
    command([sys.executable, ROOT / "tools/build_bridge.py", "--shell", "xplorer",
             "--diagnostics", "--out", BUILD / "bridge"])
    seed = ROOT / "build/image"
    for path in seed.iterdir():
        if path.is_file() and path.suffix.lower() not in (".bin", ".tmp", ".log"):
            shutil.copy2(path, WORK / path.name)
    shutil.copytree(seed / "OS", WORK / "OS", dirs_exist_ok=True)
    shutil.copy2(ROOT / "build/xplorer-sh4/xplorer.exe", WORK / "OS/xplorer.exe")
    shutil.copy2(BUILD / "bridge/dcdesktop.exe", WORK / "OS/dcdesktop.exe")
    bib = (seed / "platform.bib").read_text(encoding="ascii")
    if any(line.split() and line.split()[0] == "xplorer.exe" for line in bib.splitlines()):
        raise ValueError("The CE 2.12 seed already contains a test shell")
    bib = bib.replace("FILES\n", "xplorer.exe $(_FLATRELEASEDIR)\\OS\\xplorer.exe NK S\nFILES\n", 1)
    (WORK / "platform.bib").write_text(bib, encoding="ascii")
    environment = os.environ.copy()
    environment.update({"CEVersion": "212", "CESubsystem": "windowsce,2.12",
        "CEConfigName": "DreamcastXplorerTest", "COUNTRY": "USA", "_HOSTCPUTYPE": "i386",
        "_TGTPROJ": "DRAGON", "_DEPTREES": "winceos gemini", "_PUBLICROOT": str(SDK),
        "WCEDREAMCASTROOT": str(SDK), "_FLATRELEASEDIR": str(WORK), "IMGNOCOMM": "1",
        "IMGNOPCMCIA": "1", "IMGNOCEDDK": "1"})
    environment["PATH"] = str(SDK / "tools") + ";" + environment["PATH"]
    result = subprocess.run([str(SDK / "tools/makeimg.exe")], cwd=WORK, env=environment,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (BUILD / "makeimg.log").write_text(result.stdout.decode("cp1252", errors="replace"), encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"makeimg failed; see {BUILD / 'makeimg.log'}")
    files = bib.split("FILES\n", 1)[1].splitlines()
    sources = {}
    for line in files:
        fields = line.split()
        if len(fields) >= 4:
            sources[fields[0]] = WORK / ("OS" if "\\OS\\" in fields[1] else "") / fields[0]
    nk = WORK / "NK.bin"
    completion = complete_rom_files(nk, sources)
    command([sys.executable, ROOT / "tools/package_image.py", "--nk", nk,
             "--wrapped", BUILD / "0winceos.bin", "--out", BUILD / "disc"])
    RUN.mkdir(parents=True, exist_ok=True)
    shutil.copytree(BUILD / "disc", RUN / "disc", dirs_exist_ok=True)
    shutil.copy2(nk, RUN / "NK.bin")
    profile = RUN / "flycast"
    profile.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "run/DREAMCAST_CE212_RUN/flycast/flycast.exe", profile / "flycast.exe")
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read(ROOT / "run/DREAMCAST_CE212_RUN/flycast/emu.cfg.template", encoding="utf-8")
    config["config"]["Dreamcast.RamMod32MB"] = "yes" if args.ram_mb == 32 else "no"
    with (profile / "emu.cfg.template").open("w", encoding="utf-8") as stream:
        config.write(stream)
    compiler = Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe")
    command([compiler, "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+",
             "/out:" + str(RUN / "START_XPLORER.exe"), ROOT / "tools/Launcher.cs", ROOT / "tools/ProcessTools.cs"])
    command([compiler, "/nologo", "/target:winexe", "/platform:x64", "/r:System.Windows.Forms.dll",
             "/optimize+", "/out:" + str(RUN / "MOUSE_CE212.exe"), ROOT / "tools/MouseBridge.cs", ROOT / "tools/ProcessTools.cs"])
    readme = f"""Тест xplorer / Dreamcast SH-4 / Windows CE 2.12

Запустите START_XPLORER.exe. Flycast открывается свёрнутым с пониженным приоритетом.
Разверните и активируйте его вручную для проверки мыши и клавиатуры.
Двойное нажатие на My Device открывает файловый менеджер.
Start открывает Run, About и Task Manager. About показывает фактическую версию CE.
Для остановки: START_XPLORER.exe --stop

В Flycast выбрано {args.ram_mb} МиБ основной RAM. Ядро и карта памяти CE 2.12 рассчитаны
на 16 МиБ; дополнительная память режима 32 МиБ пока не включена в карту памяти CE.
Это проверка тестовой оболочки. Образ Pocket PC 2000 или CE 3.0 ещё не собран.
Включены диагностические команды службы изображения/ввода для автоматической проверки.
Документы и реестр находятся в RAM и теряются при перезапуске.
Лог эмулятора: flycast\\flycast.log. Контрольные суммы: manifest.json.
"""
    (RUN / "README.txt").write_text(readme, encoding="utf-8")
    report = {"target": "Dreamcast SH4 xplorer test", "CE_version": "2.12", "shell": "xplorer",
        "Flycast_RAM_MB": args.ram_mb, "CE_memory_map_MB": 16, "diagnostics_enabled": True,
        "NK_bin": {"path": str(nk), "bytes": nk.stat().st_size,
                   "sha256": hashlib.sha256(nk.read_bytes()).hexdigest()},
        "BIN_file_completion": completion, "runtime_verified": False,
        "run_folder": str(RUN), "CE3_kernel_included": False}
    (ROOT / "reports/xplorer-test-image.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    manifest()
    print(f"xplorer test folder: {RUN}; NK.bin={nk.stat().st_size} bytes; Flycast RAM={args.ram_mb} MiB", flush=True)


if __name__ == "__main__":
    main()
