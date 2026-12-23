"""Run the existing P1-B collectors sequentially in the isolated Ubuntu workspace."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--level', choices=['l1', 'l2'], default='l1')
    parser.add_argument('--functional', action='store_true')
    parser.add_argument('--start-at', help='Resume at an exact profile-topology name')
    args = parser.parse_args()
    root = Path.cwd()
    reports = root / 'reports/p1b'
    results = []
    commands = []
    if args.functional:
        commands.append(('functional', [sys.executable, 'tools/p1b_linux_functional.py']))
    topologies = ['disabled', 'enabled', 'worker_idle', 'worker_active'] if args.level == 'l1' else ['worker_active']
    for profile in ['lite', 'standard']:
        for topology in topologies:
            name = f'{args.level}-{profile}-{topology}'
            commands.append((name, [sys.executable, 'tools/bench/automation.py',
                '--application', str(root / 'automation-independent'), '--profile', profile,
                '--topology', topology, '--level', args.level, '--base-port', '58000',
                '--output', str(reports / (name + '.json'))]))
    if args.start_at:
        start = next(index for index, (name, _) in enumerate(commands) if name == args.start_at)
        commands = commands[start:]
    for name, command in commands:
        with (reports / (name + '.log')).open('w') as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        results.append({'name': name, 'exit_code': result.returncode})
        (reports / (args.level + '-queue.json')).write_text(json.dumps(results, indent=2) + '\n')
        print(json.dumps(results[-1]), flush=True)
        if result.returncode:
            raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
