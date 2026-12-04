"""Operational tooling must isolate state and consume committed source only."""
import importlib.util
import io
from pathlib import Path
import socket
import subprocess
import sys
import tarfile

import pytest


def tool(name):
    path = Path(__file__).resolve().parents[2] / 'scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_browser_environment_and_fixtures_are_independent_of_user_configuration(tmp_path, monkeypatch):
    module = tool('run_workspace_browser_tests')
    monkeypatch.setenv('AIYYKF_MODEL_API_KEY', 'private-test-value')
    monkeypatch.setenv('AIYYKF_ROOT', 'existing-state')
    env = module.test_environment(tmp_path, 18001, 18002, True)
    assert env['AIYYKF_MODEL_API_KEY'] == '' and 'AIYYKF_ROOT' not in env
    assert env['AIYYKF_QDRANT_PORT'] == '1' and env['AIYYKF_PREVIEW_EMPTY'] == '1'
    from aiyykf.data.imports import import_package
    module.write_fixtures(tmp_path / 'fixtures')
    good = import_package((tmp_path / 'fixtures/valid.zip').read_bytes(), tmp_path / 'good')
    assert good['cash']['net_cent'] == 8800
    assert not import_package((tmp_path / 'fixtures/invalid.zip').read_bytes(), tmp_path / 'bad')['ok']


def test_busy_port_refuses_before_output_or_process_creation(tmp_path, monkeypatch):
    module = tool('run_workspace_browser_tests')
    def forbidden(*a, **k):
        pytest.fail('Must not launch anything while another service owns the port')
    monkeypatch.setattr(module.subprocess, 'Popen', forbidden)
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen()
        port = server.getsockname()[1]
        with pytest.raises(OSError):
            module.run(tmp_path / 'output', port, port + 1)
    assert not (tmp_path / 'output').exists()


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX TIME_WAIT socket reuse')
def test_closed_preview_port_is_reusable_but_an_active_listener_is_not(tmp_path, monkeypatch):
    module = tool('run_workspace_browser_tests')
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        port = server.getsockname()[1]
        server.listen()
        with socket.socket() as client:
            client.connect(('127.0.0.1', port))
            peer, _ = server.accept()
            peer.close()
            assert client.recv(1) == b''
    monkeypatch.setattr(module.shutil, 'which', lambda _: '/test/node')
    def reached(*args, **kwargs):
        raise RuntimeError('launch reached')
    monkeypatch.setattr(module.subprocess, 'Popen', reached)
    with pytest.raises(RuntimeError, match='launch reached'):
        module.run(tmp_path / 'reused-port', port, 0)


def test_release_uses_git_commit_not_dirty_checkout_and_will_not_overwrite_output(tmp_path, monkeypatch):
    module = tool('build_release')
    repo = tmp_path / 'repo'
    repo.mkdir()
    def git(*args):
        return subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True).stdout
    git('init')
    file = repo / 'demos/aiyykf/backend/src/example.py'
    file.parent.mkdir(parents=True)
    file.write_text('committed = True\n')
    git('add', '.')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', 'initial')
    commit = git('rev-parse', 'HEAD').decode().strip()
    file.write_text('private_uncommitted = True\n')
    monkeypatch.setattr(module, 'ROOT', repo)
    report = module.prepare('HEAD', repo / 'var/release')
    assert report['commit'] == commit
    assert (Path(report['context']) / 'backend/src/example.py').read_text() == 'committed = True\n'
    with pytest.raises(FileExistsError):
        module.prepare('HEAD', repo / 'var/release')
    with pytest.raises(ValueError, match='var directory'):
        module.prepare('HEAD', tmp_path / 'outside')


def test_release_refuses_committed_runtime_databases(tmp_path, monkeypatch):
    module = tool('build_release')
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as tar:
        info = tarfile.TarInfo('demos/aiyykf/var/app_state.sqlite')
        info.size = 6
        tar.addfile(info, io.BytesIO(b'secret'))
    monkeypatch.setattr(module, 'git', lambda *a: b'c' * 40 if a[0] == 'rev-parse' else data.getvalue())
    with pytest.raises(ValueError, match='Private runtime'):
        module.prepare('HEAD', tmp_path / 'var/bad')
