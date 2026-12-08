"""Headless regression checks for process discovery and direct mouse startup."""
from pathlib import Path
import json
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build/launcher-fix'
COMPILER = Path(r'C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe')


def invoke(args, log):
    result = subprocess.run([str(arg) for arg in args], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, creationflags=0x08000000 | 0x4000, timeout=30)
    log.write_bytes(result.stdout)
    if result.returncode:
        print(result.stdout.decode('utf-8', errors='replace'))
        raise RuntimeError('Host regression check failed: ' + str(log))
    return result.stdout.decode('utf-8', errors='replace')


def main():
    tests = ROOT / 'tools/tests'
    invoke([COMPILER, '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
        '/out:' + str(BUILD / 'HostProcessFixture.exe'), tests / 'HostProcessFixture.cs'], BUILD / 'fixture-build.log')
    invoke([COMPILER, '/nologo', '/target:exe', '/platform:x86', '/optimize+',
        '/out:' + str(BUILD / 'HostProcessChecks.exe'), tests / 'HostProcessChecks.cs', ROOT / 'tools/ProcessTools.cs'],
        BUILD / 'checks-build.log')
    output = invoke([BUILD / 'HostProcessChecks.exe', BUILD], BUILD / 'checks.log')
    print(output)
    (ROOT / 'reports/launcher-fix-checks.json').write_text(json.dumps({
        'passed': 'CHECKS_OK' in output, 'checks': output.splitlines(),
        'x86_checker_x64_fixtures': True, 'real_emulator_started': False,
        'windowless_fixture_only': True, 'mouse_input_injected': False,
        'log': str(BUILD / 'checks.log')}, indent=2), encoding='utf-8')


if __name__ == '__main__': main()
