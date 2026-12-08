"""Exercise original Pocket PC applications in one isolated diagnostic guest."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import time

from guest_debug import Guest, ROOT
from start_ce3_probe import framebuffer, serial_ring

APPLICATIONS = [('Calculator', 'calc.exe'), ('File Explorer', 'fexplore.exe'),
                ('Notes', 'notes.exe'), ('Pocket Word', 'pword.exe'), ('Pocket Excel', 'pxl.exe'),
                ('Internet Explorer', 'iexplore.exe'), ('Calendar', 'calendar.exe'),
                ('Contacts', 'addrbook.exe'), ('Tasks', 'tasks.exe')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--profile', type=Path, required=True)
    args = parser.parse_args()
    guest = Guest(args.pid, write=True, profile=args.profile)
    report = {'NK_sha256': hashlib.sha256((ROOT / 'build/ppc2000/image/nk.bin').read_bytes()).hexdigest(),
              'RAM_bytes': guest.ram_bytes, 'applications': []}
    output = ROOT / 'reports/ppc2000-app-suite.json'
    try:
        if guest.ram_bytes != 32 * 1024 * 1024:
            raise RuntimeError('This test requires exactly 32 MiB RAM')
        report['after_boot'] = guest.state()
        taskbar = next(w for w in guest.windows()['windows'] if w['class'] == 'HHTaskBar')['hwnd']
        guest.command(14, taskbar, 0x111, 1003)
        time.sleep(.3)
        framebuffer(guest, ROOT / 'reports/ppc2000-today-final.png')
        guest.click(15, 12)
        time.sleep(.25)
        framebuffer(guest, ROOT / 'reports/ppc2000-menu-regression.png')
        polls = guest.state()['polls']
        windows = guest.windows()
        guest.click(55, 61)
        time.sleep(.3)
        report['menu_enumeration_completed'] = bool(windows['generation'])
        report['mouse_after_menu_query'] = guest.state()['polls'] > polls and guest.state()['command'] == 0
        print('Menu and mouse:', report['mouse_after_menu_query'], flush=True)
        for label, executable in APPLICATIONS:
            seen = {w['hwnd'] for w in guest.windows()['windows']}
            launched = guest.command(1, path='\\Windows\\' + executable)
            time.sleep(2)
            windows = guest.windows()['windows']
            visible = [w for w in windows if w['visible'] and w['hwnd'] not in seen
                       and w['left'] < 240 and w['right'] > 0 and w['top'] < 320]
            if label == 'Calculator' and visible:
                for point in [(120, 221), (213, 267), (165, 221), (165, 267)]:
                    guest.click(*point)
                time.sleep(.25)
            if label == 'Pocket Word' and visible:
                for point in [(32, 231), (48, 231), (64, 231)]:
                    guest.click(*point)
                time.sleep(.25)
            framebuffer(guest, ROOT / ('reports/ppc2000-app-' + executable + '.png'))
            record = {'application': label, 'executable': executable,
                      'CreateProcess_result': launched['result'], 'error': launched['error'],
                      'new_visible_windows': visible, 'child_pid': launched['child_pid'],
                      'child_exit': guest.state()['child_exit'], 'state': guest.state()}
            report['applications'].append(record)
            print(json.dumps({'application': label, 'launched': record['CreateProcess_result'],
                              'error': record['error'], 'visible': bool(visible),
                              'child_exit': record['child_exit']}), flush=True)
            for window in visible:
                if not window['owner'] and window['pid'] == launched['child_pid']:
                    guest.command(14, window['hwnd'], 0x10)
            deadline = time.monotonic() + 3
            while guest.state()['child_exit'] == 259 and time.monotonic() < deadline:
                time.sleep(.1)
            record['normal_close_exit'] = guest.state()['child_exit']
            guest.command(14, taskbar, 0x111, 1003)
            time.sleep(.3)
            output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        serial = serial_ring(guest.read(guest.ram, guest.ram_bytes))
        (ROOT / 'reports/ppc2000-app-suite-serial.txt').write_text(serial, encoding='utf-8')
        report['exceptions'] = re.findall(r'Exception[^\r\n]*', serial)
        report['after_apps'] = guest.state()
        output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        if report['exceptions'] or not report['mouse_after_menu_query'] or not all(
                a['CreateProcess_result'] and a['new_visible_windows'] and a['child_exit'] == 259
                and a['normal_close_exit'] == 0
                for a in report['applications']):
            raise RuntimeError('One or more application/input checks failed; inspect the report and screenshots')
        print('Nine application windows verified; no guest exceptions.', flush=True)
    finally:
        guest.close()


if __name__ == '__main__':
    main()
