"""Run only an isolated Pocket PC 2000 guest, with no host input hooks or focus."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time

from guest_debug import Guest, ROOT
from start_ce3_probe import framebuffer, records, serial_ring
from start_xplorer_probe import hide


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--timeout', type=int, default=60)
    parser.add_argument('--keep-running', action='store_true')
    args = parser.parse_args()
    root = ROOT / 'run' / ('ppc2000-probe-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    root.resolve().relative_to((ROOT / 'run').resolve())
    profile = root / 'flycast'
    shutil.copytree(ROOT / 'build/ppc2000/disc', root / 'disc')
    shutil.copy2(ROOT / 'build/ppc2000/image/nk.bin', root / 'NK.bin')
    profile.mkdir()
    for directory in ('BiosPath', 'MappingsPath', 'SavePath', 'SavestatePath', 'VMUPath'):
        (profile / directory).mkdir()
    source = ROOT / 'run/DREAMCAST_CE212_RUN_FIXED/flycast'
    shutil.copy2(source / 'flycast.exe', profile / 'flycast.exe')
    config = (source / 'emu.cfg.template').read_text('utf-8')
    config = config.replace('@PROFILE@', str(profile)).replace('@DISC@', str(root / 'disc'))
    config = config.replace('Dreamcast.RamMod32MB = no', 'Dreamcast.RamMod32MB = yes')
    (profile / 'emu.cfg').write_text(config, encoding='utf-8')
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    with (profile / 'host.log').open('wb') as output:
        process = subprocess.Popen([str(profile / 'flycast.exe'), str(root / 'disc/disc.gdi')],
            cwd=profile, stdout=output, stderr=subprocess.STDOUT, startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (profile / 'last.pid').write_text(str(process.pid))
    report = {'pid': process.pid, 'profile': str(profile), 'RAM_MB': 32, 'hidden': True,
        'host_input_hooks': False, 'host_focus_requested': False,
        'NK_sha256': hashlib.sha256((root / 'NK.bin').read_bytes()).hexdigest(),
        'Pocket_PC_2000_shell_included': True, 'original_shell_window_visible': False,
        'original_today_activated': False, 'boot_verified': False}
    (ROOT / 'build/ppc2000/last-probe.json').write_text(json.dumps(report))
    guest = None
    last_stage = None
    last_error = ''
    today_seen = None
    deadline = time.monotonic() + args.timeout
    try:
        print(json.dumps({'started_pid': process.pid, 'profile': str(profile), 'hidden': True}), flush=True)
        while time.monotonic() < deadline:
            hide(process.pid)
            if process.poll() is not None:
                report['emulator_exit'] = process.returncode
                break
            try:
                if guest is None:
                    guest = Guest(process.pid, write=True, profile=profile)
                    last_error = ''
                if guest.ram_bytes != 32 * 1024 * 1024:
                    raise RuntimeError('Pocket PC probe requires 32 MiB RAM')
                ram = guest.read(guest.ram, guest.ram_bytes)
                report['OAL'] = records(ram, 0xc3dcc001)
                report['version'] = records(ram, 0xc3dcc002)
                stage = max((x['values'][1] for x in report['OAL']), default=0)
                if stage != last_stage:
                    print(json.dumps({'OAL_stage': stage, 'version': report['version']}), flush=True)
                    last_stage = stage
                serial = serial_ring(ram)
                if 'DC PPC2000: original Today startup=1' in serial:
                    report['original_today_activated'] = True
                    if today_seen is None:
                        today_seen = time.monotonic()
                if serial:
                    (root / 'serial.txt').write_text(serial, encoding='utf-8')
                try:
                    state = guest.state()
                except RuntimeError:
                    state = None
                if state:
                    report['desktop'] = state
                    if state['explorer_exit'] == 259 and state['polls'] > 100:
                        windows = guest.windows()
                        report['windows'] = windows
                        shell_pids = {x['values'][5] for x in report['version'] if x['values'][1:3] == [3, 0]}
                        report['original_shell_window_visible'] = any(
                            x['visible'] and x['pid'] in shell_pids for x in windows['windows'])
                        if (report['original_shell_window_visible'] and today_seen is not None
                                and time.monotonic() - today_seen >= 2):
                            last_error = ''
                            break
            except (OSError, RuntimeError) as error:
                last_error = str(error)
            time.sleep(.25)
        report['last_error'] = last_error
        if guest and process.poll() is None:
            report['RAM_bytes'] = guest.ram_bytes
            ram = guest.read(guest.ram, guest.ram_bytes)
            (root / 'RAM.bin').write_bytes(ram)
            serial = serial_ring(ram)
            (root / 'serial.txt').write_text(serial, encoding='utf-8')
            report['serial_tail'] = serial[-7000:]
            context = guest.read(guest.base - 512, 512)
            (root / 'CPU.bin').write_bytes(context)
            report['CPU'] = {**{'R' + str(i): hex(struct.unpack_from('<I', context, 192 + i * 4)[0]) for i in range(16)},
                **{name: hex(struct.unpack_from('<I', context, offset)[0])
                    for name, offset in (('VBR', 316), ('PR', 320), ('PC', 328))}}
            framebuffer(guest, root / 'framebuffer.png')
        (root / 'boot.json').write_text(json.dumps(report, indent=2) + '\n')
        (ROOT / 'reports/ppc2000-boot.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2), flush=True)
    finally:
        if guest:
            guest.close()
        if process.poll() is None and not args.keep_running:
            process.terminate()
            process.wait(timeout=10)
    if not report['original_shell_window_visible'] or not report['original_today_activated']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
