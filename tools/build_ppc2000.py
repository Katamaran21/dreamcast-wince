"""Build an isolated 32 MiB Dreamcast image with original Pocket PC 2000.

Keep SH3 module virtual addresses and executable data, regroup their sections
for the SH4 page size, and use a native Dreamcast kernel/display/input bridge.
The original Jornada kernel and physical input/display drivers are not booted.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import struct

import pefile

import build_ce3 as native
import build_ce3_image as image_tools
from adapt_ce3_rom import convert
from complete_bin import complete_rom_files
from ppc2000_rom import JornadaRom, HDR, TOC, FILE, SECTION, compress, decompress, page_groups, sha
from ppc2000_registry import parse_fdf, reg_text, value_map
from ppc2000_pe import adapt_pe_pages

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/ppc2000'
MODULES = BUILD / 'modules'
WORK = BUILD / 'bootstrap'
DONOR = ROOT / 'vendor/ppc2000-sh3/donor/nk.bin'
DONOR_SHA = '8ca95642fbc742a669631216766f003652fe97476910a0fa1651500d19552161'
BASE = 0x8c010000
RAM_START = 0x8ce00000
RAM_END = 0x8e000000
SOFTWARE_BUILTINS = {'sip', 'afd', 'ndis', 'wapiman', 'converter_pcm', 'codec', 'gsm610'}


def prepare_native():
    native.OUT = MODULES
    native.LOG = BUILD / 'logs'
    MODULES.mkdir(parents=True, exist_ok=True)
    source = ROOT / 'src/ppc2000'
    target = MODULES / 'display.obj'
    native.compile_c(source / 'display.cpp', target, ['WINCEMACRO', 'DDI=1'])
    libs = [native.LIB / 'gpe.lib', native.LIB / 'emul.lib',
            native.SDKLIB / 'coredll.lib', native.SDKLIB / 'corelibc.lib']
    native.run([native.TOOLS / 'link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0',
                '/dll', '/entry:_DllMainCRTStartup', '/nodefaultlib', '/incremental:no', '/opt:ref',
                '/out:' + str(MODULES / 'ddi.dll'), '/map:' + str(MODULES / 'ddi.map'),
                '/def:' + str(source / 'display.def'), target] + libs, 'ppc-display-link')
    target = MODULES / 'start.obj'
    native.compile_c(source / 'start.c', target)
    native.run([native.TOOLS / 'link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0',
                '/entry:WinMain', '/nodefaultlib', '/incremental:no', '/opt:ref',
                '/out:' + str(MODULES / 'dcdesktop.exe'), target,
                native.SDKLIB / 'coredll.lib', native.SDKLIB / 'corelibc.lib'], 'ppc-service-link')
    for name in ['nk.exe', 'nk.map']:
        shutil.copy2(ROOT / 'build/ce3/modules' / name, MODULES / name)
    for name in ['nk.exe', 'ddi.dll', 'dcdesktop.exe']:
        pe = pefile.PE(str(MODULES / name))
        if pe.FILE_HEADER.Machine != 0x1a6:
            raise ValueError('Native adapter is not SH4: ' + name)


def check_native_imports(rom):
    exports = {}
    for module in rom.modules:
        if module['name'].casefold() == 'coredll.dll':
            exports['coredll.dll'] = {symbol for entry in rom.exports(module)
                for symbol in (entry['ordinal'], entry['name'])
                if symbol is not None and entry['rva']}
    imports, missing = {}, []
    for name in ['nk.exe', 'ddi.dll', 'dcdesktop.exe']:
        pe = pefile.PE(str(MODULES / name))
        imports[name] = {}
        for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
            dll = entry.dll.decode('ascii').casefold()
            symbols = [s.name.decode('ascii') if s.name else s.ordinal for s in entry.imports]
            imports[name][dll] = symbols
            missing.extend({'module': name, 'dll': dll, 'symbol': symbol}
                for symbol in symbols if symbol not in exports.get(dll, set()))
    if missing:
        raise ValueError('Unresolved native adapter imports: ' + json.dumps(missing))
    return {'imports': imports, 'unresolved': missing}


def registry_and_files(rom):
    original = next(f for f in rom.files if f['name'] == 'default.fdf')
    data = rom.file_data(original)
    original_keys = parse_fdf(data)
    text = reg_text(original_keys)
    (BUILD / 'original-default.reg').write_text(text, encoding='utf-8')
    parts = re.split(r'(?m)(?=^\[)', text)
    kept = []
    removed = []
    for part in parts:
        match = re.match(r'\[([^\]]+)\]', part)
        if match:
            key = match[1].casefold()
            builtin = 'hkey_local_machine\\drivers\\builtin\\'
            software = key.startswith(builtin) and key[len(builtin):].split('\\', 1)[0] in SOFTWARE_BUILTINS
            if (key == 'hkey_local_machine\\init' or key.startswith('hkey_local_machine\\drivers\\pcmcia')
                    or (key.startswith('hkey_local_machine\\drivers\\builtin') and not software)):
                removed.append(match[1])
                continue
        kept.append(part)
    text = ''.join(kept)
    text += r'''
[HKEY_LOCAL_MACHINE\init]
"Launch20"="device.exe"
"Launch30"="gwes.exe"
"Depend30"=hex:14,00
"Launch50"="dcdesktop.exe"
"Depend50"=hex:14,00,1e,00
[HKEY_LOCAL_MACHINE\System\GDI\Drivers]
"Display"="ddi.dll"
[HKEY_LOCAL_MACHINE\Platform]
"Name"="Dreamcast Pocket PC 2000"
"Manufacturer"="Sega"
[HKEY_LOCAL_MACHINE\Software\Microsoft\Shell]
"AutoHide"=dword:0
'''
    (WORK / 'reginit.ini').write_text(text, encoding='cp1252')
    image_tools.run([image_tools.PB / 'tools/regcomp.exe', WORK / 'reginit.ini', WORK / 'default.fdf'], 'ppc-regcomp')
    if not (WORK / 'default.fdf').is_file():
        raise ValueError('Pocket PC registry compilation failed')
    kept_keys = [key for key in original_keys
        if (key['root'] + '\\' + key['path']) not in removed]
    compiled_values = value_map(parse_fdf((WORK / 'default.fdf').read_bytes()))
    overwritten = {('hkey_local_machine\\system\\gdi\\drivers', 'display'),
                   ('hkey_local_machine\\platform', 'name'),
                   ('hkey_local_machine\\platform', 'manufacturer'),
                   ('hkey_local_machine\\software\\microsoft\\shell', 'autohide')}
    original_values = value_map(kept_keys)
    lost_values = [key for key, value in original_values.items()
        if key not in overwritten and compiled_values.get(key) != value]
    if lost_values:
        raise ValueError('Original registry hive/value changed: ' + repr(lost_values[:20]))
    original = next(f for f in rom.files if f['name'] == 'initobj.dat')
    initobj = rom.file_data(original).decode('utf-16-le')
    lines, filtered = [], []
    for line in initobj.splitlines():
        lower = line.casefold()
        if ('startup' in lower and ('welcome.lnk' in lower or any(s in lower for s in
                ['hp ', 'tasksw.lnk', 'bod.lnk', 'usbras.lnk', 'gappr.lnk', 'hpolinit.lnk']))) or (
                ':-file(' in lower and any(s in lower for s in ['"hp ', 'hpbackup.lnk', 'hpsettings.lnk',
                'hpsecurity.lnk', 'hpgamebutton.lnk', 'hphomemenu.lnk', 'quicksettings.lnk',
                'homemenu.lnk', 'backlight.lnk', 'contrast.lnk', 'omnisolve.lnk', 'peacemakerhelp.lnk'])):
            filtered.append(line)
        else:
            lines.append(line)
    (WORK / 'initobj.dat').write_text('\r\n'.join(lines) + '\r\n', encoding='utf-16-le')
    original = next(f for f in rom.files if f['name'] == 'initdb.ini')
    (WORK / 'initdb.ini').write_bytes(rom.file_data(original))
    return {'removed_hardware_registry_keys': removed, 'removed_OEM_startup_links': filtered,
            'preserved_software_builtin_drivers': sorted(SOFTWARE_BUILTINS),
            'Today_startup_command': {'class': 'HHTaskBar', 'message': 'WM_COMMAND', 'id': 1003},
            'original_FDF_sha256': sha(data), 'touch_calibration_autostart': False,
            'original_hives_preserved': True, 'original_values_verified': len(original_values) - len(overwritten),
            'registry_keys_by_hive': {root: sum(k['root'] == root for k in original_keys)
                for root in sorted({k['root'] for k in original_keys})}}


def bootstrap(rom):
    WORK.mkdir(parents=True, exist_ok=True)
    image_tools.WORK = WORK
    image_tools.BUILD = BUILD
    settings = registry_and_files(rom)
    for name in ['nk.exe', 'nk.map', 'ddi.dll', 'dcdesktop.exe']:
        shutil.copy2(MODULES / name, WORK / name)
    (WORK / 'ce3-rom-metadata.bin').write_bytes(bytes(108))
    (WORK / 'ppc2000-test.txt').write_text('Pocket PC 2000 on emulated Dreamcast, 32 MiB RAM.\r\n', encoding='ascii')
    sources = {n: WORK / n for n in ['ddi.dll', 'dcdesktop.exe', 'default.fdf', 'initobj.dat',
                                    'initdb.ini', 'ce3-rom-metadata.bin', 'ppc2000-test.txt']}
    bib = f'''MEMORY
NK 8C010000 000F0000 RAMIMAGE
RAM {RAM_START:08X} {RAM_END - RAM_START:08X} RAM
CONFIG
AUTOSIZE=OFF
COMPRESSION=OFF
PROFILE=OFF
KERNELFIXUPS=ON
ROMFLAGS=1
FSRAMPERCENT=0x10101010
MODULES
'''
    bib += 'nk.exe ' + str(WORK / 'nk.exe') + ' NK SH\nFILES\n'
    bib += ''.join(name + ' ' + str(path) + ' NK SHU\n' for name, path in sources.items())
    (WORK / 'ce.bib').write_text(bib, encoding='ascii')
    image_tools.run([r'D:\wince-dc\vendor\wcesdk\tools\ROMIMAGE.exe', WORK / 'ce.bib'], 'ppc-bootstrap-romimage')
    nk = WORK / 'nk.bin'
    complete_rom_files(nk, sources)
    converted = convert(nk, WORK / 'ce3-rom-metadata.bin', MODULES / 'nk.exe', MODULES / 'nk.map')
    return converted, settings


def unpack_bin(data):
    if data[:7] != b'B000FF\n':
        raise ValueError('Invalid native bootstrap container')
    base, span = struct.unpack_from('<II', data, 7)
    flat, seen = bytearray(span), bytearray(span)
    cursor = 15
    while True:
        address, n, checksum = struct.unpack_from('<III', data, cursor)
        cursor += 12
        if not address:
            if checksum:
                raise ValueError('Invalid native bootstrap terminator')
            return base, flat, n
        offset = address - base
        body = data[cursor:cursor + n]
        if offset < 0 or offset + n > span or len(body) != n or sum(body) & 0xffffffff != checksum:
            raise ValueError('Invalid native bootstrap record')
        if any(seen[offset:offset + n]):
            raise ValueError('Overlapping native bootstrap records')
        flat[offset:offset + n] = body
        seen[offset:offset + n] = b'\1' * n
        cursor += n


def adapt_input(rom, module, groups):
    names = {'keybddr.dll': {'KeybdDriverInitialize': 1, 'KeybdDriverPowerHandler': 0, 'KeybdDriverSetMode': 1},
             'touch.dll': {'TouchPanelEnable': 1, 'TouchPanelDisable': 0, 'TouchPanelPowerHandler': 0,
                           'TouchPanelGetDeviceCaps': 0, 'TouchPanelSetMode': 1,
                           'TouchPanelReadCalibrationPoint': 0, 'TouchPanelReadCalibrationAbort': 1}}
    wanted = names.get(module['name'].casefold(), {})
    changes = []
    for entry in rom.exports(module) if wanted else []:
        if entry['name'] not in wanted:
            continue
        rva = entry['rva']
        body = struct.pack('<3H', 0xe000 | wanted[entry['name']], 0x000b, 0x0009)
        group = next(g for g in groups if g['rva'] <= rva and rva + len(body) <= g['rva'] + len(g['data']))
        at = rva - group['rva']
        before = bytes(group['data'][at:at + len(body)])
        group['data'][at:at + len(body)] = body
        changes.append({'function': entry['name'], 'rva': hex(rva), 'before': before.hex(), 'after': body.hex(),
                        'reason': 'Host input bridge replaces Jornada physical input initialization'})
    if len(changes) != len(wanted):
        raise ValueError('Cannot identify physical input functions')
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-native', action='store_true')
    options = parser.parse_args()
    BUILD.resolve().relative_to((ROOT / 'build').resolve())
    BUILD.mkdir(parents=True, exist_ok=True)
    data = DONOR.read_bytes()
    if sha(data) != DONOR_SHA:
        raise ValueError('Jornada donor identity changed')
    rom = JornadaRom(data)
    if not options.skip_native:
        prepare_native()
    import_check = check_native_imports(rom)
    conversion, settings = bootstrap(rom)
    base, flat, entry = unpack_bin((WORK / 'nk.bin').read_bytes())
    if base != BASE:
        raise ValueError('Unexpected bootstrap base')
    old_toc = struct.unpack_from('<I', flat, 0x44)[0] - base
    header = list(HDR.unpack_from(flat, old_toc))
    if header[5] != RAM_START or header[7] != RAM_END or RAM_END - 0x8c000000 != 32 * 1024 * 1024:
        raise ValueError('Bootstrap RAM layout is not the required 32 MiB')
    modules = [bytes(flat[old_toc + 84:old_toc + 116])]
    old_files = old_toc + 116
    files = [bytes(flat[old_files + i * 28:old_files + (i + 1) * 28]) for i in range(header[12])]
    replaced_files = {'default.fdf', 'initobj.dat', 'initdb.ini'}
    report = {'target': 'Dreamcast / Flycast / Pocket PC 2000', 'RAM_MB': 32,
              'native_kernel': {'path': str(MODULES / 'nk.exe'), 'sha256': sha((MODULES / 'nk.exe').read_bytes()), 'build': 126},
              'donor': {'path': str(DONOR), 'sha256': DONOR_SHA, 'system': 'HP Jornada 548 Pocket PC 2000', 'build': 9357},
              'SH3_page_bytes': 1024, 'SH4_page_bytes': 4096, 'module_virtual_addresses_preserved': True,
              'modules': [], 'files': [], 'settings': settings, 'native_import_check': import_check,
              'boot_verified': False}

    def alloc(body, alignment=4):
        pad = (-len(flat) - base) & (alignment - 1)
        flat.extend(bytes(pad))
        address = base + len(flat)
        flat.extend(body)
        return address

    cache = BUILD / 'compression-cache'
    cache.mkdir(exist_ok=True)

    def encode_rom(body):
        target = cache / (sha(b'CE3-ROM-4096-v1\0' + body) + '.bin')
        if target.is_file():
            result = target.read_bytes()
            if decompress(result, len(body), 4096) != body:
                raise ValueError('Cached ROM stream changed')
            return result
        result = compress(body, 4096)
        target.write_bytes(result)
        return result

    for index, module in enumerate(rom.modules):
        if module['name'].casefold() in ('nk.exe', 'ddi.dll', 'pcmcia.dll'):
            continue
        groups = page_groups(rom, module)
        changes = adapt_input(rom, module, groups)
        section_entries = []
        total = 0
        for group in groups:
            content = bytes(group['data'])
            flags = group['flags']
            encoded = encode_rom(content) if not flags & 0x80000000 else content
            if len(encoded) < len(content):
                flags |= 0x2000
                alignment = 4
            else:
                encoded = content
                alignment = 4096
            address = alloc(encoded, alignment)
            section_entries.append(SECTION.pack(len(content), group['rva'], len(encoded), address, group['real'], flags))
            total += len(encoded)
        o32 = alloc(b''.join(section_entries))
        e32 = bytearray(module['e32'])
        struct.pack_into('<H', e32, 0, len(groups))
        size = struct.unpack_from('<I', e32, 20)[0]
        struct.pack_into('<I', e32, 20, (size + 4095) & ~4095)
        e32_address = alloc(e32)
        name = alloc(module['name'].encode('ascii') + b'\0')
        row = list(module['toc'])
        row[4:8] = [name, e32_address, o32, e32_address]
        modules.append(TOC.pack(*row))
        report['modules'].append({'name': module['name'], 'original_e32_sha256': sha(module['e32']),
            'original_section_sha256': [sha(rom.section_data(s)) for s in module['sections']],
            'original_vbase': hex(struct.unpack_from('<I', e32, 8)[0]), 'new_page_groups': len(groups),
            'stored_bytes': total, 'input_adapter_patches': changes})
        if index % 16 == 0:
            print(json.dumps({'packed_module': module['name'], 'modules_done': len(modules), 'ROM_bytes': len(flat)}), flush=True)
    for item in rom.files:
        if item['name'].casefold() in replaced_files:
            continue
        row = list(item['entry'])
        original = rom.file_data(item)
        content = original
        changed = False
        pe_adaptation = None
        if original[:2] == b'MZ':
            pe = pefile.PE(data=original)
            if pe.FILE_HEADER.Machine == 0x1a2:
                content, pe_adaptation = adapt_pe_pages(original)
                changed = True
            elif pe.FILE_HEADER.Machine not in (0x1a6,):
                raise ValueError('Non-SuperH executable in donor files: ' + item['name'])
        encoded = encode_rom(bytes(content)) if content else b''
        if len(encoded) < len(content):
            row[0] |= 0x800
        else:
            encoded = content
            row[0] &= ~0x800
        row[3], row[4] = len(content), len(encoded)
        row[5] = alloc(item['name'].encode('ascii') + b'\0')
        row[6] = alloc(encoded)
        files.append(FILE.pack(*row))
        report['files'].append({'name': item['name'], 'original_bytes': len(original), 'original_sha256': sha(original),
            'PE_machine_adapted_SH3_to_SH4': changed, 'executable_sections_changed': False,
            'ROM_compression_block_bytes': 4096, 'stored_bytes': len(encoded), 'PE_page_adaptation': pe_adaptation})
    toc_size = 84 + len(modules) * 32 + len(files) * 28
    toc_address = alloc(bytes(toc_size))
    header[0:4] = [rom.header[0], rom.header[1], base, base + len(flat)]
    header[4], header[12], header[17] = len(modules), len(files), 0x1a6
    if base + len(flat) > RAM_START:
        raise ValueError('Repacked ROM overlaps 32 MiB runtime RAM region')
    toc_body = HDR.pack(*header) + b''.join(modules) + b''.join(files)
    flat[toc_address - base:toc_address - base + len(toc_body)] = toc_body
    struct.pack_into('<I', flat, 0x44, toc_address)
    fixed = conversion['kernel_pTOC_fixup']
    at = int(fixed['address'], 16) - base
    if struct.unpack_from('<I', flat, at)[0] != base + old_toc:
        raise ValueError('Native kernel pTOC initializer differs')
    struct.pack_into('<I', flat, at, toc_address)
    out = bytearray(b'B000FF\n' + struct.pack('<II', base, len(flat)))
    for start in range(0, len(flat), 1024 * 1024):
        chunk = flat[start:start + 1024 * 1024]
        out += struct.pack('<III', base + start, len(chunk), sum(chunk) & 0xffffffff) + chunk
    out += struct.pack('<III', 0, entry, 0)
    destination = BUILD / 'image/nk.bin'
    destination.parent.mkdir(exist_ok=True)
    destination.write_bytes(out)
    report.update(image={'path': str(destination), 'bytes': len(out), 'sha256': sha(out)},
                  ROM_span_bytes=len(flat), ROMHDR_address=hex(toc_address), module_count=len(modules), file_count=len(files),
                  RAM_start=hex(header[5]), RAM_free=hex(header[6]), RAM_end=hex(header[7]),
                  Pocket_PC_2000_shell_included=True, boot_verified=False)
    (ROOT / 'reports/ppc2000-image-build.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ['image', 'RAM_MB', 'ROM_span_bytes', 'module_count', 'file_count']}), flush=True)


if __name__ == '__main__':
    main()
