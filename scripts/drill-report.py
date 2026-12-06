#!/usr/bin/env python3
"""Push a recovery drill's result to the Pushgateway (ADR-037)."""
import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
KINDS = ('control-plane', 'rebuild', 'upgrade')
PHASE = re.compile(r'[a-z][a-z0-9-]*')
FORWARDING = re.compile(r'Forwarding from 127\.0\.0\.1:(\d+) ')


def parse_phase(text):
    name, sep, seconds = text.partition('=')
    if not sep or not PHASE.fullmatch(name):
        raise argparse.ArgumentTypeError(f'expected name=seconds, got {text!r}')
    try:
        value = float(seconds)
    except ValueError:
        raise argparse.ArgumentTypeError(f'expected name=seconds, got {text!r}') from None
    if value < 0:
        raise argparse.ArgumentTypeError(f'negative duration in {text!r}')
    return name, value


def metrics(started, finished, passed, phases):
    lines = [
        f'recovery_drill_last_attempt_timestamp_seconds {finished:.0f}',
        f'recovery_drill_duration_seconds {finished - started:.0f}',
    ]
    lines += [f'recovery_drill_phase_duration_seconds{{phase="{name}"}} {seconds:.0f}' for name, seconds in phases]
    if passed:
        lines.append(f'recovery_drill_last_success_timestamp_seconds {finished:.0f}')
    return '\n'.join(lines) + '\n'


# POST replaces only the metrics it sends, so a failed drill keeps the last success.
def push(url, drill, body):
    request = urllib.request.Request(f'{url}/metrics/job/recovery_drill/drill/{drill}',
                                     data=body.encode(), method='POST')
    with urllib.request.urlopen(request, timeout=30):
        pass


def forward():
    process = subprocess.Popen(
        ['kubectl', '--kubeconfig', str(ROOT / 'kubeconfig'), '-n', 'monitoring', 'port-forward',
         'svc/pushgateway-prometheus-pushgateway', ':9091'],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = process.stdout.readline()
    match = FORWARDING.match(line)
    if not match:
        process.kill()
        process.wait()
        raise RuntimeError('port-forward failed: ' + line.strip())
    return process, f'http://127.0.0.1:{match.group(1)}'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('drill', choices=KINDS)
    result = parser.add_mutually_exclusive_group(required=True)
    result.add_argument('--passed', action='store_true')
    result.add_argument('--failed', action='store_true')
    parser.add_argument('--started', type=datetime.fromisoformat, required=True, help='ISO 8601 time')
    parser.add_argument('--finished', type=datetime.fromisoformat, required=True, help='ISO 8601 time')
    parser.add_argument('--phase', type=parse_phase, action='append', default=[], metavar='NAME=SECONDS')
    parser.add_argument('--pushgateway', help='Pushgateway URL; default: a port-forward with the homelab kubeconfig')
    args = parser.parse_args(argv)
    started, finished = args.started.timestamp(), args.finished.timestamp()
    if finished <= started:
        parser.error('--finished must be after --started')
    names = [name for name, _ in args.phase]
    if len(names) != len(set(names)):
        parser.error('each phase may be given once')
    body = metrics(started, finished, args.passed, args.phase)
    if args.pushgateway:
        push(args.pushgateway, args.drill, body)
    else:
        process, url = forward()
        try:
            push(url, args.drill, body)
        finally:
            process.terminate()
            process.wait()
    print(body, end='')


if __name__ == '__main__':
    main()
