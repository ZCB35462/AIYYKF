"""Ordered control of the deployed local stack; no unrelated process termination."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser

BASE = Path(__file__).resolve().parents[1]
COMPOSE = BASE / 'infra/serving.local.yaml'
PROJECT = 'aiyykf-serving-20261130'
SERVICES = ('qdrant', 'backend', 'frontend')
PORTS = {'qdrant': 36333, 'backend': 8765, 'frontend': 5173}
URL = 'http://127.0.0.1:5173'


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, encoding='utf-8',
        errors='replace', timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('Docker command failed; check Docker Desktop and deployed containers.')
    return result.stdout


def configuration():
    config = json.loads(docker('compose', '-f', str(COMPOSE), 'config', '--format', 'json'))
    if config['name'] != PROJECT or set(config['services']) != set(SERVICES):
        raise RuntimeError('Unexpected serving project; no changes made.')
    for name in SERVICES:
        service = config['services'][name]
        ports = service.get('ports', [])
        if (service['container_name'] != f'{PROJECT}-{name}' or len(ports) != 1
                or ports[0]['host_ip'] != '127.0.0.1' or int(ports[0]['published']) != PORTS[name]):
            raise RuntimeError('Unexpected local service identity or port; no changes made.')
        for mount in service.get('volumes', []):
            volume = config['volumes'].get(mount['source'], {})
            if not volume.get('external') or not (
                volume['name'].startswith(PROJECT + '-')
                or volume['name'].startswith('aiyykf-serving-')
            ):
                raise RuntimeError('Unexpected data volume; no changes made.')
    return config


def containers(config):
    result = json.loads(docker('inspect', *(f'{PROJECT}-{name}' for name in SERVICES)))
    by_name = {item['Name'].lstrip('/'): item for item in result}
    ordered = {}
    for service in SERVICES:
        item = by_name[f'{PROJECT}-{service}']
        labels = item['Config'].get('Labels') or {}
        expected = config['services'][service]
        if (labels.get('com.docker.compose.project') != PROJECT
                or labels.get('com.docker.compose.service') != service
                or item['Image'] != expected['image']):
            raise RuntimeError('Container identity/image differs from the deployed specification.')
        actual = {(m['Type'], m.get('Name'), m.get('Destination'), m.get('RW')) for m in item['Mounts']}
        wanted = {('volume', config['volumes'][m['source']]['name'], m['target'], not m.get('read_only', False))
                  for m in expected.get('volumes', [])}
        if actual != wanted:
            raise RuntimeError('Container data volume differs from the deployed specification.')
        actual_ports = {(target, binding['HostIp'], binding['HostPort'])
                        for target, bindings in item['HostConfig'].get('PortBindings', {}).items()
                        for binding in (bindings or [])}
        wanted_ports = {(str(p['target']) + '/' + p.get('protocol', 'tcp'), p['host_ip'], str(p['published']))
                        for p in expected.get('ports', [])}
        if actual_ports != wanted_ports:
            raise RuntimeError('Container port bindings differ from the deployed specification.')
        ordered[service] = item
    return ordered


def http_health(path):
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL + path, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except (OSError, ValueError):
        return None, {}


def inspect_status(config):
    states = containers(config)
    live, _ = http_health('/health/live')
    ready, _ = http_health('/health/ready')
    healthy = all(x['State']['Status'] == 'running' and
                  x['State'].get('Health', {}).get('Status') == 'healthy' for x in states.values())
    return {'state': 'ready' if healthy and live == ready == 200 else 'stopped' if
        all(x['State']['Status'] in {'created', 'exited'} for x in states.values()) else 'attention',
        'url': URL, 'live_http': live, 'ready_http': ready,
        'services': {name: {'state': item['State']['Status'],
            'health': item['State'].get('Health', {}).get('Status')} for name, item in states.items()}}


@contextmanager
def operation_lock():
    path = BASE / 'var/serving-control.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if sys.platform == 'win32':
            import msvcrt
            try:
                handle.seek(0)
                if not handle.read(1):
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('Another start/stop operation is running.') from exc
        try:
            yield
        finally:
            if sys.platform == 'win32':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def control(action):
    if action not in {'start', 'stop', 'status'}:
        raise ValueError('Unknown service action.')
    config = configuration()
    if action == 'status':
        return inspect_status(config)
    with operation_lock():
        states = containers(config)
        if action == 'start':
            status = inspect_status(config)
            if status['state'] == 'ready':
                return status
            for name, item in states.items():
                if item['State']['Status'] != 'running':
                    with socket.socket() as probe:
                        try:
                            probe.bind(('127.0.0.1', PORTS[name]))
                        except OSError as exc:
                            raise RuntimeError(f'Port {PORTS[name]} is occupied; no process was stopped.') from exc
            for name in SERVICES:
                docker('compose', '-f', str(COMPOSE), 'start', '--wait', '--wait-timeout', '120', name)
            status = inspect_status(config)
            if status['state'] != 'ready':
                raise RuntimeError('Services started but readiness failed; no model request was sent.')
            return status
        for name in reversed(SERVICES):
            docker('compose', '-f', str(COMPOSE), 'stop', name)
        status = inspect_status(config)
        if status['state'] != 'stopped':
            raise RuntimeError('Some deployed containers did not stop.')
        return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    try:
        result = control(args.action)
        if args.action == 'start' and not args.no_browser:
            webbrowser.open(URL)
        print(json.dumps(result))
        return 0
    except Exception as exc:
        print(json.dumps({'state': 'error', 'message': str(exc)}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
