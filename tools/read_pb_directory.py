"""List a selected directory on a cataloged Platform Builder disc."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import sys

from catalog_pb_discs import directory_entries, range_read


def read_directory(disc, requested_path, root):
    metadata_path = root / f"Disc{disc:02d}-catalog.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    url = metadata["resolved_url"]
    use_joliet = bool(metadata.get("joliet_root"))
    entries = metadata["joliet_root"] if use_joliet else metadata["root"]
    sources = []
    path = ""
    for component in requested_path.replace("\\", "/").strip("/").split("/"):
        if not component:
            continue
        matches = [entry for entry in entries
                   if entry["name"].casefold() == component.casefold() and entry["directory"]]
        if len(matches) != 1:
            raise ValueError(f"Directory {component} absent under {path or '/'}")
        entry = matches[0]
        sectors = (entry["bytes"] + 2047) // 2048
        start = metadata["MDF_offset_in_RAR"] + entry["extent"] * 2352
        count = sectors * 2352
        if start + count > metadata["MDF_offset_in_RAR"] + metadata["MDF_bytes"]:
            raise ValueError("Directory extent exceeds MDF")
        cache = root / f"Disc{disc:02d}-directory-{entry['extent']}-{entry['bytes']}.bin"
        if cache.exists():
            raw = cache.read_bytes()
        else:
            raw, _ = range_read(url, start, count)
            cache.write_bytes(raw)
        if len(raw) != count:
            raise ValueError("Cached directory length differs")
        logical = b"".join(raw[offset + 16:offset + 2064]
                           for offset in range(0, len(raw), 2352))[:entry["bytes"]]
        entries = directory_entries(logical, "utf-16-be" if use_joliet else "ascii")
        path += "/" + entry["name"]
        sources.append({"path": path, "archive_range_start": start,
                        "archive_range_bytes": count,
                        "sha256": hashlib.sha256(raw).hexdigest()})
    result = {"disc": disc, "path": path or "/", "entries": entries,
              "names": "Joliet" if use_joliet else "ISO9660",
              "metadata_ranges": sources, "full_archive_downloaded": False}
    safe_path = path.strip("/").replace("/", "_") or "ROOT"
    (root / f"Disc{disc:02d}-listing-{safe_path}.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discs", type=int, nargs="+", required=True)
    parser.add_argument("--path", default="PUBLIC")
    parser.add_argument("--catalog-root", type=Path,
                        default=Path(__file__).resolve().parents[1] / "research/pb212")
    args = parser.parse_args()
    failures = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(read_directory, disc, args.path, args.catalog_root): disc
                   for disc in args.discs}
        for future in concurrent.futures.as_completed(pending):
            try:
                result = future.result()
            except Exception as error:
                result = {"disc": pending[future], "path": args.path, "error": str(error)}
                failures = True
            print(json.dumps(result, ensure_ascii=True), flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    main()
