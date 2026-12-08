"""Package the boot-verified CE 3.0 image and independent, minimized PC launchers."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/ce3/host'
OUT = ROOT / 'run/DREAMCAST_CE3_TEST'
BASE = ROOT / 'run/DREAMCAST_CE212_RUN_FIXED/flycast'
COMPILER = Path(r'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe')
DIRECTORIES = ('SavePath', 'SavestatePath', 'VMUPath', 'MappingsPath', 'BiosPath', 'data')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_helpers():
    BUILD.mkdir(parents=True, exist_ok=True)
    for name in ('Launcher', 'MouseBridge', 'ProcessTools'):
        source = (ROOT / 'tools' / (name + '.cs')).read_text(encoding='utf-8-sig')
        if name == 'Launcher':
            # Keep the window hidden until ShowWindow(SW_SHOWMINNOACTIVE),
            # so the initial minimized launch cannot activate it over a game.
            source = source.replace('start.WindowStyle = ProcessWindowStyle.Minimized;',
                                    'start.WindowStyle = ProcessWindowStyle.Hidden;')
        (BUILD / (name + '.cs')).write_text(source.replace('CE212', 'CE3'), encoding='utf-8')
    for name, source, platform in (('START_CE3', 'Launcher', 'anycpu'), ('MOUSE_CE3', 'MouseBridge', 'x64')):
        args = [str(COMPILER), '/nologo', '/target:winexe', '/platform:' + platform,
                '/optimize+', '/out:' + str(BUILD / (name + '.exe'))]
        if source == 'MouseBridge':
            args.append('/r:System.Windows.Forms.dll')
        args += [str(BUILD / (source + '.cs')), str(BUILD / 'ProcessTools.cs')]
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        (BUILD / (name + '.build.log')).write_bytes(result.stdout)
        if result.returncode:
            raise RuntimeError(result.stdout.decode('utf-8', errors='replace'))


def archive():
    manifest = json.loads((OUT / 'manifest.json').read_text(encoding='utf-8'))
    for name, entry in manifest.items():
        if digest(OUT / name) != entry['sha256']:
            raise RuntimeError('Package file changed: ' + name)
    with zipfile.ZipFile(OUT.with_suffix('.zip'), 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name in manifest:
            bundle.write(OUT / name, OUT.name + '/' + name)
        bundle.write(OUT / 'manifest.json', OUT.name + '/manifest.json')
        for name in DIRECTORIES:
            bundle.writestr(OUT.name + '/flycast/' + name + '/', b'')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    options = parser.parse_args()
    OUT.resolve().relative_to((ROOT / 'run').resolve())
    if options.archive_only:
        archive()
        print('ZIP:', OUT.with_suffix('.zip'))
        return
    nk = ROOT / 'build/ce3/image/nk.bin'
    boot = json.loads((ROOT / 'reports/ce3-boot.json').read_text())
    video = json.loads((ROOT / 'reports/ce3-video.json').read_text())
    image = json.loads((ROOT / 'reports/ce3-image-build.json').read_text())
    image_sha = digest(nk)
    if not boot['boot_verified'] or boot['NK_sha256'] != image_sha or image['image']['sha256'] != image_sha:
        raise RuntimeError('The current image has not passed the CE 3.0 boot probe')
    if video['pid'] != boot['pid'] or video['shift_x_pixels'] != 0 or video['shift_y_pixels'] != 0:
        raise RuntimeError('The booted image has not passed VGA alignment verification')
    if not video.get('framebuffer_enabled') or video.get('video_blanked', True):
        raise RuntimeError('The booted image has not enabled its framebuffer and video output')
    compile_helpers()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'disc').mkdir(exist_ok=True)
    profile = OUT / 'flycast'; profile.mkdir(exist_ok=True)
    for name in DIRECTORIES:
        (profile / name).mkdir(exist_ok=True)
    files = []
    for source in sorted((ROOT / 'build/ce3/disc').iterdir()):
        if source.is_file() and source.suffix.lower() in ('.gdi', '.bin', '.raw'):
            target = OUT / 'disc' / source.name
            shutil.copy2(source, target); files.append(target)
    for source, target in ((nk, OUT / 'NK.bin'), (BASE / 'flycast.exe', profile / 'flycast.exe'),
                           (ROOT / 'docs/CE3_TEST_README.txt', OUT / 'README.txt')):
        shutil.copy2(source, target); files.append(target)
    for name in ('START_CE3.exe', 'MOUSE_CE3.exe'):
        target = OUT / name
        shutil.copy2(BUILD / name, target); files.append(target)
    config = (BASE / 'emu.cfg.template').read_text(encoding='utf-8')
    config = config.replace('Dreamcast.RamMod32MB = no', 'Dreamcast.RamMod32MB = yes')
    (profile / 'emu.cfg.template').write_text(config, encoding='utf-8')
    files.append(profile / 'emu.cfg.template')
    verification = {'image_sha256': image_sha, 'CE_version': '3.0', 'CE_build': 126,
                    'RAM_MB': 32, 'boot_verified': True, 'VGA': video,
                    'free_RAM_bytes_after_boot': boot['desktop']['free_RAM_bytes'],
                    'Pocket_PC_2000_shell_included': False,
                    'boot_report': str(ROOT / 'reports/ce3-boot.json')}
    (OUT / 'build-info.json').write_text(json.dumps(verification, indent=2) + '\n', encoding='utf-8')
    files.append(OUT / 'build-info.json')
    manifest = {path.relative_to(OUT).as_posix(): {'bytes': path.stat().st_size, 'sha256': digest(path)}
                for path in files}
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    # Bind runtime results to the exact module/image hashes rather than a previous build.
    image['boot_verified'] = True
    image['runtime_verification'] = verification
    (ROOT / 'reports/ce3-image-build.json').write_text(json.dumps(image, indent=2) + '\n', encoding='utf-8')
    for name, entry in image['modules'].items():
        report_path = ROOT / 'reports' / ('ce3-' + Path(name).stem + '-build.json')
        if report_path.is_file():
            report = json.loads(report_path.read_text())
            if report['sha256'] == entry['sha256']:
                report['boot_verified'] = True
                report['runtime_image_sha256'] = image_sha
                report['runtime_report'] = str(ROOT / 'reports/ce3-boot.json')
                report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    archive()
    print(json.dumps({'folder': str(OUT), 'ZIP': str(OUT.with_suffix('.zip')),
                      'NK_bytes': nk.stat().st_size, 'NK_sha256': image_sha}))


if __name__ == '__main__':
    main()
