"""Restore ROMIMAGE file bytes omitted from sparse BIN section-padding records."""
import hashlib
from pathlib import Path
import struct


def complete_rom_files(path, sources):
    path = Path(path).resolve()
    path.relative_to((Path(__file__).resolve().parents[1] / "build").resolve())
    data = path.read_bytes()
    if data[:7] != b"B000FF\n":
        raise ValueError("Expected a CE BIN container")
    base, span = struct.unpack_from("<II", data, 7)
    if not 0 < span <= 16 * 1024 * 1024:
        raise ValueError("Unexpected ROM size")
    flat, covered = bytearray(span), bytearray(span)
    records, cursor = [], 15
    while True:
        address, size, checksum = struct.unpack_from("<III", data, cursor)
        cursor += 12
        if not address:
            if checksum:
                raise ValueError("Invalid BIN terminator")
            terminator = struct.pack("<III", address, size, checksum)
            trailer = data[cursor:]
            break
        offset = address - base
        payload = data[cursor:cursor + size]
        if not size or offset < 0 or offset + size > span or len(payload) != size:
            raise ValueError("Invalid BIN record bounds")
        if sum(payload) & 0xFFFFFFFF != checksum:
            raise ValueError("Invalid BIN checksum")
        if any(covered[offset:offset + size]):
            raise ValueError("BIN records overlap")
        flat[offset:offset + size] = payload
        covered[offset:offset + size] = b"\1" * size
        records.append((address, payload))
        cursor += size
    if flat[0x40:0x44] != b"ECEC":
        raise ValueError("CE ROM signature is absent")
    header = struct.unpack_from("<I", flat, 0x44)[0] - base
    if header < 0 or header + 84 > span:
        raise ValueError("Invalid ROM header")
    fields = struct.unpack_from("<17I2H3I", flat, header)
    table = header + 84 + fields[4] * 32
    if fields[12] > 65536 or table + fields[12] * 28 > span:
        raise ValueError("Invalid ROM file table")
    sources = {name.casefold(): Path(source) for name, source in sources.items()}
    repairs, added, checked, compressed = [], [], [], []
    for index in range(fields[12]):
        entry = struct.unpack_from("<7I", flat, table + index * 28)
        name_offset, offset = entry[5] - base, entry[6] - base
        if name_offset < 0 or not 0 <= offset <= span - entry[4]:
            raise ValueError("ROM file address is outside the image")
        end = flat.find(b"\0", name_offset, min(name_offset + 256, span))
        if end < 0:
            raise ValueError("ROM file name is unterminated")
        name = flat[name_offset:end].decode("ascii")
        if entry[3] != entry[4]:
            if not all(covered[offset:offset + entry[4]]):
                raise ValueError("Compressed file has missing bytes: " + name)
            compressed.append(name)
            continue
        if name.casefold() not in sources:
            raise ValueError("Missing file source: " + name)
        expected = sources[name.casefold()].read_bytes()
        if len(expected) != entry[3]:
            raise ValueError("ROM/source file size differs: " + name)
        missing = 0
        position = 0
        while position < len(expected):
            if covered[offset + position]:
                if flat[offset + position] != expected[position]:
                    raise ValueError("Emitted ROM data differs from its source: " + name)
                position += 1
                continue
            start = position
            while position < len(expected) and not covered[offset + position]:
                position += 1
            payload = expected[start:position]
            added.append((base + offset + start, payload))
            flat[offset + start:offset + position] = payload
            covered[offset + start:offset + position] = b"\1" * len(payload)
            missing += len(payload)
        if missing:
            repairs.append({"file": name, "omitted_bytes": missing})
        if flat[offset:offset + len(expected)] != expected:
            raise ValueError("ROM file verification failed: " + name)
        checked.append({"file": name, "bytes": len(expected),
                        "sha256": hashlib.sha256(expected).hexdigest()})
    if added:
        # Preserve all emitted bytes; add records only for unoccupied file ranges.
        complete = bytearray(data[:15])
        last_end = base
        for address, payload in sorted(records + added):
            if address < last_end:
                raise ValueError("Completed BIN records overlap")
            complete += struct.pack("<III", address, len(payload), sum(payload) & 0xFFFFFFFF)
            complete += payload
            last_end = address + len(payload)
        complete += terminator + trailer
        path.with_name("NK.romimage.bin").write_bytes(data)
        temporary = path.with_name("NK.completed.tmp")
        temporary.write_bytes(complete)
        temporary.replace(path)
    return {"original_BIN_sha256": hashlib.sha256(data).hexdigest(),
            "repaired_files": repairs, "added_records": len(added),
            "added_payload_bytes": sum(len(payload) for _, payload in added),
            "uncompressed_files_verified": checked,
            "compressed_files_with_complete_record_coverage": compressed,
            "existing_emitted_bytes_modified": False}
