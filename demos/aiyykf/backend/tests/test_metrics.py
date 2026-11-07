"""T05 metrics catalog load + support matrix."""

from __future__ import annotations

from pathlib import Path

from aiyykf.analysis.catalog import load_catalog


def test_load_catalog_defaults() -> None:
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    catalog = load_catalog(path)
    m01 = catalog.get("M01")
    assert m01.name == "支付成功金额"
    assert m01.grain == "transaction"
    assert m01.time_axis == "payment"
    m14 = catalog.get("M14")
    assert m14.grain == "snapshot"
    assert "customer" not in m14.dimensions


def test_derived_m03_links_m01_m02() -> None:
    path = Path(__file__).resolve().parents[2] / "assets" / "catalogs" / "metrics-v1.yaml"
    catalog = load_catalog(path)
    m03 = catalog.get("M03")
    assert list(m03.derived_from) == ["M01", "M02"]
    assert m03.grain == "transaction"
