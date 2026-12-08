"""Package the validated Pocket PC 2000 image and independent Windows helpers."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/ppc2000/host'
OUT = ROOT / 'run/DREAMCAST_PPC2000_TEST'
BASE = ROOT / 'run/DREAMCAST_CE212_RUN_FIXED/flycast'
COMPILER = Path(r'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe')
DIRECTORIES = ('SavePath', 'SavestatePath', 'VMUPath', 'MappingsPath', 'BiosPath', 'data')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_helpers():
    BUILD.mkdir(parents=True, exist_ok=True)
    for name in ('Launcher', 'MouseBridge', 'ProcessTools'):
        source = (ROOT / 'tools' / (name + '.cs')).read_text(encoding='utf-8-sig')
        source = source.replace('CE212', 'PPC2000')
        if name == 'Launcher':
            source = source.replace('start.WindowStyle = ProcessWindowStyle.Minimized;',
                                    'start.WindowStyle = ProcessWindowStyle.Hidden;')
        if name == 'MouseBridge':
            source = source.replace('DateTime.UtcNow.AddSeconds(35)', 'DateTime.UtcNow.AddSeconds(90)')
        (BUILD / (name + '.cs')).write_text(source, encoding='utf-8')
    for name, source, platform in (('START_PPC2000', 'Launcher', 'anycpu'),
                                   ('MOUSE_PPC2000', 'MouseBridge', 'x64')):
        args = [str(COMPILER), '/nologo', '/target:winexe', '/platform:' + platform,
                '/optimize+', '/out:' + str(BUILD / (name + '.exe'))]
        if source == 'MouseBridge':
            args.append('/r:System.Windows.Forms.dll')
            args.append('/r:System.Drawing.dll')
        args += [str(BUILD / (source + '.cs')), str(BUILD / 'ProcessTools.cs')]
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        (BUILD / (name + '.build.log')).write_bytes(result.stdout)
        if result.returncode:
            raise RuntimeError(result.stdout.decode('utf-8', errors='replace'))


def archive():
    manifest = json.loads((OUT / 'manifest.json').read_text(encoding='utf-8'))
    for name, entry in manifest.items():
        target = (OUT / name).resolve()
        target.relative_to(OUT.resolve())
        if digest(target) != entry['sha256']:
            raise RuntimeError('Package file changed: ' + name)
    destination = OUT.with_suffix('.zip')
    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name in manifest:
            bundle.write(OUT / name, OUT.name + '/' + name)
        bundle.write(OUT / 'manifest.json', OUT.name + '/manifest.json')
        for name in DIRECTORIES:
            bundle.writestr(OUT.name + '/flycast/' + name + '/', b'')
    with zipfile.ZipFile(destination) as bundle:
        if bundle.testzip() is not None:
            raise RuntimeError('Archive integrity check failed')
        for name, entry in manifest.items():
            if hashlib.sha256(bundle.read(OUT.name + '/' + name)).hexdigest() != entry['sha256']:
                raise RuntimeError('Archive content differs: ' + name)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive-only', action='store_true')
    args = parser.parse_args()
    OUT.resolve().relative_to((ROOT / 'run').resolve())
    if args.archive_only:
        print('ZIP:', archive())
        return
    nk = ROOT / 'build/ppc2000/image/nk.bin'
    verification = json.loads((ROOT / 'reports/ppc2000-validation.json').read_text(encoding='utf-8'))
    image = json.loads((ROOT / 'reports/ppc2000-image-build.json').read_text(encoding='utf-8'))
    image_sha = digest(nk)
    required = ('boot_verified', 'original_today_cold_boot', 'mouse_after_menu_query',
                'calculator_arithmetic_verified', 'Flycast_output_capture_verified')
    if (verification['NK_sha256'] != image_sha or image['image']['sha256'] != image_sha
            or verification['RAM_bytes'] != 32 * 1024 * 1024
            or not all(verification.get(key) for key in required)):
        raise RuntimeError('The current Pocket PC image has not passed its runtime checks')
    compile_helpers()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'disc').mkdir(exist_ok=True)
    profile = OUT / 'flycast'
    profile.mkdir(exist_ok=True)
    for name in DIRECTORIES:
        (profile / name).mkdir(exist_ok=True)
    files = []
    for source in sorted((ROOT / 'build/ppc2000/disc').iterdir()):
        if source.is_file() and source.suffix.lower() in ('.gdi', '.bin', '.raw'):
            target = OUT / 'disc' / source.name
            shutil.copy2(source, target)
            files.append(target)
    for source, target in ((nk, OUT / 'NK.bin'), (BASE / 'flycast.exe', profile / 'flycast.exe'),
                           (ROOT / 'docs/PPC2000_TEST_README.txt', OUT / 'README.txt')):
        shutil.copy2(source, target)
        files.append(target)
    for name in ('START_PPC2000.exe', 'MOUSE_PPC2000.exe'):
        target = OUT / name
        shutil.copy2(BUILD / name, target)
        files.append(target)
    config = (BASE / 'emu.cfg.template').read_text(encoding='utf-8')
    config = config.replace('Dreamcast.RamMod32MB = no', 'Dreamcast.RamMod32MB = yes')
    if 'Dreamcast.RamMod32MB = yes' not in config:
        raise RuntimeError('Flycast RAM configuration is missing')
    config_path = profile / 'emu.cfg.template'
    config_path.write_text(config, encoding='utf-8')
    files.append(config_path)
    verification['launcher_sha256'] = digest(OUT / 'START_PPC2000.exe')
    verification['mouse_helper_sha256'] = digest(OUT / 'MOUSE_PPC2000.exe')
    (OUT / 'build-info.json').write_text(json.dumps(verification, indent=2) + '\n', encoding='utf-8')
    files.append(OUT / 'build-info.json')
    manifest = {path.relative_to(OUT).as_posix(): {'bytes': path.stat().st_size, 'sha256': digest(path)}
                for path in files}
    (OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    image['boot_verified'] = True
    image['runtime_verification'] = verification
    (ROOT / 'reports/ppc2000-image-build.json').write_text(json.dumps(image, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'folder': str(OUT), 'ZIP': str(archive()),
                      'NK_bytes': nk.stat().st_size, 'NK_sha256': image_sha}))


if __name__ == '__main__':
    main()
