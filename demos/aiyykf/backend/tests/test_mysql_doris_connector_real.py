"""Optional real MySQL/Doris connector checks against disposable instances."""

from __future__ import annotations

import os

import pytest

from aiyykf.data.connectors import (
    ConnectorError,
    DorisConnector,
    MySQLConnector,
    asset_fingerprint,
)


@pytest.mark.skipif(
    not os.environ.get("AIYYKF_TEST_MYSQL_DSN"),
    reason="AIYYKF_TEST_MYSQL_DSN is not configured",
)
def test_mysql_discovery_readonly_and_view_fingerprint() -> None:
    schema = os.environ.get("AIYYKF_TEST_MYSQL_SCHEMA", "retail")
    connector = MySQLConnector(
        secret_ref="AIYYKF_TEST_MYSQL_DSN",
        schema_name=schema,
    )
    assert connector.test()["ok"] is True

    items = {item["name"]: item for item in connector.discover()}
    assert items
    amount = next(
        column for column in items["cash_events"]["columns"]
        if column["name"] == "amount_cent"
    )
    assert amount["physical_comment"] == "金额，单位分"
    view = items.get("dm_cash")
    assert view is not None
    if "definition" not in view:
        pytest.skip("the disposable MySQL account lacks SHOW VIEW")
    assert view["definition"]

    connector.expected_asset_fingerprints = {
        name: asset_fingerprint(item) for name, item in items.items()
    }
    probe = connector.open_readonly()
    try:
        assert probe.execute("SELECT 1").fetchone()[0] == 1
        assert probe.asset_fingerprint_drift({"dm_cash"}) == {}
        with pytest.raises(Exception):
            probe.execute("UPDATE cash_events SET amount_cent = amount_cent")
    finally:
        probe.close()


@pytest.mark.skipif(
    not os.environ.get("AIYYKF_TEST_MYSQL_WRITER_DSN"),
    reason="AIYYKF_TEST_MYSQL_WRITER_DSN is not configured",
)
def test_mysql_writer_session_is_still_readonly() -> None:
    schema = os.environ.get("AIYYKF_TEST_MYSQL_SCHEMA", "retail")
    connector = MySQLConnector(
        secret_ref="AIYYKF_TEST_MYSQL_WRITER_DSN",
        schema_name=schema,
    )
    probe = connector.open_readonly()
    try:
        with pytest.raises(Exception):
            probe.execute(
                "UPDATE cash_events SET amount_cent = amount_cent WHERE event_id = 'e1'"
            )
    finally:
        probe.close()


@pytest.mark.skipif(
    not os.environ.get("AIYYKF_TEST_DORIS_DSN"),
    reason="AIYYKF_TEST_DORIS_DSN is not configured",
)
def test_doris_discovery_readonly_and_writer_rejection() -> None:
    schema = os.environ.get("AIYYKF_TEST_DORIS_SCHEMA", "retail")
    connector = DorisConnector(
        secret_ref="AIYYKF_TEST_DORIS_DSN",
        schema_name=schema,
    )
    assert connector.test()["ok"] is True
    items = {item["name"]: item for item in connector.discover()}
    assert items
    amount = next(
        column for column in items["cash_events"]["columns"]
        if column["name"] == "amount_cent"
    )
    assert amount["physical_comment"] == "金额，单位分"

    probe = connector.open_readonly()
    try:
        assert probe.execute("SELECT 1").fetchone()[0] == 1
    finally:
        probe.close()

    if os.environ.get("AIYYKF_TEST_DORIS_WRITER_DSN"):
        writer = DorisConnector(
            secret_ref="AIYYKF_TEST_DORIS_WRITER_DSN",
            schema_name=schema,
        )
        with pytest.raises(ConnectorError, match="写权限|SELECT"):
            writer.test()
