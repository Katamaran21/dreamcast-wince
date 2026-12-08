"""Convert Sega CE 2.12 ROM metadata to the CE 3.0 e32_rom layout.

CE 3.0 inserts section-14 RVA/size after e32_vsize and places e32_subsys after
the directory entries. Native images have zero section-14 values. Reserve the
new records as a dedicated uncompressed
ROM file so existing modules, files, addresses and RAM allocations stay intact.
"""
import hashlib
import re
import struct
from pathlib import Path

import pefile


def fix_kernel_toc(flat, coverage, base, entry, toc_address, kernel_pe, kernel_map):
    """Perform the ROM builder's pTOC fixup using the final section layout."""
    pe = pefile.PE(str(kernel_pe))
    match = re.search(r'^\s*\w+:\w+\s+_pTOC\s+([0-9a-fA-F]+)\s',
                      Path(kernel_map).read_text(), re.MULTILINE)
    if not match:
        raise ValueError('Kernel map lacks pTOC')
    rva = int(match[1], 16) - pe.OPTIONAL_HEADER.ImageBase
    if pe.get_data(rva, 4) != b'\xff'*4:
        raise ValueError('Unexpected unbuilt kernel pTOC initializer')
    e32, o32 = struct.unpack_from('<II', flat, entry+20)
    count = struct.unpack_from('<H', flat, e32-base)[0]
    source_sections = [s for s in pe.sections if not s.Characteristics & 0x02000000]
    if len(source_sections) != count:
        raise ValueError('Kernel PE and ROM section counts differ')
    for index in range(count):
        vsize, section_rva, psize, data, real, flags = struct.unpack_from('<6I', flat, o32-base+index*24)
        source = source_sections[index]
        if vsize != source.Misc_VirtualSize or flags != source.Characteristics:
            raise ValueError('Kernel PE and ROM section order differs')
        # ROMIMAGE packs kernel read-only sections and changes their RVAs.
        # The symbol map describes the original PE, so use its section offset.
        original_rva = source.VirtualAddress
        if original_rva <= rva < original_rva+vsize:
            offset = data-base+rva-original_rva
            if rva-original_rva+4 > psize or flags & 0x80000000:
                raise ValueError('pTOC is not in a stored read-only kernel section')
            if not 0 <= offset <= len(flat)-4 or not all(coverage[offset:offset+4]):
                raise ValueError('pTOC is not covered by BIN records')
            before = struct.unpack_from('<I', flat, offset)[0]
            if before not in (0xffffffff, toc_address):
                raise ValueError('Kernel pTOC has an unexpected value: '+hex(before))
            struct.pack_into('<I', flat, offset, toc_address)
            return {'address':hex(base+offset), 'kernel_RVA':hex(rva),
                    'before':hex(before), 'ROMHDR_address':hex(toc_address),
                    'patched':before != toc_address}
    raise ValueError('Kernel pTOC is outside the ROM section table')


def convert(path, metadata_source, kernel_pe, kernel_map):
    path = Path(path)
    data = path.read_bytes()
    if data[:7] != b'B000FF\n': raise ValueError('Expected a CE BIN')
    base, span = struct.unpack_from('<II', data, 7)
    flat, coverage, records = bytearray(span), bytearray(span), []
    cursor = 15
    while True:
        address, length, checksum = struct.unpack_from('<III', data, cursor)
        cursor += 12
        if not address:
            ending = data[cursor-12:]
            break
        offset = address - base
        payload = data[cursor:cursor+length]
        if offset < 0 or offset+length > span or len(payload) != length or sum(payload)&0xffffffff != checksum:
            raise ValueError('Invalid CE BIN record')
        if any(coverage[offset:offset+length]): raise ValueError('Overlapping CE BIN records')
        flat[offset:offset+length] = payload
        coverage[offset:offset+length] = b'\1'*length
        records.append((address, length)); cursor += length
    if flat[0x40:0x44] != b'ECEC': raise ValueError('Invalid ROM signature')
    toc = struct.unpack_from('<I', flat, 0x44)[0] - base
    fields = struct.unpack_from('<17I2H3I', flat, toc)
    if fields[17] not in (0,0x1a6): raise ValueError('Not an SH-4 ROM')
    # Sega's builder leaves the CPU field reserved; PB 3 identifies SH-4 here.
    struct.pack_into('<H',flat,toc+68,0x1a6)
    module_table, file_table = toc+84, toc+84+32*fields[4]
    reserve = None
    for index in range(fields[12]):
        file_entry = struct.unpack_from('<7I', flat, file_table+28*index)
        start = file_entry[5]-base
        name = bytes(flat[start:flat.index(0,start)]).decode('ascii')
        if name.lower() == 'ce3-rom-metadata.bin':
            if file_entry[3] != file_entry[4]: raise ValueError('ROM metadata reservation is compressed')
            reserve = file_entry[6]-base
            if file_entry[3] != fields[4]*108: raise ValueError('Unexpected ROM metadata reservation length')
    if reserve is None: raise ValueError('ROM metadata reservation is missing')
    output, changes = bytearray(), []
    kernel_fixup = None
    for index in range(fields[4]):
        entry = module_table+32*index
        name_pointer, old_pointer = struct.unpack_from('<II',flat,entry+16)
        start = name_pointer-base
        name = bytes(flat[start:flat.index(0,start)]).decode('ascii')
        old = bytes(flat[old_pointer-base:old_pointer-base+100])
        if struct.unpack_from('<HH',old,12) != (3,0) or struct.unpack_from('<I',old,24)[0] != 9:
            raise ValueError('Unexpected CE 2.12-format e32 header for '+name)
        if name.lower() == 'nk.exe':
            kernel_fixup = fix_kernel_toc(flat, coverage, base, entry, base+toc,
                                          kernel_pe, kernel_map)
        converted = old[:24]+b'\0'*8+old[28:100]+struct.pack('<HH',9,0)
        target = base+reserve+len(output)
        struct.pack_into('<I',flat,entry+20,target)
        output += converted
        changes.append({'module':name,'old_e32_address':hex(old_pointer),'CE3_e32_address':hex(target),
                        'subsystem_version':'3.0','section14_RVA':0,'section14_size':0})
    flat[reserve:reserve+len(output)] = output
    if kernel_fixup is None: raise ValueError('Kernel module is absent')
    if not all(coverage[reserve:reserve+len(output)]): raise ValueError('Reservation lacks emitted BIN records')
    result = bytearray(data[:15])
    for address,length in records:
        payload = flat[address-base:address-base+length]
        result += struct.pack('<III',address,length,sum(payload)&0xffffffff)+payload
    result += ending
    path.with_name('NK.sega-metadata.bin').write_bytes(data)
    path.write_bytes(result)
    Path(metadata_source).write_bytes(output)
    return {'source_BIN_sha256':hashlib.sha256(data).hexdigest(),
            'result_BIN_sha256':hashlib.sha256(result).hexdigest(),
            'e32_header_bytes':108,'modules':changes,
            'kernel_pTOC_fixup':kernel_fixup,
            'module_code_modified':False,'RAM_layout_modified':False}
