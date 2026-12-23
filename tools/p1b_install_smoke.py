"""Exercise public CLI installation in a fresh application and virtual environment."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, default=ROOT / '.local/p1b-cli-final')
    args = parser.parse_args()
    target = args.directory.resolve()
    if target.exists():
        raise SystemExit('Choose a fresh target for an independent installation receipt')
    vendor = ROOT / 'examples/automation-studio/vendor'
    core = vendor / 'cmstack-0.2.2-py3-none-any.whl'
    bootstrap = ROOT / 'examples/automation-studio/.venv/Scripts/python.exe'
    report = ROOT / 'reports/p1b/independent-install-final.log'
    with report.open('w', encoding='utf-8') as log:
        def run(arguments, cwd=ROOT):
            log.write(json.dumps([str(value) for value in arguments]) + '\n')
            log.flush()
            subprocess.run(arguments, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, check=True)

        run([bootstrap, '-m', 'cmstack.cli', 'create', target, '--name', 'automation-studio',
             '--framework-wheel', core, '--cmvue-package', vendor / 'cmvue-ui-0.1.0.tgz',
             '--sdk-package', vendor / 'cmstack-sdk-0.1.0.tgz'])
        run([sys.executable, '-m', 'venv', target / '.venv'])
        python = target / '.venv/Scripts/python.exe'
        run([python, '-m', 'pip', 'install', str(core) + '[dev]'])
        run([python, '-m', 'pip', 'install', '--no-deps', '-e', '.'], target)
        for name in ['users', 'rbac', 'menus', 'configuration', 'dictionaries', 'audit', 'tasks', 'files', 'notify', 'ai']:
            run([python, '-m', 'cmstack.cli', 'install-module', vendor / f'cmstack_module_{name}-0.1.0-py3-none-any.whl'], target)
        run([python, '-m', 'cmstack.cli', 'doctor'], target)
        for name in ['notify', 'tasks', 'files', 'ai']:
            run([python, '-m', 'cmstack.cli', 'add-module', name, '--disable'], target)
        probe = '''
import json
import sys
from cmstack.project import assemble_project

assemble_project()
disabled = {"tasks", "files", "notify", "ai"}
modules = sorted(name for name in sys.modules if name.startswith("cmstack_official.")
                 and name.split(".")[1] in disabled)
print(json.dumps(modules))
'''
        result = subprocess.run([python, '-c', probe], cwd=target, stderr=log,
                                stdout=subprocess.PIPE, text=True, check=True)
        imported = json.loads(result.stdout)
        log.write(json.dumps({'imported_while_disabled': imported}) + '\n')
        if imported:
            raise RuntimeError(f'Disabled modules imported during assembly: {imported}')
        for name in ['tasks', 'files', 'notify', 'ai']:
            run([python, '-m', 'cmstack.cli', 'add-module', name, '--enable'], target)
        pnpm = 'pnpm.cmd' if os.name == 'nt' else 'pnpm'
        run([pnpm, 'install', '--no-frozen-lockfile'], target)
        run([python, '-m', 'cmstack.cli', 'contracts', '--sdk'], target)
        run([python, '-m', 'cmstack.cli', 'contracts', '--check', '--sdk'], target)
        run([pnpm, 'typecheck'], target)
        run([python, '-m', 'cmstack.cli', 'build'], target)
    (ROOT / 'reports/p1b/independent-install-final.json').write_text(json.dumps({
        'status': 'PASS', 'directory': str(target), 'fresh_environment': True,
        'cli_install_enable_disable': True,
        'disabled_modules_imported': bool(imported), 'imported_while_disabled': imported,
        'disabled_import_check': 'PASS',
        'contracts_sdk_typecheck_build': True,
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
