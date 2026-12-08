"""Build a separate CE 3.0 SH-4 bring-up ROM from original PB 3 components."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pefile

from build_image import select
from complete_bin import complete_rom_files
from adapt_ce3_rom import convert

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/ce3'
WORK = BUILD / 'image'
MODULES = BUILD / 'modules'
PB = ROOT / 'vendor/pb300'
SDK = ROOT / 'vendor/ppc2000-sdk/emulation/windows'
NAMES = ('nk.exe', 'coredll.dll', 'filesys.exe', 'gwes.exe', 'ddi.dll', 'dcdesktop.exe', 'xplorer.exe')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(arguments, label):
    env = os.environ.copy()
    env.update(COUNTRY='USA', _FLATRELEASEDIR=str(WORK), _TGTCPUTYPE='SHX', _TGTCPU='SH4',
               _WINCEDRIVE=PB.drive, _WINCEROOT=str(PB)[len(PB.drive):],
               CEVersion='300', CESubsystem='windowsce,3.0')
    env['PATH'] = str(PB / 'tools') + ';' + env['PATH']
    logs = BUILD / 'logs'
    logs.mkdir(parents=True, exist_ok=True)
    (logs / (label + '.command.txt')).write_text(subprocess.list2cmdline([str(x) for x in arguments]) + '\n')
    result = subprocess.run([str(x) for x in arguments], cwd=WORK, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (logs / (label + '.log')).write_bytes(result.stdout)
    if result.returncode:
        print(result.stdout.decode('cp1252', errors='replace')[-15000:], flush=True)
        raise RuntimeError(label + ' failed: ' + str(result.returncode))


def main():
    WORK.resolve().relative_to((ROOT / 'build').resolve())
    WORK.mkdir(parents=True, exist_ok=True)
    modules = {}
    exports = {}
    for name in NAMES:
        source = MODULES / name
        pe = pefile.PE(str(source))
        if pe.FILE_HEADER.Machine != 0x1a6:
            raise ValueError('Wrong CPU architecture: ' + name)
        exports[name] = set()
        for symbol in getattr(getattr(pe, 'DIRECTORY_ENTRY_EXPORT', None), 'symbols', []):
            exports[name].add(symbol.ordinal)
            if symbol.name: exports[name].add(symbol.name.decode('ascii'))
        imports = {entry.dll.decode('ascii').lower(): [s.name.decode('ascii') if s.name else s.ordinal for s in entry.imports]
                   for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', [])}
        modules[name] = {'source': str(source), 'sha256': digest(source), 'bytes': source.stat().st_size,
                         'machine': hex(pe.FILE_HEADER.Machine), 'imports': imports}
        shutil.copy2(source, WORK / name)
        if source.with_suffix('.map').exists(): shutil.copy2(source.with_suffix('.map'), WORK / (Path(name).stem + '.map'))
    missing = []
    for name, module in modules.items():
        for dll, symbols in module['imports'].items():
            for symbol in symbols:
                if symbol not in exports.get(dll, set()):
                    missing.append({'module': name, 'dll': dll, 'symbol': symbol})
    if missing: raise ValueError('Unresolved CE 3 imports: ' + json.dumps(missing))

    # SDK emulation executables are x86; only CPU-independent NLS/font data is used.
    files = ('wince.nls', 'tahoma.ttf', 'tahomabd.ttf', 'cour.ttf')
    for name in files: shutil.copy2(SDK / name, WORK / name)
    flags = {'CE_MODULES_GWES': True, 'COREDLL_SHORTCUT': True}
    common_reg = (PB / 'common/files/common.reg').read_text(encoding='cp1252')
    # This PB 3 media omits the closing SECUR32 directive before RSABASE.
    # Repair only the local preprocessing input; retain the extracted source.
    common_reg = common_reg.replace('; @CESYSGEN IF CE_MODULES_RSABASE',
                                    '; @CESYSGEN ENDIF CE_MODULES_SECUR32\n'
                                    '; @CESYSGEN IF CE_MODULES_RSABASE', 1)
    registry = select(common_reg, flags,
                      {'COUNTRY': 'USA', 'INITNOCOMM': '1'})
    registry = registry.replace('"Depend30"=hex:14,00', '')
    replacements = {'LOC_LCID': '409', 'LOC_ACP': '4e4',
                    'LOC_MENUBARFONTWEIGHT': '190', 'LOC_BUTTONFONTWEIGHT': '190'}
    for old, new in replacements.items(): registry = registry.replace(old, new)
    if re.search(r'\bA?LOC_\w+', registry): raise ValueError('Unresolved registry localization')
    registry += r'''
[HKEY_LOCAL_MACHINE\init]
"Launch50"="dcdesktop.exe"
"Depend50"=hex:1e,00
[HKEY_LOCAL_MACHINE\System\GDI\Drivers]
"Display"="ddi.dll"
[HKEY_LOCAL_MACHINE\System\GDI\FontAlias]
"System"="Tahoma"
"MS Sans Serif"="Tahoma"
[HKEY_LOCAL_MACHINE\Platform]
"Name"="Dreamcast CE 3.0 test"
"Type"=dword:2
[HKEY_CURRENT_USER\ControlPanel\Desktop]
"Wallpaper"=""
[HKEY_CURRENT_USER\ControlPanel\Keybd]
"InitialDelay"=dword:1f4
"RepeatRate"=dword:1e
'''
    (WORK / 'reginit.ini').write_text('REGEDIT4\n' + registry, encoding='cp1252')
    run([PB / 'tools/regcomp.exe', WORK / 'reginit.ini', WORK / 'default.fdf'], 'ce3-regcomp')
    if not (WORK / 'default.fdf').is_file():
        raise RuntimeError('REGCOMP did not produce a registry; see ce3-regcomp.log')
    (WORK / 'initobj.dat').write_text('''root:-Directory("My Documents")
root:-Directory("Program Files")
Directory("\\Windows"):-Directory("Desktop")
Directory("\\Windows"):-Directory("Programs")
Directory("\\Windows"):-Directory("Recent")
''', encoding='utf-16-le')
    (WORK / 'initdb.ini').write_text('', encoding='cp1252')
    (WORK / 'ce3-rom-metadata.bin').write_bytes(b'\0'*(108*len(NAMES)))
    (WORK / 'ce3-test.txt').write_text(
        'Windows CE 3.0 SH-4 bring-up on an emulated Dreamcast, 32 MiB.\r\n'
        'xplorer is a test shell. Original Pocket PC 2000 Today/PIM are not included.\r\n', encoding='ascii')
    bib = '''MEMORY
NK  8C010000 006F0000 RAMIMAGE
RAM 8C700000 01900000 RAM
CONFIG
AUTOSIZE=ON
COMPRESSION=ON
PROFILE=OFF
KERNELFIXUPS=ON
ROMFLAGS=1
FSRAMPERCENT=0x10101010
MODULES
'''
    bib += ''.join(name + ' ' + str(WORK / name) + ' NK ' + ('S' if name == 'xplorer.exe' else 'SH') + '\n' for name in NAMES)
    bib += 'FILES\n'
    sources = {name: WORK / name for name in files + ('default.fdf', 'initobj.dat', 'initdb.ini',
                                                     'ce3-test.txt', 'ce3-rom-metadata.bin')}
    bib += ''.join(name + ' ' + str(path) + ' NK ' + ('SH' if name == 'ce3-test.txt' else 'SHU') + '\n'
                   for name, path in sources.items())
    (WORK / 'ce.bib').write_text(bib, encoding='ascii')
    romimage = Path(r'D:\wince-dc\vendor\wcesdk\tools\ROMIMAGE.exe')
    run([romimage, WORK / 'ce.bib'], 'ce3-romimage')
    nk = WORK / 'nk.bin'
    if not nk.is_file(): raise RuntimeError('PB 3 ROMIMAGE did not produce nk.bin')
    completion = complete_rom_files(nk, sources)
    conversion = convert(nk, WORK / 'ce3-rom-metadata.bin',
                         MODULES / 'nk.exe', MODULES / 'nk.map')
    report = {'target': 'Dreamcast CE 3.0 SH-4 bring-up', 'configured_RAM_MB': 32,
              'kernel': 'Original Microsoft CE 3.0 SH-4 nkmain, Dreamcast OAL',
              'modules': modules, 'unresolved_imports': missing,
              'ROM_tools': {'romimage': str(romimage), 'regcomp': str(PB / 'tools/regcomp.exe')},
              'image': {'path': str(nk), 'bytes': nk.stat().st_size, 'sha256': digest(nk)},
              'file_completion': completion, 'CE3_e32_metadata_conversion':conversion, 'boot_verified': False,
              'Pocket_PC_2000_shell_included': False}
    (ROOT / 'reports/ce3-image-build.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'image': str(nk), 'bytes': nk.stat().st_size, 'unresolved_imports': len(missing)}), flush=True)


if __name__ == '__main__': main()
