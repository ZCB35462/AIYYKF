"""Offline workspace workflows with disposable state, fixtures and reports."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile

BASE = Path(__file__).resolve().parents[1]
FRONT = BASE / 'frontend'


def test_environment(output: Path, api_port: int, ui_port: int, empty: bool):
    env = {k: v for k, v in os.environ.items() if not k.startswith('AIYYKF_')}
    env.update({'PYTHONPATH': str(BASE / 'backend/src') + os.pathsep + str(BASE / 'scripts'),
        'AIYYKF_PREVIEW_ROOT': str(output / 'state'), 'AIYYKF_PREVIEW_EMPTY': '1' if empty else '0',
        'AIYYKF_MODEL_API_KEY': '', 'AIYYKF_EMBEDDING_PROVIDER': 'hash',
        'AIYYKF_QDRANT_HOST': '127.0.0.1', 'AIYYKF_QDRANT_PORT': '1', 'AIYYKF_CORPUS_PACK': 'reviewed-corpus',
        'AIYYKF_DEV_API_TARGET': f'http://127.0.0.1:{api_port}', 'AIYYKF_E2E_BASE_URL': f'http://127.0.0.1:{ui_port}',
        'AIYYKF_E2E_FIXTURE_DIR': str(output / 'fixtures'), 'AIYYKF_E2E_ARTIFACT_DIR': str(output / 'screenshots'),
        'PLAYWRIGHT_JUNIT_OUTPUT_FILE': str(output / 'junit.xml'), 'PLAYWRIGHT_HTML_OUTPUT_DIR': str(output / 'html'),
        'PLAYWRIGHT_HTML_OPEN': 'never'})
    return env


def write_fixtures(output: Path):
    files = {
        'dim_region.csv': 'region_code,region_name\nCN-EAST,East\n',
        'dim_branch.csv': 'branch_code,branch_name,region_code\nb,Branch,CN-EAST\n',
        'dim_store.csv': 'store_code,store_name,branch_code\ns,Store,b\n',
        'cash_events.csv': 'event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code\np,payment,10000,2026-02-01T16:30:00Z,o1,CN-EAST,online,b,s\nr,refund,1200,2026-02-03 09:00:00,o1,CN-EAST,online,b,s\n',
    }
    output.mkdir()
    for name in ('valid', 'invalid'):
        with zipfile.ZipFile(output / (name + '.zip'), 'w') as archive:
            for file, value in files.items():
                if name == 'invalid' and file == 'cash_events.csv':
                    value = 'wrong\n'
                archive.writestr(file, value.encode('utf-8-sig'))


def run(output: Path, api_port: int, ui_port: int, *, empty=False, suites=None):
    output = output.resolve()
    if api_port == ui_port:
        raise ValueError('API and browser ports must differ')
    for port in (api_port, ui_port):
        with socket.socket() as probe:
            if os.name != 'nt':
                # Permit closed servers in TIME_WAIT, never another active listener.
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('127.0.0.1', port))
    output.mkdir(parents=True, exist_ok=False)
    write_fixtures(output / 'fixtures')
    env = test_environment(output, api_port, ui_port, empty)
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required')
    processes, logs = [], []

    def start(command, name, cwd):
        handle = (output / name).open('x', encoding='utf-8')
        logs.append(handle)
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        processes.append(process)

    def wait(url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(120):
            if any(p.poll() is not None for p in processes):
                raise RuntimeError('Preview exited; inspect the output logs')
            try:
                with opener.open(url, timeout=2) as response:
                    if response.status == 200:
                        return
            except OSError:
                pass
            time.sleep(.25)
        raise RuntimeError('Preview startup timed out')

    try:
        start([sys.executable, '-m', 'uvicorn', 'refactor_c_preview:factory', '--factory', '--host', '127.0.0.1', '--port', str(api_port)], 'backend.log', BASE)
        wait(f'http://127.0.0.1:{api_port}/health/live')
        start([node, str(FRONT / 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1', '--port', str(ui_port), '--strictPort'], 'frontend.log', FRONT)
        wait(f'http://127.0.0.1:{ui_port}')
        selected = list(suites or (
            ['tests/first-install.spec.ts'] if empty else [
                'tests/refactor-c-workspace.spec.ts', 'tests/refactor-d-workspace.spec.ts',
                'tests/refactor-e-workspace.spec.ts', 'tests/refactor-f-boundary.spec.ts',
                'tests/question-boundaries.spec.ts',
            ]
        ))
        with (output / 'playwright.log').open('x', encoding='utf-8') as log:
            result = subprocess.run([node, str(FRONT / 'node_modules/@playwright/test/cli.js'), 'test', *selected,
                '--reporter=line,junit,html', '--output=' + str(output / 'results')], cwd=FRONT, env=env, stdout=log, stderr=subprocess.STDOUT)
        tree = ET.parse(output / 'junit.xml').getroot()
        suites_xml = [tree] if tree.tag == 'testsuite' else tree.findall('testsuite')
        counts = {key: sum(int(s.get(key, 0)) for s in suites_xml) for key in ['tests', 'failures', 'errors', 'skipped']}
        report = {'exit_code': result.returncode, **counts, 'state': str(output / 'state'), 'model': 'offline-test-double', 'paid_calls': 0}
        (output / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        if result.returncode or not counts['tests'] or any(counts[k] for k in ['failures', 'errors', 'skipped']):
            raise RuntimeError('Browser workflows failed; inspect playwright.log and html report')
        return report
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        for handle in logs:
            handle.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=BASE / 'var/browser-runs' / uuid.uuid4().hex)
    parser.add_argument('--api-port', type=int, default=18876)
    parser.add_argument('--ui-port', type=int, default=15199)
    parser.add_argument('--empty', action='store_true')
    parser.add_argument('--suite', action='append', default=[])
    args = parser.parse_args()
    print(json.dumps(run(
        args.output, args.api_port, args.ui_port, empty=args.empty, suites=args.suite
    )))


if __name__ == '__main__':
    main()
