"""Build from a committed Git archive and write a provenance manifest, without deploying."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[3]


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True).stdout


def prepare(ref: str, output: Path):
    commit = git('rev-parse', '--verify', ref + '^{commit}').decode().strip()
    archive = git('archive', '--format=tar', commit, 'demos/aiyykf')
    output = output.resolve()
    if not output.is_relative_to(ROOT / 'var'):
        raise ValueError('Release outputs must be inside this repository var directory')
    output.mkdir(parents=True, exist_ok=False)
    context = output / 'context'
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            path = Path(member.name)
            if member.isdir() and path == Path('demos'):
                continue
            if path.is_absolute() or '..' in path.parts or not path.is_relative_to('demos/aiyykf') or member.issym() or member.islnk():
                raise ValueError('Unexpected release archive path or link')
            if any(p in {'var', 'node_modules', '.venv'} or (p.startswith('.env') and p != '.env.example') for p in path.parts) or path.suffix in {'.sqlite', '.sqlite3', '.db', '.pem', '.key'}:
                raise ValueError('Private runtime material cannot enter a release archive')
        tar.extractall(context, filter='data')
    demo = context / 'demos/aiyykf'
    hashes = {str(p.relative_to(demo)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in demo.rglob('*') if p.is_file()}
    return {'commit': commit, 'context': str(demo), 'files': hashes,
            'archive_sha256': hashlib.sha256(archive).hexdigest(), 'deployed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ref', default='HEAD')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    report = prepare(args.ref, args.output)
    output = args.output.resolve()
    (output / 'source-manifest.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    if not args.prepare_only:
        images = {}
        for service in ['backend', 'frontend']:
            tag = 'aiyykf-' + service + ':git-' + report['commit'][:12]
            context = Path(report['context'])
            if service == 'frontend':
                context /= 'frontend'
            dockerfile = Path(report['context']) / service / 'Dockerfile'
            with (output / (service + '-build.log')).open('x', encoding='utf-8') as log:
                result = subprocess.run(['docker', 'build', '--pull=false', '--build-arg',
                    'GIT_REVISION=' + report['commit'], '-f', str(dockerfile), '-t', tag, str(context)],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                raise RuntimeError(service + ' build failed; inspect the output build log')
            info = json.loads(subprocess.run(['docker', 'image', 'inspect', tag], capture_output=True, check=True).stdout)[0]
            if info['Config']['Labels'].get('org.opencontainers.image.revision') != report['commit']:
                raise RuntimeError('Image revision does not match the frozen source')
            images[service] = {'tag': tag, 'image': info['Id']}
        report['images'] = images
        (output / 'release-manifest.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'files'}))


if __name__ == '__main__':
    main()
