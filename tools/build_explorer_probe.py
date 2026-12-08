"""Build a temporary trace of Explorer startup without changing vendor libraries."""
import os
from pathlib import Path
import struct

from coff_archive import members, symbols
from build_bridge import run
from build_desktop import ROOT, SDK, TOOLCHAIN, SHELL, OUT, SDKLIB, link_module


def main():
    destination = OUT / "ie-probe"
    destination.mkdir(exist_ok=True)
    for name, payload in members(SHELL / "explorer.lib"):
        if Path(name).name != "explorer.obj":
            continue
        data = bytearray(payload)
        pointer, count = struct.unpack_from("<II", data, 8)
        table = pointer + count * 18
        old_size = struct.unpack_from("<I", data, table)[0]
        if table + old_size != len(data):
            raise ValueError("Unexpected data after the COFF string table")
        names = {"_LoadLibraryW": "_ProbeLoadLibraryW", "_GetProcAddressW": "_ProbeGetProcAddressW"}
        changed = set()
        for row in symbols(payload):
            if row["name"] in names and not row["defined"]:
                offset = len(data) - table
                data.extend(names[row["name"]].encode("ascii") + b"\0")
                struct.pack_into("<II", data, row["offset"], 0, offset)
                changed.add(row["name"])
        if changed != set(names):
            raise ValueError("Expected startup imports were not found")
        struct.pack_into("<I", data, table, len(data) - table)
        original = destination / "explorer.obj"
        original.write_bytes(data)
        break
    else:
        raise ValueError("Original Explorer startup object was not found")
    probe = destination / "explorer_probe.obj"
    env = os.environ.copy()
    env["PATH"] = str(TOOLCHAIN / "SH") + ";" + str(TOOLCHAIN) + ";" + env["PATH"]
    run([str(TOOLCHAIN / "SH/cl.exe"), "/nologo", "/c", "/W3", "/O1", "/Gy", "/QSsh4",
         "-DUNDER_CE=212", "-D_WIN32_WCE=212", "-DUNICODE", "-D_UNICODE", "-DSH4=1", "-DSHx=1",
         "/I" + str(SDK / "inc"), "/Fo" + str(probe), str(ROOT / "src/explorer_probe.c")], env, "explorer-probe.compile")
    extras = [original, probe, OUT / "webview.lib", SHELL / "asfuuid.lib", OUT / "asform.lib", OUT / "ceshell.lib",
              OUT / "commctrl.lib", SDKLIB / "uuid.lib", SDK / "lib/retail/ole32.lib",
              SDK / "lib/retail/oleaut32.lib"]
    link_module("explorer", SHELL, ".exe", "ExplorerProbeStartup", extras)


if __name__ == "__main__":
    main()
