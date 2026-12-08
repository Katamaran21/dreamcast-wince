"""Build original CE 3.0 SH-4 components in a separate output directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

import pefile

from build_image import select
from coff_archive import machine, members, rename_definitions, symbols

ROOT = Path(__file__).resolve().parents[1]
PB = ROOT / 'vendor/pb300/common'
LIB = PB / 'sh4-retail'
SDKLIB = PB / 'sdk-sh4-retail'
OUT = ROOT / 'build/ce3/modules'
LOG = ROOT / 'build/ce3/logs'
TOOLS = Path(r'D:\wince-dc\vendor\sh-toolchain\bin\I386')

CORE = '''coremain coreloc locusa lmem thunks serdev rectapi wmgr_c accel_c
tapilib wavelib fmtmsg cryptapi rsa32 mgdi_c corecrt coreimm coresip
shexec shcore shortcut shmisc fileopen fileinfo'''.split()
GWE = '''pmstub wmbase immthunk gwesmain msgque loadstr gsetwinlong uibase kbdui
journal hotkey foregnd idle getpower nled msgbeep audio mgbase mgblt mgblt2
mgbitmap mgdc mgdibsec mgdraw mgrgn mgwinmgr mgtt mgfntfix mgpal mgprint
mgdrwtxt mgpalnat mgdx mgtci mgfe mgalias tchui iconcmn icon iconcurs winmgr
defwndproc gcache nclient sbcmn syscolor loadimg loadbmp caret accel clipbd
timer gwectrl btnctl cmbctl cdlctl edctl imgctl lbctl scbctl stcctl cursor
mcursor msgbox column menuscrl menubc drawmbar moverlap mnotapui cascade oom
startup dlgmgr dlgmnem notify notifpub notifmin gweshare calibrui oomui menu
startui'''.split()
FS = 'fsysram fsdbase fsreg fsheap fspass fsmain'.split()
FLAGS = {'COREDLL_' + name.upper(): True for name in CORE}
FLAGS.update({'GWES_' + name.upper(): True for name in GWE})
FLAGS.update({'FILESYS_' + name.upper(): True for name in FS})
FLAGS.update({name: True for name in ('COREDLL_SHELLAPIS', 'COREDLL_CORESTRW',
                                     'COREDLL_CORESTRA', 'COREDLL_CORESIOA',
                                     'COREDLL_CORESIOW', 'CE_MODULES_DEVICE',
                                     )})
# PB 3 GWES/FILESYS import the floating-point and 64-bit SH runtime helpers.
FLAGS['REMOVE_DRAGON'] = False


def environment():
    env = os.environ.copy()
    env['PATH'] = str(TOOLS) + ';' + str(TOOLS / 'SH') + ';' + env['PATH']
    return env


def run(args, name, cwd=OUT):
    cwd.mkdir(parents=True, exist_ok=True)
    LOG.mkdir(parents=True, exist_ok=True)
    (LOG / (name + '.command.txt')).write_text(subprocess.list2cmdline([str(a) for a in args]) + '\n', encoding='utf-8')
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=environment(),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (LOG / (name + '.log')).write_bytes(result.stdout)
    if result.returncode:
        print(result.stdout.decode('cp1252', errors='replace')[-18000:], flush=True)
        raise RuntimeError(name + ' failed: ' + str(result.returncode))


def aggregate(name, components, stub=None):
    directory = OUT / (name + '-objects')
    directory.mkdir(parents=True, exist_ok=True)
    objects, defined, changes = [], set(), []
    for component in components:
        for index, (member, payload) in enumerate(members(LIB / (component + '.lib'))):
            if machine(payload) != 0x1a6 or member.lower().endswith(('.res', '.rbj')):
                continue
            target = directory / (component + '-' + str(index) + '.obj')
            target.write_bytes(payload)
            objects.append(target)
            defined.update(row['name'] for row in symbols(payload) if row['defined'])
    if stub:
        for index, (member, payload) in enumerate(members(LIB / (stub + '.lib'))):
            if machine(payload) != 0x1a6 or member.lower().endswith(('.res', '.rbj')):
                continue
            payload, renamed = rename_definitions(payload, defined)
            target = directory / ('fallback-' + str(index) + '.obj')
            target.write_bytes(payload)
            objects.append(target)
            if renamed:
                changes.append({'member': member, 'renamed': renamed})
    target = OUT / (name + '-selected.lib')
    run([TOOLS / 'lib.exe', '/nologo', '/machine:SH4', '/out:' + str(target)] + objects, name + '-merge')
    (LOG / (name + '-stub-selection.json')).write_text(json.dumps(changes, indent=2) + '\n')
    return target


def report(output, inputs, **extra):
    pe = pefile.PE(str(output))
    if pe.FILE_HEADER.Machine != 0x1a6:
        raise ValueError('Expected an SH-4 binary: ' + str(output))
    result = {'path': str(output), 'bytes': output.stat().st_size,
              'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
              'architecture': 'SH4', 'machine': '0x01a6',
              'subsystem': pe.OPTIONAL_HEADER.Subsystem,
              'CE_version': '3.0',
              'imports': {entry.dll.decode(): [x.name.decode() if x.name else x.ordinal for x in entry.imports]
                          for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', [])},
              'export_count': len(getattr(getattr(pe, 'DIRECTORY_ENTRY_EXPORT', None), 'symbols', [])),
              'inputs': [{'path': str(p), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in inputs],
              **extra}
    target = ROOT / 'reports' / ('ce3-' + output.stem + '-build.json')
    target.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'built': output.name, 'bytes': result['bytes'], 'exports': result['export_count']}), flush=True)
    return result


def core(name):
    OUT.mkdir(parents=True, exist_ok=True)
    if name == 'coredll':
        components = CORE
        selected = aggregate(name, components)
        resources = 'coreres fmtres shexec shcore shortcut shmisc fileopen fileinfo'.split()
        definition = OUT / 'coredll.def'
        definition.write_text(select((LIB / 'coredll.def').read_text(encoding='ascii'), FLAGS, {}), encoding='ascii')
        args = ['/dll', '/entry:CoreDllInit', '/def:' + str(definition)]
        extra = [LIB / 'corestub.lib']
    elif name == 'gwes':
        components = GWE
        selected = aggregate(name, components, 'gwestubs')
        resources = 'gweshare calibrui oomui menu startui notifpub msgbox2 cursor2 mcursor1'.split()
        args = ['/entry:WinMain']
        platform = OUT / 'gwe-platform.obj'
        compile_c(ROOT / 'src/ce3/gwe-platform.c', platform)
        extra = [platform, SDKLIB / 'coredll.lib', SDKLIB / 'corelibc.lib']
    else:
        components = FS
        selected = aggregate(name, components, 'fsstubs')
        resources = ['filesys']
        args = ['/entry:WinMain']
        extra = [SDKLIB / 'coredll.lib', SDKLIB / 'corelibc.lib']
    inputs = [selected] + extra + [LIB / (r + '.res') for r in resources]
    output = OUT / (name + ('.dll' if name == 'coredll' else '.exe'))
    run([TOOLS / 'link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0',
         '/nodefaultlib', '/incremental:no', '/opt:ref', '/opt:icf',
         '/out:' + str(output), '/map:' + str(output.with_suffix('.map'))] + args + inputs, name + '-link')
    original = [LIB / (c + '.lib') for c in components] + extra + [LIB / (r + '.res') for r in resources]
    report(output, original, boot_verified=False, feature_flags=FLAGS if name == 'coredll' else None)


def compile_c(source, target, defines=()):
    run([TOOLS / 'SH/cl.exe', '/nologo', '/c', '/W3', '/O1', '/Gy', '/QSsh4',
         '/DUNDER_CE=300', '/D_WIN32_WCE=300', '/DUNICODE', '/D_UNICODE',
         '/DSH4=1', '/DSHx=1', '/D_SHX_=1',
         '/I' + str(PB / 'sdk-inc'), '/I' + str(PB / 'oak-inc')]
        + ['/D' + d for d in defines] + ['/Fo' + str(target), source], source.stem + '-compile')


def kernel():
    source = ROOT / 'src/ce3'
    directory = ROOT / 'build/ce3/oal'
    directory.mkdir(parents=True, exist_ok=True)
    objects = []
    for name in ('oal.c',):
        target = directory / (Path(name).stem + '.obj')
        compile_c(source / name, target, ['IN_KERNEL', 'WINCEMACRO'])
        objects.append(target)
    for name in ('startup.src', 'timer.src'):
        target = directory / (Path(name).stem + '.obj')
        run([TOOLS / 'SH/shasm.exe', '/nologo', '/cpu=SH4', '/DSH_CPU=64',
             '/I' + str(PB / 'sdk-inc'), '/Fo' + str(target), source / name], Path(name).stem + '-assemble')
        objects.append(target)
    output = OUT / 'nk.exe'
    # Keep startup's deliberately reserved MMU-marker padding first in .text.
    objects = [directory / (n + '.obj') for n in ('startup', 'timer', 'oal')]
    inputs = objects + [LIB / (n + '.lib') for n in ('nkmain', 'nkcompr', 'nocefnk', 'fulllibc')]
    run([ROOT / 'vendor/pb300/tools/link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0', '/base:0x8c000000',
         '/entry:StartUp', '/nodefaultlib', '/incremental:no', '/opt:ref',
         # Sega's ROM builder discovers pTOC/KData from COFF debug symbols.
         '/fixed:no', '/align:4096', '/debug', '/debugtype:both,fixup', '/stack:64000,64000',
         '/out:' + str(output), '/map:' + str(output.with_suffix('.map'))] + inputs, 'kernel-link')
    report(output, [source / n for n in ('oal.c', 'startup.src', 'timer.src')] + inputs[3:],
           OAL='Dreamcast, emulator bring-up', configured_RAM_MB=32, boot_verified=False)


def display():
    source = ROOT / 'src/ce3/display.cpp'
    target = OUT / 'display.obj'
    # winddi.h exposes engine callbacks as data pointers only for DDI builds.
    compile_c(source, target, ['WINCEMACRO', 'DDI=1'])
    output = OUT / 'ddi.dll'
    inputs = [target, LIB / 'gpe.lib', LIB / 'emul.lib',
              SDKLIB / 'coredll.lib', SDKLIB / 'corelibc.lib']
    run([TOOLS / 'link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0',
         '/dll', '/entry:_DllMainCRTStartup', '/nodefaultlib', '/incremental:no', '/opt:ref',
         '/out:' + str(output), '/map:' + str(output.with_suffix('.map')),
         '/def:' + str(ROOT / 'src/ce3/display.def')] + inputs, 'display-link')
    report(output, [source, ROOT / 'src/ce3/display.def'] + inputs[1:], boot_verified=False)


def application(name):
    if name == 'xplorer':
        directory = ROOT / 'xplorer'
        sources = [directory / (n + '.c') for n in
                   ('main', 'xplorer_view', 'xplorer_icons', 'xplorer_desktop',
                    'xplorer_taskbar', 'xplorer_taskmgr', 'xplorer_run', 'xplorer_navglyph')]
        defines = ['XPLORER_KERNEL_TEST=1']
    else:
        sources = [ROOT / 'src/ce3/start.c']
        defines = []
    objects = []
    for source in sources:
        target = OUT / (name + '-' + source.stem + '.obj')
        compile_c(source, target, defines)
        objects.append(target)
    output = OUT / (name + '.exe')
    inputs = objects + [SDKLIB / 'coredll.lib', SDKLIB / 'corelibc.lib']
    run([TOOLS / 'link.exe', '/nologo', '/machine:SH4', '/subsystem:windowsce,3.0',
         '/entry:WinMain', '/nodefaultlib', '/incremental:no', '/opt:ref',
         '/out:' + str(output), '/map:' + str(output.with_suffix('.map'))] + inputs,
        name + '-link')
    report(output, sources + inputs[-2:], boot_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('targets', nargs='+', choices=['coredll', 'gwes', 'filesys', 'kernel', 'display',
                                                      'xplorer', 'dcdesktop'])
    options = parser.parse_args()
    for name in options.targets:
        if name == 'kernel': kernel()
        elif name == 'display': display()
        elif name in ('xplorer', 'dcdesktop'): application(name)
        else: core(name)


if __name__ == '__main__':
    main()
