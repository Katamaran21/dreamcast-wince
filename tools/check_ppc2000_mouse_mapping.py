"""Check the packaged mouse's physical screen mapping in a hidden 32 MiB guest."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from guest_debug import Guest, ROOT
from start_ce3_probe import framebuffer, serial_ring
from start_xplorer_probe import hide


def start_menu(windows):
    return any(entry['visible'] and entry['class'] == 'MNU'
               and entry['left'] == 0 and entry['top'] == 25
               for entry in windows['windows'])


def main():
    package = ROOT / 'run/DREAMCAST_PPC2000_TEST'
    root = ROOT / 'run' / ('ppc2000-mouse-check-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    profile = root / 'flycast'
    profile.mkdir(parents=True)
    for name in ('BiosPath', 'MappingsPath', 'SavePath', 'SavestatePath', 'VMUPath', 'data'):
        (profile / name).mkdir()
    shutil.copy2(package / 'MOUSE_PPC2000.exe', root / 'MOUSE_PPC2000.exe')
    shutil.copy2(package / 'flycast/flycast.exe', profile / 'flycast.exe')
    config = (package / 'flycast/emu.cfg.template').read_text(encoding='utf-8')
    config = config.replace('@PROFILE@', str(profile)).replace('@DISC@', str(package / 'disc'))
    config = config.replace('left = 365', 'left = -30000').replace('top = 147', 'top = -30000')
    if 'Dreamcast.RamMod32MB = yes' not in config:
        raise RuntimeError('The packaged configuration does not specify 32 MiB RAM')
    (profile / 'emu.cfg').write_text(config, encoding='utf-8')
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    guest = None
    with (profile / 'host.log').open('wb') as stream:
        process = subprocess.Popen([str(profile / 'flycast.exe'), str(package / 'disc/disc.gdi')],
                                   cwd=profile, startupinfo=startup, creationflags=flags,
                                   stdout=stream, stderr=subprocess.STDOUT)
    report = {'pid': process.pid, 'profile': str(profile), 'hidden': True,
              'host_input_hooks': False, 'host_focus_requested': False,
              'NK_sha256': hashlib.sha256((package / 'NK.bin').read_bytes()).hexdigest(),
              'mouse_helper_sha256': hashlib.sha256((root / 'MOUSE_PPC2000.exe').read_bytes()).hexdigest(),
              'mouse_helper_source_sha256': hashlib.sha256((ROOT / 'tools/MouseBridge.cs').read_bytes()).hexdigest()}

    def helper(mode, values=()):
        result = subprocess.run([str(root / 'MOUSE_PPC2000.exe'), str(process.pid), mode]
                                + [str(value) for value in values], cwd=root, startupinfo=startup,
                                creationflags=flags, timeout=8)
        if result.returncode:
            error = root / 'MOUSE_ERROR.txt'
            raise RuntimeError(error.read_text(encoding='utf-8') if error.exists() else str(result.returncode))

    try:
        print(json.dumps({'hidden_test_pid': process.pid, 'profile': str(profile)}), flush=True)
        deadline = time.monotonic() + 60
        last_error = ''
        while time.monotonic() < deadline:
            hide(process.pid)
            if process.poll() is not None:
                raise RuntimeError('The isolated Flycast exited before the test')
            try:
                if guest is None:
                    guest = Guest(process.pid, write=True, profile=profile)
                state = guest.state()
                if state['explorer_exit'] == 259 and state['polls'] > 100:
                    serial = serial_ring(guest.read(guest.ram, guest.ram_bytes))
                    if 'DC PPC2000: original Today startup=1' in serial:
                        break
            except (OSError, RuntimeError) as error:
                last_error = str(error)
            time.sleep(.2)
        else:
            raise TimeoutError('Pocket PC did not become ready: ' + last_error)
        if guest.ram_bytes != 32 * 1024 * 1024:
            raise RuntimeError('The guest RAM limit differs from 32 MiB')
        report['RAM_bytes'] = guest.ram_bytes
        time.sleep(.5)
        helper('--check-mapping')
        mapping = (root / 'MOUSE_MAPPING_TEST.txt').read_text(encoding='utf-8')
        match = re.search(r'Screen=(-?\d+),(-?\d+) Framebuffer=162,18', mapping)
        if not match:
            raise RuntimeError('Start mapping is missing from the check report')
        point = tuple(int(value) for value in match.groups())
        if start_menu(guest.windows()):
            guest.key(0x1b)
        before = guest.state()
        packets = [value for button in (0, 1, 0) for value in (*point, button)]
        helper('--test-screen', packets)
        windows = guest.windows()
        after = guest.state()
        if not start_menu(windows) or (after['di_x'], after['di_y']) != (14, 12):
            raise RuntimeError('The physical screen click did not open Start at the intended point')
        if after['mouse_edges'] - before['mouse_edges'] != 2:
            raise RuntimeError('Unexpected number of guest mouse button transitions')
        framebuffer(guest, ROOT / 'reports/ppc2000-dpi-start-menu.png')
        report.update(physical_screen_point=point, framebuffer_point=[162, 18], guest_point=[14, 12],
                      mapping_report=mapping, mouse_protocol=(root / 'MOUSE_TEST.txt').read_text(encoding='utf-8'),
                      Start_menu_opened=True, button_edges_added=2,
                      pointer_overlay_render_verified=True, pointer_overlay_click_through_verified=True,
                      pointer_overlay_no_activation_verified=True, pointer_overlay_inactive_hide_verified=True)
        helper('--test-screen', packets)
        if start_menu(guest.windows()):
            raise RuntimeError('The second physical screen click did not close Start')
        report['Start_open_close_verified'] = True
        report['state'] = guest.state()
        serial = serial_ring(guest.read(guest.ram, guest.ram_bytes))
        (ROOT / 'reports/ppc2000-dpi-mouse-serial.txt').write_text(serial, encoding='utf-8')
        if 'Exception ' in serial:
            raise RuntimeError('The guest reported an exception during the pointer test')
        shutil.copy2(root / 'MOUSE_POINTER_TEST.png', ROOT / 'reports/ppc2000-mouse-pointer.png')
        (ROOT / 'reports/ppc2000-dpi-mouse-check.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({key: report[key] for key in ('RAM_bytes', 'physical_screen_point', 'guest_point',
                         'Start_menu_opened', 'Start_open_close_verified', 'mouse_helper_sha256')}, indent=2), flush=True)
    finally:
        if guest:
            guest.close()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


if __name__ == '__main__':
    main()
