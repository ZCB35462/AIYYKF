import hashlib
import sqlite3

import pytest

from aiyykf.data.generator import GeneratorConfig, generate


@pytest.fixture
def legacy(tmp_path):
    db = generate(GeneratorConfig(template_version="retail-demo-v1", seed=42, schema_version="v1"), tmp_path / "old").database_path
    with sqlite3.connect(db) as conn:
        conn.execute("DROP VIEW dm_cash")
        conn.execute("DROP VIEW dm_cash_daily")
        conn.execute("DROP VIEW dm_inventory")
        conn.execute("DROP VIEW dm_inventory_daily")
    return db


def test_candidate_preserves_source_and_amounts(legacy, tmp_path):
    from aiyykf.data.compatibility import prepare_candidate
    before = hashlib.sha256(legacy.read_bytes()).hexdigest()
    dest = tmp_path / "candidate.sqlite"
    report = prepare_candidate(legacy, dest)
    assert report.source_sha256 == before
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == before
    assert not report.validation_errors
    with sqlite3.connect(dest) as candidate, sqlite3.connect(legacy) as source:
        assert candidate.execute("SELECT SUM(amount_cent) FROM dm_cash").fetchone() == source.execute("SELECT SUM(amount_cent) FROM cash_events").fetchone()
        assert candidate.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0] == 4


def test_same_source_destination_rejected(legacy):
    from aiyykf.data.compatibility import prepare_candidate
    with pytest.raises(ValueError):
        prepare_candidate(legacy, legacy)


def test_existing_destination_never_overwritten(legacy, tmp_path):
    from aiyykf.data.compatibility import prepare_candidate
    dest = tmp_path / "existing.sqlite"
    dest.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        prepare_candidate(legacy, dest)
    assert dest.read_bytes() == b"original"


def test_missing_source_never_created(tmp_path):
    from aiyykf.data.compatibility import prepare_candidate
    source = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        prepare_candidate(source, tmp_path / "candidate.sqlite")
    assert not source.exists()


def test_wal_source_includes_uncheckpointed_rows(legacy, tmp_path):
    from aiyykf.data.compatibility import prepare_candidate
    with sqlite3.connect(legacy) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE cash_events SET amount_cent=amount_cent+1 WHERE event_type='payment'")
        writer.commit()
        expected = writer.execute("SELECT SUM(amount_cent) FROM cash_events").fetchone()
        dest = tmp_path / "wal-candidate.sqlite"
        report = prepare_candidate(legacy, dest)
        assert not report.validation_errors
        with sqlite3.connect(dest) as candidate:
            assert candidate.execute("SELECT SUM(amount_cent) FROM dm_cash").fetchone() == expected


def test_invalid_schema_reports_failure_without_touching_source(tmp_path):
    from aiyykf.data.compatibility import prepare_candidate
    source = tmp_path / "bad.sqlite"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE cash_events (event_id TEXT)")
    before = source.read_bytes()
    report = prepare_candidate(source, tmp_path / "bad-candidate.sqlite")
    assert report.validation_errors
    assert source.read_bytes() == before


def test_source_changed_during_backup_is_not_publishable(legacy, tmp_path, monkeypatch):
    from aiyykf.data import compatibility
    real_fingerprint = compatibility._fingerprint
    calls = 0
    def changing_fingerprint(path):
        nonlocal calls
        if path == legacy.resolve():
            calls += 1
            if calls == 2:
                return "changed"
        return real_fingerprint(path)
    monkeypatch.setattr(compatibility, "_fingerprint", changing_fingerprint)
    report = compatibility.prepare_candidate(legacy, tmp_path / "changing.sqlite")
    assert any("源数据库" in error for error in report.validation_errors)

