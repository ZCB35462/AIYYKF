"""Dataset validators — independent of generator expected values (T03)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class QualityReport:
    ok: bool
    issues: list[str] = field(default_factory=list)


def validate_dataset(database_path: Path) -> QualityReport:
    issues: list[str] = []
    conn = sqlite3.connect(database_path)
    try:
        cur = conn.cursor()
        # orphan refunds: cash refund source_ref must appear as payment source_ref
        cur.execute(
            """
            SELECT c.event_id, c.source_ref FROM cash_events c
            WHERE c.event_type='refund'
              AND c.source_ref NOT IN (
                SELECT source_ref FROM cash_events WHERE event_type='payment'
              )
            """
        )
        for row in cur.fetchall():
            issues.append(f"orphan refund without payment: {row[0]} ref={row[1]}")

        # negative qty
        cur.execute("SELECT event_id, qty FROM inventory_events WHERE qty < 0")
        for row in cur.fetchall():
            issues.append(f"negative qty: {row[0]}={row[1]}")

        # transfer pairs conservation: out must have matching in later (warn if unbalanced)
        cur.execute(
            """
            SELECT
              COALESCE(SUM(CASE WHEN event_type='transfer_out' THEN qty ELSE 0 END),0)
            - COALESCE(SUM(CASE WHEN event_type='transfer_in' THEN qty ELSE 0 END),0)
            FROM inventory_events WHERE event_type IN ('transfer_out','transfer_in')
            """
        )
        unbalanced = cur.fetchone()[0]
        if unbalanced < 0:
            issues.append("transfer_in exceeds transfer_out")

        # over-refund: per source_ref, cumulative refund must not exceed payment
        cur.execute(
            """
            SELECT r.source_ref,
                   SUM(r.amount_cent) AS refunded,
                   COALESCE(p.paid, 0) AS paid
            FROM cash_events r
            LEFT JOIN (
                SELECT source_ref, SUM(amount_cent) AS paid
                FROM cash_events
                WHERE event_type = 'payment'
                GROUP BY source_ref
            ) p ON p.source_ref = r.source_ref
            WHERE r.event_type = 'refund'
            GROUP BY r.source_ref, p.paid
            HAVING SUM(r.amount_cent) > COALESCE(p.paid, 0)
            """
        )
        for row in cur.fetchall():
            issues.append(
                f"over-refund: ref={row[0]} refunded={row[1]} paid={row[2]}"
            )

        # duplicate business events: same type/sku/loc/qty/time/source_ref
        cur.execute(
            """
            SELECT event_type, sku_id, location_id, qty, occurred_at, source_ref, COUNT(*)
            FROM inventory_events
            GROUP BY event_type, sku_id, location_id, qty, occurred_at, source_ref
            HAVING COUNT(*) > 1
            """
        )
        for row in cur.fetchall():
            issues.append(
                f"duplicate inventory event: {row[0]} {row[1]}@{row[2]} qty={row[3]} "
                f"at={row[4]} ref={row[5]} x{row[6]}"
            )

        cur.execute(
            """
            SELECT event_type, amount_cent, occurred_at, source_ref, COUNT(*)
            FROM cash_events
            GROUP BY event_type, amount_cent, occurred_at, source_ref
            HAVING COUNT(*) > 1
            """
        )
        for row in cur.fetchall():
            issues.append(
                f"duplicate cash event: {row[0]} amount={row[1]} at={row[2]} ref={row[3]} x{row[4]}"
            )
    finally:
        conn.close()
    return QualityReport(ok=not issues, issues=issues)
