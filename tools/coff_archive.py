"""Read Microsoft COFF archives and retain SH4 object provenance."""
from pathlib import Path
import struct


def members(path):
    data = Path(path).read_bytes()
    if data[:8] != b"!<arch>\n":
        raise ValueError(f"Not a COFF archive: {path}")
    offset, long_names = 8, b""
    while offset < len(data):
        header = data[offset:offset + 60]
        if len(header) != 60 or header[58:60] != b"`\n":
            raise ValueError("Invalid COFF archive member header")
        size = int(header[48:58])
        payload = data[offset + 60:offset + 60 + size]
        if len(payload) != size:
            raise ValueError("Truncated COFF archive member")
        name = header[:16].decode("ascii").rstrip()
        offset += 60 + size + (size & 1)
        if name == "//":
            long_names = payload
            continue
        if name == "/":
            continue
        if name.startswith("/") and name[1:].isdigit():
            start = int(name[1:])
            end = long_names.find(b"\0", start)
            if end < 0:
                end = long_names.find(b"/\n", start)
            if end < 0:
                raise ValueError("Unterminated COFF long member name")
            name = long_names[start:end].decode("ascii").rstrip("/")
        else:
            name = name.rstrip("/")
        yield name, payload


def machine(data):
    if len(data) < 20:
        return None
    return struct.unpack_from("<H", data, 6 if data[:4] == b"\0\0\xff\xff" else 0)[0]


def symbols(data):
    if machine(data) != 0x1A6 or data[:4] == b"\0\0\xff\xff":
        return []
    pointer, count = struct.unpack_from("<II", data, 8)
    strings = pointer + count * 18
    if not pointer or strings + 4 > len(data):
        return []
    size = struct.unpack_from("<I", data, strings)[0]
    if size < 4 or strings + size > len(data):
        raise ValueError("Invalid COFF string table")
    result, index = [], 0
    while index < count:
        offset = pointer + index * 18
        row = data[offset:offset + 18]
        name_bytes = row[:8]
        if name_bytes[:4] == b"\0" * 4:
            string_offset = struct.unpack_from("<I", name_bytes, 4)[0]
            end = data.find(b"\0", strings + string_offset, strings + size)
            if string_offset < 4 or end < 0:
                raise ValueError("Invalid COFF symbol name")
            name = data[strings + string_offset:end].decode("ascii")
        else:
            name = name_bytes.rstrip(b"\0").decode("ascii")
        value, section, _, storage, auxiliaries = struct.unpack_from("<IhHBB", row, 8)
        result.append({"name": name, "index": index, "offset": offset,
                       "defined": storage == 2 and (section > 0 or section == -1 or (section == 0 and value > 0)),
                       "storage": storage})
        index += 1 + auxiliaries
    return result


def rename_definitions(data, names, prefix="_unused_stub_"):
    """Keep original stub code, while selected real functions own their API names."""
    rows = [row for row in symbols(data) if row["defined"] and row["name"] in names]
    if not rows:
        return data, []
    pointer, count = struct.unpack_from("<II", data, 8)
    strings = pointer + count * 18
    old_size = struct.unpack_from("<I", data, strings)[0]
    if strings + old_size != len(data):
        raise ValueError("COFF trailing data requires an explicit rewrite")
    output = bytearray(data)
    changed = []
    for row in rows:
        replacement = prefix + row["name"]
        string_offset = len(output) - strings
        output.extend(replacement.encode("ascii") + b"\0")
        struct.pack_into("<II", output, row["offset"], 0, string_offset)
        changed.append({"original": row["name"], "replacement": replacement})
    struct.pack_into("<I", output, strings, len(output) - strings)
    return bytes(output), changed
