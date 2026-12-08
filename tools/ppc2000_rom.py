"""Pocket PC 2000 ROM reader and checked CE3 block codec.

Jornada SH3 ROM modules and ROM files use 1024-byte blocks; Dreamcast SH4
ROM modules and ROM files use 4096-byte blocks. Runtime object-store
compression stays at 1024 bytes on both CPUs.
No executable pointers or relocation records are inferred from byte values.
"""
import hashlib
import struct

ROM_BASE = 0x80000000
HDR = struct.Struct('<17I2H3I')
TOC = struct.Struct('<8I')
FILE = struct.Struct('<7I')
SECTION = struct.Struct('<6I')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def u24(data, offset):
    if offset < 0 or offset + 3 > len(data):
        raise ValueError('Truncated CE3 block table')
    return int.from_bytes(data[offset:offset + 3], 'little')


def decode_block(data, expected):
    out = bytearray()
    at = 0
    while len(out) < expected:
        if at >= len(data):
            raise ValueError('Short CE3 compressed block')
        flags = data[at]
        at += 1
        for bit in range(8):
            if len(out) == expected:
                break
            if at >= len(data):
                raise ValueError('Truncated CE3 token')
            token = data[at]
            at += 1
            if not flags & (1 << bit):
                out.append(token)
                continue
            low, high = token & 15, token >> 4
            if low == 1:
                count, source = 2, len(out) - high - 2
            else:
                if at >= len(data):
                    raise ValueError('Truncated CE3 match')
                source = (data[at] << 4) | high
                at += 1
                if low:
                    count = low + 1
                else:
                    if at >= len(data):
                        raise ValueError('Truncated CE3 long match')
                    count = data[at] + 17
                    at += 1
            if source < 0 or source >= len(out) or len(out) + count > expected:
                raise ValueError('Invalid CE3 back reference')
            for index in range(count):
                out.append(out[source + index])
    if at != len(data):
        raise ValueError('Unconsumed CE3 block bytes')
    return bytes(out)


def decompress(data, expected, block_bytes):
    if not data:
        return bytes(expected)
    if block_bytes not in (1024, 4096) or u24(data, 0) != expected:
        raise ValueError('Unexpected CE3 stream size/block size')
    count = expected // block_bytes + 1
    start = 3 * (count + 1)
    out = bytearray()
    for index in range(count):
        end = u24(data, 3 * (index + 1))
        if end < start or end > len(data):
            raise ValueError('CE3 block offset outside stream')
        n = min(block_bytes, expected - len(out))
        out.extend(decode_block(data[start:end], n))
        start = end
    if start != len(data) or len(out) != expected:
        raise ValueError('Incomplete CE3 stream')
    return bytes(out)


def encode_block(data):
    """Encode absolute 12-bit CE3 matches within one independent block."""
    output, history = bytearray(), {}
    at = 0
    while at < len(data):
        flag_at = len(output)
        output.append(0)
        flags = 0
        for bit in range(8):
            if at == len(data):
                break
            key = data[at:at + 3]
            best, source = 0, 0
            if len(key) == 3:
                limit = min(272, len(data) - at)
                for candidate in reversed(history.get(key, ())[-8:]):
                    n = 3
                    while n < limit and data[candidate + n] == data[at + n]:
                        n += 1
                    if n > best:
                        best, source = n, candidate
                        if n == limit:
                            break
            consumed = best if best >= 3 else 1
            if best >= 3:
                flags |= 1 << bit
                output.append(((source & 15) << 4) | (best - 1 if best <= 16 else 0))
                output.append(source >> 4)
                if best > 16:
                    output.append(best - 17)
            else:
                output.append(data[at])
            for position in range(at, at + consumed):
                k = data[position:position + 3]
                if len(k) == 3:
                    entries = history.setdefault(k, [])
                    entries.append(position)
                    if len(entries) > 16:
                        del entries[:-8]
            at += consumed
        output[flag_at] = flags
    return bytes(output)


def compress(data, block_bytes=4096):
    if len(data) >= 1 << 24 or block_bytes not in (1024, 4096):
        raise ValueError('Unsupported CE3 compression size')
    blocks = [encode_block(data[start:start + block_bytes])
              for start in range(0, len(data), block_bytes)]
    if len(data) % block_bytes == 0:
        blocks.append(b'')
    offset = 3 * (len(blocks) + 1)
    table = bytearray(len(data).to_bytes(3, 'little'))
    for block in blocks:
        offset += len(block)
        table += offset.to_bytes(3, 'little')
    result = bytes(table) + b''.join(blocks)
    if decompress(result, len(data), block_bytes) != data:
        raise ValueError('CE3 compression round trip failed')
    return result


class JornadaRom:
    def __init__(self, data):
        self.data = data
        if data[0x40:0x44] != b'ECEC':
            raise ValueError('Missing Jornada CE ROM signature')
        self.toc = struct.unpack_from('<I', data, 0x44)[0] - ROM_BASE
        self.header = list(HDR.unpack_from(data, self.toc))
        if self.header[2:4] != [ROM_BASE, ROM_BASE + len(data)]:
            raise ValueError('Unexpected Jornada ROM address range')
        if not 1 <= self.header[4] <= 4096 or not 1 <= self.header[12] <= 4096:
            raise ValueError('Invalid Jornada ROM inventory')
        self.modules = []
        for i in range(self.header[4]):
            entry = list(TOC.unpack_from(data, self.toc + 84 + i * 32))
            name = self.name(entry[4])
            e32 = self.read(entry[5], 108)
            count = struct.unpack_from('<H', e32)[0]
            sections = [SECTION.unpack(self.read(entry[6] + j * 24, 24)) for j in range(count)]
            self.modules.append({'name': name, 'toc': entry, 'e32': e32, 'sections': sections})
        self.files = []
        start = self.toc + 84 + self.header[4] * 32
        for i in range(self.header[12]):
            entry = list(FILE.unpack_from(data, start + i * 28))
            self.files.append({'name': self.name(entry[5]), 'entry': entry})

    def read(self, address, length):
        offset = address - ROM_BASE
        if offset < 0 or length < 0 or offset + length > len(self.data):
            raise ValueError('Jornada ROM pointer outside image')
        return self.data[offset:offset + length]

    def name(self, address):
        offset = address - ROM_BASE
        end = self.data.find(b'\0', offset, offset + 256)
        if offset < 0 or end < 0:
            raise ValueError('Invalid Jornada ROM name')
        name = self.data[offset:end].decode('ascii')
        if not name or any(c in name for c in '/\\:'):
            raise ValueError('Unsafe Jornada ROM name')
        return name

    def file_data(self, item):
        entry = item['entry']
        payload = self.read(entry[6], entry[4])
        return payload if entry[3] == entry[4] else decompress(payload, entry[3], 1024)

    def section_data(self, section):
        vsize, rva, psize, address, real, flags = section
        payload = self.read(address, psize) if psize else b''
        if flags & 0x2000 and psize < vsize:
            # The stream describes initialized file bytes, including file
            # alignment padding; o32_vsize also covers the uninitialized tail.
            initialized = u24(payload, 0) if payload else 0
            if initialized > (vsize + 1023) & ~1023:
                raise ValueError('Compressed section exceeds aligned virtual size')
            return decompress(payload, initialized, 1024)[:vsize].ljust(vsize, b'\0')
        return payload[:vsize].ljust(vsize, b'\0')

    def module_image(self, module):
        size = struct.unpack_from('<I', module['e32'], 20)[0]
        data = bytearray(size)
        occupied = bytearray(size)
        for section in module['sections']:
            start, end = section[1], section[1] + section[0]
            if start < 0 or end > size or any(occupied[start:end]):
                raise ValueError('Overlapping or out-of-bounds module RVAs')
            data[start:end] = self.section_data(section)
            occupied[start:end] = b'\1' * section[0]
        return bytes(data)

    def exports(self, module):
        rva, size = struct.unpack_from('<II', module['e32'], 32)
        if not rva:
            return []
        data = self.module_image(module)
        fields = struct.unpack_from('<IIHH7I', data, rva)
        first, count, named, functions, names, ordinals = fields[5:]
        if count > 65536 or named > count:
            raise ValueError('Invalid original export directory')
        symbols = {}
        for index in range(named):
            name_rva = struct.unpack_from('<I', data, names + index * 4)[0]
            ordinal = first + struct.unpack_from('<H', data, ordinals + index * 2)[0]
            symbols[ordinal] = data[name_rva:data.index(0, name_rva)].decode('ascii')
        return [{'ordinal': first + index, 'rva': struct.unpack_from('<I', data, functions + index * 4)[0],
                 'name': symbols.get(first + index)} for index in range(count)]


def page_groups(rom, module):
    """Preserve SH3 RVAs/ABI addresses while combining shared SH4 pages."""
    vbase = struct.unpack_from('<I', module['e32'], 8)[0]
    image_size = struct.unpack_from('<I', module['e32'], 20)[0]
    is_dll = bool(struct.unpack_from('<H', module['e32'], 2)[0] & 0x2000)
    real_base = vbase + (0x02000000 if is_dll else 0)
    pages = {}
    for section in module['sections']:
        vsize, rva, psize, address, real, flags = section
        if real != real_base + rva:
            raise ValueError('Split-address module needs explicit handling: ' + module['name'])
        if rva + vsize > image_size:
            raise ValueError('Section exceeds original module size')
        contents = rom.section_data(section)
        for start in range(rva & ~4095, (rva + vsize + 4095) & ~4095, 4096):
            page, attributes, occupied = pages.setdefault(start, (bytearray(4096), [0], bytearray(4096)))
            a, b = max(start, rva), min(start + 4096, rva + vsize)
            lo, hi = a - start, b - start
            if any(occupied[lo:hi]):
                raise ValueError('Overlapping original module sections')
            page[lo:hi] = contents[a - rva:b - rva]
            occupied[lo:hi] = b'\1' * (hi - lo)
            attributes[0] |= flags & 0xf20000e0
    groups = []
    for start, (page, attributes, occupied) in sorted(pages.items()):
        flags = attributes[0]
        if groups and groups[-1]['rva'] + len(groups[-1]['data']) == start and groups[-1]['flags'] == flags:
            groups[-1]['data'] += page
        else:
            groups.append({'rva': start, 'real': real_base + start, 'flags': flags, 'data': bytearray(page)})
    # Each source section is checked against the combined pages, before compression.
    for section in module['sections']:
        original = rom.section_data(section)
        collected = bytearray()
        rva, end = section[1], section[1] + section[0]
        for group in groups:
            a, b = max(rva, group['rva']), min(end, group['rva'] + len(group['data']))
            if a < b:
                collected += group['data'][a - group['rva']:b - group['rva']]
        if bytes(collected) != original:
            raise ValueError('Original section bytes changed during page packing')
    return groups
