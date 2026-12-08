"""Run an isolated, hidden CE 3.0 Dreamcast guest and record its actual boot state."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import time
from datetime import datetime

from PIL import Image

from guest_debug import Guest, ROOT
from start_xplorer_probe import hide


def records(ram, magic):
    output = []
    needle = struct.pack('<I',magic)
    offset = ram.find(needle)
    while offset >= 0:
        if offset+32 <= len(ram):
            values = struct.unpack_from('<8I',ram,offset)
            output.append({'offset':hex(offset),'values':list(values)})
        offset = ram.find(needle,offset+4)
    return output


def framebuffer(guest, path):
    # Framebuffer uses the Dreamcast 32-bit VRAM aperture. The reported host
    # VRAM64 buffer interleaves its two banks in units of four bytes.
    data = guest.read(guest.vram,1280*480*2)
    linear = bytearray(1280*480)
    for offset in range(0,len(linear),4): linear[offset:offset+4]=data[offset*2:offset*2+4]
    Image.frombytes('RGB',(640,480),bytes(linear),'raw','BGR;16',0,1).save(path)


def serial_ring(ram):
    needle=struct.pack('<II',0xc3dcc003,16384)
    start=ram.find(needle)
    while start >= 0:
        written=struct.unpack_from('<I',ram,start+8)[0]
        if written and start+12+16384 <= len(ram):
            data=ram[start+12:start+12+16384]
            if written <= 16384: data=data[:written]
            else:
                position=written & 16383
                data=data[position:]+data[:position]
            return data.decode('cp1252',errors='replace')
        start=ram.find(needle,start+4)
    return ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--timeout',type=int,default=60)
    parser.add_argument('--keep-running',action='store_true')
    options = parser.parse_args()
    profile_root = ROOT / 'run' / ('ce3-probe-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    profile = profile_root/'flycast'
    profile_root.resolve().relative_to((ROOT/'run').resolve())
    shutil.copytree(ROOT/'build/ce3/disc',profile_root/'disc')
    shutil.copy2(ROOT/'build/ce3/image/nk.bin',profile_root/'NK.bin')
    profile.mkdir()
    for directory in ('BiosPath','MappingsPath','SavePath','SavestatePath','VMUPath'):
        (profile/directory).mkdir()
    source = ROOT/'run/DREAMCAST_CE212_RUN_FIXED/flycast'
    shutil.copy2(source/'flycast.exe',profile/'flycast.exe')
    config = (source/'emu.cfg.template').read_text('utf-8')
    config = config.replace('@PROFILE@',str(profile)).replace('@DISC@',str(profile_root/'disc'))
    config = config.replace('Dreamcast.RamMod32MB = no','Dreamcast.RamMod32MB = yes')
    config = config.replace('Debug.GDBEnabled = no','Debug.GDBEnabled = yes')
    config = config.replace('Debug.GDBPort = 3263','Debug.GDBPort = 3264')
    # The OAL keeps a serial ring in guest RAM; hidden tests need no console.
    (profile/'emu.cfg').write_text(config,encoding='utf-8')
    startup = subprocess.STARTUPINFO(); startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW; startup.wShowWindow = 0
    with (profile/'host.log').open('wb') as stream:
        process = subprocess.Popen([str(profile/'flycast.exe'),str(profile_root/'disc/disc.gdi')],cwd=profile,
            stdout=stream,stderr=subprocess.STDOUT,startupinfo=startup,
            creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    (profile/'last.pid').write_text(str(process.pid))
    (ROOT/'build/ce3/last-probe.json').write_text(json.dumps({'pid':process.pid,'profile':str(profile)}))
    report = {'pid':process.pid,'profile':str(profile),'RAM_MB':32,'hidden':True,
              'host_input_hooks':False,'NK_sha256':hashlib.sha256((profile_root/'NK.bin').read_bytes()).hexdigest(),
              'boot_verified':False,'Pocket_PC_2000_shell_included':False}
    guest = None; state = None; last_error = ''; last_stage = None
    deadline = time.monotonic()+options.timeout
    try:
        print(json.dumps({'started_pid':process.pid,'profile':str(profile),'hidden':True}),flush=True)
        while time.monotonic() < deadline:
            hide(process.pid)
            if process.poll() is not None:
                report['emulator_exit']=process.returncode; break
            try:
                if guest is None: guest=Guest(process.pid,write=True,profile=profile)
                ram = guest.read(guest.ram,guest.ram_bytes)
                oal = records(ram,0xc3dcc001)
                version = records(ram,0xc3dcc002)
                report.update(OAL=oal,version=version)
                stage = max((x['values'][1] for x in oal),default=0)
                if stage != last_stage:
                    print(json.dumps({'OAL_stage':stage,'version_records':version}),flush=True); last_stage=stage
                try: state=guest.state()
                except RuntimeError: state=None
                if state: report['desktop']=state
                if (state and state['explorer_exit']==259 and state['polls']>100
                        and any(x['values'][1:3]==[3,0] for x in version)):
                    windows=guest.windows(); report['windows']=windows
                    visible=[x for x in windows['windows'] if x['visible']]
                    report['boot_verified']=any(x['class']=='XplorerDesktop' for x in visible) and any(x['class']=='XplorerTaskbar' for x in visible)
                    if report['boot_verified']:
                        last_error = ''
                        break
            except (OSError,RuntimeError) as error: last_error=str(error)
            time.sleep(.25)
        report['last_error']=last_error
        if guest:
            report['RAM_bytes']=guest.ram_bytes
            ram=guest.read(guest.ram,guest.ram_bytes)
            (ROOT/'reports/ce3-last-ram.bin').write_bytes(ram)
            serial=serial_ring(ram)
            if serial:
                (ROOT/'reports/ce3-serial.txt').write_text(serial,encoding='utf-8')
                report['serial_source']='guest_RAM_ring'
                report['serial_tail']=serial[-5000:]
            context=guest.read(guest.base-512,512)
            (ROOT/'reports/ce3-first-cpu.bin').write_bytes(context)
            report['CPU']={**{'R'+str(i):hex(struct.unpack_from('<I',context,192+4*i)[0]) for i in range(16)},
                           **{name:hex(struct.unpack_from('<I',context,offset)[0])
                              for name,offset in (('VBR',316),('PR',320),('PC',328))}}
            framebuffer(guest,ROOT/'reports/ce3-first-desktop.png')
        if process.poll() is None and 'serial_source' not in report:
            result=subprocess.run(['python',str(ROOT/'tools/read_serial_console.py'),str(process.pid),
                    str(ROOT/'reports/ce3-serial.txt')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            report['serial_capture_exit']=result.returncode
            if result.returncode: report['serial_capture_error']=result.stdout.decode('utf-8','replace')[-1000:]
        (ROOT/'reports/ce3-boot.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2),flush=True)
    finally:
        if guest: guest.close()
        if process.poll() is None and not options.keep_running:
            process.terminate(); process.wait(timeout=10)
    if not report['boot_verified']: raise SystemExit(1)


if __name__=='__main__': main()
