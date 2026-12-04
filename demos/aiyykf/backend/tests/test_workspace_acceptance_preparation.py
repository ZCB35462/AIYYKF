import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/prepare_workspace_acceptance.py'


def test_zero_cost_audit_validates_gold_and_rejects_negative_gold(tmp_path):
    output = tmp_path / 'audit.json'
    run = subprocess.run([sys.executable, str(SCRIPT), '--self-check', '--output', str(output)],
                         capture_output=True, timeout=60)
    assert run.returncode == 0, run.stderr.decode(errors='replace')
    report = json.loads(output.read_text(encoding='utf-8'))
    assert report['ok'] and not report['errors']
    assert report['model_calls'] == report['embedding_calls'] == report['spend'] == 0
    assert report['oracle_negative_checks'] == 2
    assert report['real_quality_status'] == 'NOT_RUN'
    assert sum(report['counts'].values()) == 24
    assert len(report['source_hashes']) == 9
    assert sum(c['evidence'] == 'independent_raw_event_sql' for c in report['checks']) == 8
    assert sum(c['evidence'] == 'source_anchor_check' for c in report['checks']) == 6


def test_audit_never_overwrites_an_existing_report(tmp_path):
    output = tmp_path / 'existing.json'
    output.write_text('original-report', encoding='utf-8')
    run = subprocess.run([sys.executable, str(SCRIPT), '--output', str(output)],
                         capture_output=True, timeout=60)
    assert run.returncode != 0
    assert output.read_text(encoding='utf-8') == 'original-report'
