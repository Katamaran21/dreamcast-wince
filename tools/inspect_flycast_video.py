"""Read the project's Flycast video registers without showing or pausing its window."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import struct

import pefile

from guest_debug import Guest


class Module(c.Structure):
    _fields_ = [('size', w.DWORD), ('module_id', w.DWORD), ('process_id', w.DWORD),
                ('global_usage', w.DWORD), ('process_usage', w.DWORD),
                ('base', c.c_void_p), ('bytes', w.DWORD), ('handle', w.HMODULE),
                ('name', w.WCHAR * 256), ('path', w.WCHAR * 260)]


def video_registers(guest, pid, executable):
    kernel = guest.kernel
    kernel.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = w.HANDLE
    kernel.Module32FirstW.argtypes = [w.HANDLE, c.POINTER(Module)]
    kernel.Module32NextW.argtypes = [w.HANDLE, c.POINTER(Module)]
    snapshot = kernel.CreateToolhelp32Snapshot(0x8 | 0x10, pid)
    if snapshot == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    base = None
    try:
        module = Module(); module.size = c.sizeof(Module)
        found = kernel.Module32FirstW(snapshot, c.byref(module))
        while found:
            if Path(module.path).resolve() == executable.resolve():
                base = module.base
                break
            found = kernel.Module32NextW(snapshot, c.byref(module))
    finally:
        kernel.CloseHandle(snapshot)
    if base is None:
        raise RuntimeError('The validated Flycast executable is not mapped')
    pe = pefile.PE(str(executable), fast_load=True)
    section = next(s for s in pe.sections if s.Name.rstrip(b'\0') == b'.data')
    data = guest.read(base + section.VirtualAddress, section.Misc_VirtualSize)
    needle = struct.pack('<II', 0x17fd11db, 0x11)
    candidates = []
    offset = data.find(needle)
    names = {'FB_R_CTRL': 0x44, 'FB_R_SOF1': 0x50, 'FB_R_SOF2': 0x54,
             'FB_R_SIZE': 0x5c, 'SPG_CONTROL': 0xd0, 'SPG_LOAD': 0xd8,
             'VO_CONTROL': 0xe8, 'VO_STARTX': 0xec, 'VO_STARTY': 0xf0,
             'SCALER_CTL': 0xf4}
    while offset >= 0:
        if offset + 0x100 <= len(data):
            values = {name: struct.unpack_from('<I', data, offset + address)[0]
                      for name, address in names.items()}
            if values['FB_R_CTRL'] == 0x00800005 and values['FB_R_SIZE'] == 0x00177d3f:
                candidates.append(values)
        offset = data.find(needle, offset + 4)
    if len(candidates) != 1:
        raise RuntimeError('Expected one active VGA register bank, found ' + str(len(candidates)))
    values = candidates[0]
    if values['SPG_LOAD'] != 0x020c0359:
        raise RuntimeError('Unexpected VGA timing')
    return {'registers': {name: hex(value) for name, value in values.items()},
            'framebuffer_enabled': bool(values['FB_R_CTRL'] & 1),
            'video_blanked': bool(values['VO_CONTROL'] & 8),
            'scanout_width': 640, 'scanout_height': 480,
            'shift_x_pixels': (values['VO_STARTX'] & 0x3ff) - 0xa8,
            'shift_y_pixels': (values['VO_STARTY'] & 0x3ff) - 0x28}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--profile', required=True, type=Path)
    parser.add_argument('--output', type=Path)
    options = parser.parse_args()
    guest = Guest(options.pid, profile=options.profile)
    try:
        report = {'pid': options.pid, **video_registers(guest, options.pid, options.profile / 'flycast.exe')}
    finally:
        guest.close()
    if options.output:
        options.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    if (report['shift_x_pixels'] or report['shift_y_pixels']
            or not report['framebuffer_enabled'] or report['video_blanked']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
