"""Adapt ordinary SH3 PE files to SH4 pages without moving any original RVA."""
import struct

import pefile

PAGE = 4096
DISCARDABLE = 0x02000000


def adapt_pe_pages(original):
    pe = pefile.PE(data=original)
    if pe.FILE_HEADER.Machine != 0x1a2:
        raise ValueError('Expected an original SH3 PE file')
    pages = {}
    for section in pe.sections:
        size = section.Misc_VirtualSize or section.SizeOfRawData
        rva = section.VirtualAddress
        contents = section.get_data()[:size].ljust(size, b'\0')
        for start in range(rva & ~(PAGE - 1), (rva + size + PAGE - 1) & ~(PAGE - 1), PAGE):
            page = pages.setdefault(start, {'data': bytearray(PAGE), 'flags': 0,
                'occupied': bytearray(PAGE), 'discardable': True})
            a, b = max(start, rva), min(start + PAGE, rva + size)
            lo, hi = a - start, b - start
            if any(page['occupied'][lo:hi]):
                raise ValueError('Overlapping ordinary PE sections')
            page['data'][lo:hi] = contents[a - rva:b - rva]
            page['occupied'][lo:hi] = b'\1' * (hi - lo)
            page['flags'] |= section.Characteristics & 0xfe0000e0
            page['discardable'] &= bool(section.Characteristics & DISCARDABLE)
    groups = []
    for start, page in sorted(pages.items()):
        # A relocation directory may begin in the final resource page and
        # continue into the next page. Keep it in one readable group and
        # retain it; discarding a mixed resource/relocation page is unsafe.
        flags = page['flags'] & ~DISCARDABLE
        if groups and groups[-1]['rva'] + len(groups[-1]['data']) == start and groups[-1]['flags'] == flags:
            groups[-1]['data'] += page['data']
        else:
            groups.append({'rva': start, 'data': page['data'], 'flags': flags})

    # CE and PE readers expect a directory and its tables to occupy one
    # section. A SH3 directory can straddle a SH4 permission boundary.
    ranges = [(d.VirtualAddress, d.VirtualAddress + d.Size)
        for i, d in enumerate(pe.OPTIONAL_HEADER.DATA_DIRECTORY)
        if i != 4 and d.VirtualAddress and d.Size]
    for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
        ranges.append((entry.struct.Name, entry.struct.Name + len(entry.dll) + 1))
        for table in (entry.struct.OriginalFirstThunk, entry.struct.FirstThunk):
            if table:
                ranges.append((table, table + (len(entry.imports) + 1) * 4))
        for symbol in entry.imports:
            if symbol.name:
                name_rva = pe.get_rva_from_offset(symbol.name_offset)
                ranges.append((name_rva - 2, name_rva + len(symbol.name) + 1))
    for start, end in ranges:
        covered = [i for i, g in enumerate(groups)
            if g['rva'] < end and start < g['rva'] + len(g['data'])]
        if len(covered) < 2:
            continue
        a, b = covered[0], covered[-1]
        selected = groups[a:b + 1]
        merged = {'rva': selected[0]['rva'], 'data': bytearray(), 'flags': 0}
        for group in selected:
            gap = group['rva'] - merged['rva'] - len(merged['data'])
            merged['data'] += bytes(gap) + group['data']
            merged['flags'] |= group['flags']
        groups[a:b + 1] = [merged]

    file_header = pe.FILE_HEADER.get_file_offset()
    section_table = file_header + 20 + pe.FILE_HEADER.SizeOfOptionalHeader
    header_size = pe.OPTIONAL_HEADER.SizeOfHeaders
    if section_table + 40 * len(groups) > header_size or header_size > min(s.VirtualAddress for s in pe.sections):
        raise ValueError('Adapted PE headers would overlap original code')
    header = bytearray(original[:header_size])
    struct.pack_into('<HH', header, file_header, 0x1a6, len(groups))
    struct.pack_into('<II', header, file_header + 8, 0, 0)
    struct.pack_into('<I', header, pe.OPTIONAL_HEADER.get_field_absolute_offset('SectionAlignment'), PAGE)
    image_size = max(g['rva'] + len(g['data']) for g in groups)
    struct.pack_into('<I', header, pe.OPTIONAL_HEADER.get_field_absolute_offset('SizeOfImage'), image_size)
    struct.pack_into('<I', header, pe.OPTIONAL_HEADER.get_field_absolute_offset('CheckSum'), 0)
    header[section_table:header_size] = bytes(header_size - section_table)
    raw_offset = header_size
    for index, group in enumerate(groups):
        length = len(group['data'])
        entry = struct.pack('<8s6I2HI', ('.p%03d' % index).encode().ljust(8, b'\0'),
            length, group['rva'], length, raw_offset, 0, 0, 0, 0, group['flags'])
        header[section_table + 40 * index:section_table + 40 * (index + 1)] = entry
        group['raw_offset'] = raw_offset
        raw_offset += length
    if groups[0]['rva'] == 0:
        groups[0]['data'][:header_size] = header
    result = bytes(header) + b''.join(bytes(g['data']) for g in groups)
    adapted = pefile.PE(data=result)
    for section in pe.sections:
        size = section.Misc_VirtualSize or section.SizeOfRawData
        expected = section.get_data()[:size].ljust(size, b'\0')
        actual = bytearray()
        for group in groups:
            a = max(section.VirtualAddress, group['rva'])
            b = min(section.VirtualAddress + size, group['rva'] + len(group['data']))
            if a < b:
                actual += result[group['raw_offset'] + a - group['rva']:group['raw_offset'] + b - group['rva']]
        if bytes(actual) != expected:
            raise ValueError('Original PE section bytes changed')

    def interfaces(image):
        return {
            'exports': [(s.ordinal, s.name, s.address) for s in getattr(getattr(image, 'DIRECTORY_ENTRY_EXPORT', None), 'symbols', [])],
            'imports': [(e.dll, [(i.name, i.ordinal, i.address) for i in e.imports])
                for e in getattr(image, 'DIRECTORY_ENTRY_IMPORT', [])],
            'relocations': [(e.type, e.rva) for block in getattr(image, 'DIRECTORY_ENTRY_BASERELOC', []) for e in block.entries]
        }
    before, after = interfaces(pe), interfaces(adapted)
    if after != before:
        details = {key: {'before_count': len(before[key]), 'after_count': len(after[key])}
            for key in before if before[key] != after[key]}
        raise ValueError('Original PE interface changed: ' + repr(details))
    return result, {'original_section_alignment': pe.OPTIONAL_HEADER.SectionAlignment,
        'section_alignment': PAGE, 'RVAs_preserved': True, 'original_sections_verified': len(pe.sections),
        'relocation_entries_preserved': len(before['relocations']), 'page_groups': len(groups),
        'relocation_pages_retained': True}
