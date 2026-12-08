"""Rebuild both PC helpers and package the working CE2.12 disc unchanged."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/launcher-fix'
BASE = ROOT / 'run/DREAMCAST_CE212_RUN'
OUT = ROOT / 'run/DREAMCAST_CE212_RUN_FIXED'
COMPILER = Path(r'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe')


def compile_helpers():
    BUILD.mkdir(parents=True, exist_ok=True)
    for name, source, platform in [('START_CE212', 'Launcher', 'anycpu'), ('MOUSE_CE212', 'MouseBridge', 'x64')]:
        args = [str(COMPILER), '/nologo', '/target:winexe', '/platform:' + platform,
                '/optimize+', '/out:' + str(BUILD / (name + '.exe'))]
        if source == 'MouseBridge': args.append('/r:System.Windows.Forms.dll')
        args += [str(ROOT / 'tools' / (source + '.cs')), str(ROOT / 'tools/ProcessTools.cs')]
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=0x08000000 | 0x4000)
        (BUILD / (name + '.build.log')).write_bytes(result.stdout)
        if result.returncode:
            print(result.stdout.decode('utf-8', errors='replace'))
            raise RuntimeError('Host helper compilation failed')
        print('Built:', name + '.exe', flush=True)


def package():
    OUT.resolve().relative_to((ROOT / 'run').resolve())
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((BASE / 'manifest.json').read_text())
    preserved = []
    for name in manifest:
        if name == 'NK.bin' or name.startswith('disc/') or name in ('flycast/flycast.exe', 'flycast/emu.cfg.template'):
            source = BASE / name
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            if digest != manifest[name]['sha256']: raise ValueError('Baseline package changed: ' + name)
            target = OUT / name; target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target); preserved.append(name)
    for name in ['START_CE212.exe', 'MOUSE_CE212.exe']:
        shutil.copy2(BUILD / name, OUT / name)
    for name in ['SavePath', 'SavestatePath', 'VMUPath', 'MappingsPath', 'BiosPath', 'data']:
        (OUT / 'flycast' / name).mkdir(exist_ok=True)
    instructions = (ROOT / 'docs/TEST_README.txt').read_text(encoding='utf-8-sig')
    instructions = instructions.replace(
        'Мышь Windows обслуживает MOUSE_CE212.exe; START_CE212.exe запускает его автоматически.',
        'Мышь Windows обслуживает MOUSE_CE212.exe; START_CE212.exe запускает его автоматически.\n'
        'MOUSE_CE212.exe также можно запускать двойным щелчком: он сам подключается\n'
        'к Flycast из этой папки, а при необходимости запускает START_CE212.exe.\n'
        'Повторный запуск помощника не создаёт вторую обработку мыши.')
    instructions += '\nИСПРАВЛЕНИЕ ЗАПУСКА МЫШИ\n' \
        'Убрано чтение Process.MainModule. Путь процесса проверяется через\n' \
        'QueryFullProcessImageNameW с минимальными правами. Старые PID-файлы\n' \
        'не вызывают исключение и не приводят к завершению посторонних процессов.\n' \
        'Ошибка отсутствующего PID при обычном запуске MOUSE_CE212.exe устранена.\n'
    (OUT / 'README.txt').write_text(instructions, encoding='utf-8-sig')
    current = {}
    for path in sorted(OUT.rglob('*')):
        if path.is_file() and path.name not in ('manifest.json', 'fix-info.json'):
            name = path.relative_to(OUT).as_posix()
            # Keep runtime logs, stale PIDs and per-user saves out of the archive.
            if name not in preserved + ['START_CE212.exe', 'MOUSE_CE212.exe', 'README.txt']: continue
            current[name] = {'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    (OUT / 'manifest.json').write_text(json.dumps(current, indent=2), encoding='utf-8')
    report = {'fix': 'cross-bitness process identity and no-argument mouse startup',
              'source_package': str(BASE), 'output_package': str(OUT), 'preserved_files': preserved,
              'native_process_query': 'QueryFullProcessImageNameW / PROCESS_QUERY_LIMITED_INFORMATION',
              'stale_pid_behavior': 'ignore without killing', 'no_pid_behavior': 'find local Flycast or start local launcher',
              'singleton': 'named mutex per profile and target PID', 'emulator_started_for_validation': False}
    (OUT / 'fix-info.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    archive = OUT.with_suffix('.zip')
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name in current: bundle.write(OUT / name, OUT.name + '/' + name)
        for name in ('manifest.json', 'fix-info.json'): bundle.write(OUT / name, OUT.name + '/' + name)
        for name in ['SavePath', 'SavestatePath', 'VMUPath', 'MappingsPath', 'BiosPath', 'data']:
            bundle.writestr(OUT.name + '/flycast/' + name + '/', b'')
    print('Fixed folder:', OUT)
    print('ZIP:', archive)


if __name__ == '__main__':
    compile_helpers()
    package()
