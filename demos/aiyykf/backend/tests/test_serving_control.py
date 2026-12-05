import importlib.util
import json
from contextlib import nullcontext
from pathlib import Path
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

SPEC = importlib.util.spec_from_file_location('serving_control', Path(__file__).resolve().parents[2] / 'scripts/serving_control.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def arranged(monkeypatch):
    states = {name: {'State': {'Status': 'exited'}} for name in module.SERVICES}
    monkeypatch.setattr(module, 'configuration', lambda: {})
    monkeypatch.setattr(module, 'containers', lambda _: states)
    monkeypatch.setattr(module, 'operation_lock', nullcontext)
    socket = MagicMock()
    monkeypatch.setattr(module.socket, 'socket', socket)
    calls = []
    monkeypatch.setattr(module, 'docker', lambda *args: calls.append(args))
    return calls, socket


def test_start_is_ordered_and_does_not_build_recreate_or_bootstrap(monkeypatch):
    calls, _ = arranged(monkeypatch)
    statuses = iter([{'state': 'stopped'}, {'state': 'ready'}])
    monkeypatch.setattr(module, 'inspect_status', lambda _: next(statuses))
    assert module.control('start')['state'] == 'ready'
    assert [c[-1] for c in calls] == ['qdrant', 'backend', 'frontend']
    assert all('start' in c and '--wait' in c and 'up' not in c for c in calls)


def test_conflict_stops_before_first_mutation(monkeypatch):
    calls, socket = arranged(monkeypatch)
    monkeypatch.setattr(module, 'inspect_status', lambda _: {'state': 'stopped'})
    socket.return_value.__enter__.return_value.bind.side_effect = OSError('busy')
    with pytest.raises(RuntimeError, match='occupied'):
        module.control('start')
    assert calls == []


def test_service_failure_does_not_start_frontend(monkeypatch):
    calls, _ = arranged(monkeypatch)
    monkeypatch.setattr(module, 'inspect_status', lambda _: {'state': 'stopped'})
    def fail(*args):
        calls.append(args)
        if args[-1] == 'backend':
            raise RuntimeError('backend failed')
    monkeypatch.setattr(module, 'docker', fail)
    with pytest.raises(RuntimeError):
        module.control('start')
    assert [c[-1] for c in calls] == ['qdrant', 'backend']


def test_stop_is_reverse_order_without_deleting_data(monkeypatch):
    calls, _ = arranged(monkeypatch)
    monkeypatch.setattr(module, 'inspect_status', lambda _: {'state': 'stopped'})
    assert module.control('stop')['state'] == 'stopped'
    assert [c[-1] for c in calls] == ['frontend', 'backend', 'qdrant']
    assert all('stop' in c and 'down' not in c for c in calls)


def test_ready_start_and_status_do_not_mutate(monkeypatch):
    calls, _ = arranged(monkeypatch)
    monkeypatch.setattr(module, 'inspect_status', lambda _: {'state': 'ready'})
    assert module.control('start')['state'] == module.control('status')['state'] == 'ready'
    assert calls == []


def test_configuration_accepts_versioned_serving_volume_names(monkeypatch):
    config = {'name': module.PROJECT, 'services': {}, 'volumes': {}}
    for name in module.SERVICES:
        external = f'aiyykf-serving-20261205-{name}-final'
        config['volumes'][name] = {'external': True, 'name': external}
        config['services'][name] = {
            'image': 'sha256:test',
            'container_name': f'{module.PROJECT}-{name}',
            'ports': [{'host_ip': '127.0.0.1', 'published': str(module.PORTS[name])}],
            'volumes': [{'source': name, 'target': '/' + name}],
        }
    monkeypatch.setattr(module, 'docker', lambda *args: json.dumps(config))
    assert module.configuration() == config


def test_foreign_project_or_volume_is_refused(monkeypatch):
    config = {'services': {n: {'image': 'sha256:test', 'volumes': []} for n in module.SERVICES}, 'volumes': {}}
    items = [{'Name': '/' + module.PROJECT + '-' + n, 'Image': 'sha256:test',
              'Config': {'Labels': {'com.docker.compose.project': 'unrelated', 'com.docker.compose.service': n}},
              'Mounts': []} for n in module.SERVICES]
    monkeypatch.setattr(module, 'docker', lambda *args: json.dumps(items))
    with pytest.raises(RuntimeError, match='identity'):
        module.containers(config)
    for item in items:
        item['Config']['Labels']['com.docker.compose.project'] = module.PROJECT
        item['Mounts'] = [{'Type': 'volume', 'Name': 'infra_backend_state'}]
    with pytest.raises(RuntimeError, match='volume'):
        module.containers(config)


def deployed_fixture():
    config = {'services': {}, 'volumes': {}}
    items = []
    for name in module.SERVICES:
        config['volumes'][name] = {'name': module.PROJECT + '-' + name}
        config['services'][name] = {
            'image': 'sha256:test',
            'volumes': [{'source': name, 'target': '/' + name}],
            'ports': [{'host_ip': '127.0.0.1', 'published': str(module.PORTS[name]), 'target': 80}],
        }
        items.append({'Name': '/' + module.PROJECT + '-' + name, 'Image': 'sha256:test',
            'Config': {'Labels': {'com.docker.compose.project': module.PROJECT, 'com.docker.compose.service': name}},
            'Mounts': [{'Type': 'volume', 'Name': module.PROJECT + '-' + name,
                        'Destination': '/' + name, 'RW': True}],
            'HostConfig': {'PortBindings': {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(module.PORTS[name])}]}}})
    return config, items


@pytest.mark.parametrize('problem', ['wrong_target', 'read_only', 'extra_bind', 'none'])
def test_container_mount_contract(monkeypatch, problem):
    config, items = deployed_fixture()
    if problem == 'wrong_target':
        items[1]['Mounts'][0]['Destination'] = '/unused'
    elif problem == 'read_only':
        items[1]['Mounts'][0]['RW'] = False
    elif problem == 'extra_bind':
        items[1]['Mounts'].append({'Type': 'bind', 'Source': '/other', 'Destination': '/app/var', 'RW': True})
    monkeypatch.setattr(module, 'docker', lambda *args: json.dumps(items))
    if problem == 'none':
        assert set(module.containers(config)) == set(module.SERVICES)
    else:
        with pytest.raises(RuntimeError, match='volume'):
            module.containers(config)


@pytest.mark.parametrize('problem', ['public_interface', 'wrong_port', 'extra_port'])
def test_actual_container_port_bindings_are_checked(monkeypatch, problem):
    config, items = deployed_fixture()
    bindings = items[1]['HostConfig']['PortBindings']
    if problem == 'public_interface':
        bindings['80/tcp'][0]['HostIp'] = '0.0.0.0'
    elif problem == 'wrong_port':
        bindings['80/tcp'][0]['HostPort'] = '9999'
    else:
        bindings['81/tcp'] = [{'HostIp': '127.0.0.1', 'HostPort': '9999'}]
    monkeypatch.setattr(module, 'docker', lambda *args: json.dumps(items))
    with pytest.raises(RuntimeError, match='port'):
        module.containers(config)


@pytest.mark.parametrize('state', ['paused', 'restarting', 'dead'])
def test_abnormal_container_states_are_not_reported_as_stopped(monkeypatch, state):
    states = {name: {'State': {'Status': state}} for name in module.SERVICES}
    monkeypatch.setattr(module, 'containers', lambda _: states)
    monkeypatch.setattr(module, 'http_health', lambda _: (None, {}))
    assert module.inspect_status({})['state'] == 'attention'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows desktop file lock')
def test_parallel_windows_operation_is_rejected_and_lock_is_released(monkeypatch, tmp_path):
    monkeypatch.setattr(module, 'BASE', tmp_path)
    child = f"""
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('control', {str(Path(module.__file__))!r})
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)
control.BASE = Path({str(tmp_path)!r})
with control.operation_lock():
    print('locked', flush=True)
    input()
"""
    holder = subprocess.Popen([sys.executable, '-c', child], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == 'locked'
        with pytest.raises(RuntimeError, match='Another'):
            with module.operation_lock():
                pytest.fail('Concurrent operation acquired the lock')
    finally:
        holder.communicate('\n', timeout=10)
    assert holder.returncode == 0
    with module.operation_lock():
        pass
