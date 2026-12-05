"""Build a CSV package for the 12-month retail demo, without activating it."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from aiyykf.data.fixtures import build_fixture
from aiyykf.data.imports import CONTRACT


def _rows(conn: sqlite3.Connection, table: str) -> list[list[str]]:
    columns = CONTRACT[table].split(",")
    data = conn.execute(f"SELECT {','.join(columns)} FROM {table}").fetchall()
    return [[str(value) for value in row] for row in data]


def build(output: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="aiyykf-demo-v2-") as temp:
        manifest = build_fixture("retail-demo-v2", Path(temp))
        conn = sqlite3.connect(manifest.database_path)
        try:
            locations = [
                [str(row[0]), "中央仓", str(row[1])]
                for row in conn.execute(
                    "SELECT DISTINCT location_id, region_code FROM inventory_events"
                )
            ]
            output.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                for table in CONTRACT:
                    if table == "dim_location":
                        rows = locations
                    else:
                        rows = _rows(conn, table)
                    stream = io.StringIO()
                    writer = csv.writer(stream, lineterminator="\n")
                    writer.writerow(CONTRACT[table].split(","))
                    writer.writerows(rows)
                    archive.writestr(table + ".csv", ("\ufeff" + stream.getvalue()).encode("utf-8"))
            counts = {
                table: len(locations) if table == "dim_location" else len(_rows(conn, table))
                for table in CONTRACT
            }
        finally:
            conn.close()
    payload = output.read_bytes()
    return {
        "ok": True,
        "output": str(output.resolve()),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "bytes": len(payload),
        "counts": counts,
        "activated": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("artifacts/demo-v2/retail-demo-v2.zip"),
    )
    args = parser.parse_args()
    print(json.dumps(build(args.output), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
