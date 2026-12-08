"""Wrap the staged CE image and build a disc only inside this new project."""
import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SDK = Path(r"D:\wince-dc\vendor\wcesdk")
LEGACY = Path(r"D:\wince-dc")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/disc-test")
    parser.add_argument("--nk", type=Path, default=ROOT / "build/image/NK.bin")
    parser.add_argument("--wrapped", type=Path, default=ROOT / "build/0winceos.bin")
    args = parser.parse_args()
    destination = args.out.resolve()
    relative = destination.relative_to(ROOT.resolve())
    if len(relative.parts) < 2 or relative.parts[0].casefold() not in ("build", "run"):
        raise ValueError("Disc output must be a named subdirectory of this project's build/run")
    nk, wrapped = args.nk.resolve(), args.wrapped.resolve()
    nk.relative_to((ROOT / "build").resolve())
    wrapped.relative_to((ROOT / "build").resolve())
    if not nk.is_file() or not wrapped.name or wrapped == nk:
        raise ValueError("Use an existing staged NK.bin and a separate wrapped output file")
    wrapped.parent.mkdir(parents=True, exist_ok=True)
    base = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    subprocess.run(base + [str(LEGACY / "toolchain/wrap-image.ps1"), "-NkBin",
                          str(nk), "-Out", str(wrapped),
                          "-DcSdk", str(SDK)], check=True)
    print(f"Validated disc output: {destination}", flush=True)
    subprocess.run(base + [str(LEGACY / "toolchain/make-gdi.ps1"), "-Image",
                          str(wrapped), "-OutDir", str(destination),
                          "-Utils", str(LEGACY / "utils")], check=True)
    # Sega's sector cache reads past the short ISO directory track in 4-sector groups.
    # Supply zero Mode 1 sectors through a 16-sector boundary in the sparse disc.
    track = destination / "track03.bin"
    sectors = track.stat().st_size // 2352
    padded = (sectors + 15) & ~15
    with track.open("ab") as stream:
        for index in range(sectors, padded):
            sector = bytearray(2352)
            sector[:12] = bytes.fromhex("00ffffffffffffffffffff00")
            minute, rem = divmod(45000 + index + 150, 75 * 60)
            second, frame = divmod(rem, 75)
            sector[12:15] = bytes((minute // 10 * 16 + minute % 10,
                                   second // 10 * 16 + second % 10,
                                   frame // 10 * 16 + frame % 10))
            sector[15] = 1
            stream.write(sector)
    print(f"Sparse GDI ready; directory track padded from {sectors} to {padded} sectors.")


if __name__ == "__main__":
    main()
