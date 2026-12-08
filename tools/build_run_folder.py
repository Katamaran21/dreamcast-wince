"""Package the existing CE disc and a launcher requiring neither Python nor an SDK."""
import configparser
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "run/DREAMCAST_CE212_RUN"


def main():
    OUT.resolve().relative_to((ROOT / "run").resolve())
    disc, profile = OUT / "disc", OUT / "flycast"
    disc.mkdir(parents=True, exist_ok=True)
    profile.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / "build/disc-test").iterdir():
        if source.is_file() and source.suffix.lower() in (".gdi", ".bin", ".raw"):
            shutil.copy2(source, disc / source.name)
    shutil.copy2(ROOT / "build/image/NK.bin", OUT / "NK.bin")
    shutil.copy2(ROOT / "run/flycast/flycast.exe", profile / "flycast.exe")
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    config.read(ROOT / "run/flycast/emu.cfg", encoding="utf-8")
    cfg = config["config"]
    for name in ("SavePath", "SavestatePath", "VMUPath", "MappingsPath", "BiosPath"):
        cfg["Dreamcast." + name] = "@PROFILE@\\" + name
    cfg.update({"Dreamcast.ContentPath": "@DISC@", "Dreamcast.RamMod32MB": "no",
                "UseReios": "yes", "Debug.SerialConsoleEnabled": "no",
                "Debug.GDBEnabled": "no", "DiscordPresence": "no"})
    with (profile / "emu.cfg.template").open("w", encoding="utf-8") as stream:
        config.write(stream)
    compiler = Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe")
    subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:anycpu",
                    "/optimize+", "/out:" + str(OUT / "START_CE212.exe"),
                    str(ROOT / "tools/Launcher.cs"), str(ROOT / "tools/ProcessTools.cs")], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64",
                    "/r:System.Windows.Forms.dll", "/optimize+",
                    "/out:" + str(OUT / "MOUSE_CE212.exe"),
                    str(ROOT / "tools/MouseBridge.cs"), str(ROOT / "tools/ProcessTools.cs")], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    shutil.copy2(ROOT / "docs/TEST_README.txt", OUT / "README.txt")
    paths = [OUT / "NK.bin", OUT / "START_CE212.exe", OUT / "MOUSE_CE212.exe",
             OUT / "README.txt", profile / "flycast.exe"]
    paths += list(disc.iterdir()) + [profile / "emu.cfg.template"]
    manifest = {str(path.relative_to(OUT)).replace("\\", "/"):
                {"bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                for path in paths if path.is_file()}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Run folder: {OUT}; NK.bin={manifest['NK.bin']['bytes']} bytes")


if __name__ == "__main__":
    main()
