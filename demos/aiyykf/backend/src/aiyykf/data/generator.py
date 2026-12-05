"""Deterministic dataset generator (T03 core + S01–S10 retail scenarios)."""

from __future__ import annotations

import hashlib
import random
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class GeneratorConfig:
    seed: int = 42
    schema_version: str = "v1"
    template_version: str = "toy-v1"


@dataclass(frozen=True)
class DatasetManifest:
    database_path: Path
    dataset_hash: str
    config: GeneratorConfig


def _toy_rows() -> tuple[list[tuple], list[tuple]]:
    """toy-lifecycle-v1: physical 10+10-3+1-2-1-1=14; cash 30000-10000=20000.

    Events (qty units / amount cents):
      receipt 10, receipt 10, fulfillment 3, return_receipt 1,
      supplier_return 2, count_loss 1, damage 1  -> physical 14
      payment 30000, refund 10000 -> net cash 20000
      no transfer -> in_transit 0
    """
    inv = [
        ("e-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-1", "CN-ALL"),
        ("e-r2", "receipt", "SKU1", "LOC-C", 10, "2026-02-02T10:00:00", "po-2", "CN-ALL"),
        ("e-f1", "fulfillment", "SKU1", "LOC-C", 3, "2026-02-05T12:00:00", "ord-1", "CN-ALL"),
        ("e-rr", "return_receipt", "SKU1", "LOC-C", 1, "2026-02-08T12:00:00", "aft-1", "CN-ALL"),
        ("e-sr", "supplier_return", "SKU1", "LOC-C", 2, "2026-02-10T09:00:00", "po-1", "CN-ALL"),
        ("e-cl", "count_loss", "SKU1", "LOC-C", 1, "2026-02-12T09:00:00", "count-1", "CN-ALL"),
        ("e-dm", "damage", "SKU1", "LOC-C", 1, "2026-02-14T09:00:00", "damage-1", "CN-ALL"),
    ]
    cash = [
        ("e-p1", "payment", 30000, "2026-02-05T12:05:00", "ord-1", "CN-ALL"),
        ("e-rf", "refund", 10000, "2026-02-08T12:10:00", "ord-1", "CN-ALL"),
    ]
    return inv, cash


def _s01_rows() -> tuple[list[tuple], list[tuple]]:
    """S01 正常购销: receipt → fulfill/pay, no aftersales.

    physical 10-4=6; cash 40000; in_transit 0.
    """
    inv = [
        ("e-s01-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s01", "CN-ALL"),
        ("e-s01-f1", "fulfillment", "SKU1", "LOC-C", 4, "2026-02-05T12:00:00", "ord-s01", "CN-ALL"),
    ]
    cash = [
        ("e-s01-p1", "payment", 40000, "2026-02-05T12:05:00", "ord-s01", "CN-ALL"),
    ]
    return inv, cash


def _s02_rows() -> tuple[list[tuple], list[tuple]]:
    """S02 旺销缺货/采购迟到: sell-through, other warehouse in transit, late PO.

    physical 2+10-2=10; cash 20000; in_transit 3.
    """
    inv = [
        ("e-s02-r1", "receipt", "SKU1", "LOC-C", 2, "2026-02-01T10:00:00", "po-s02a", "CN-ALL"),
        ("e-s02-f1", "fulfillment", "SKU1", "LOC-C", 2, "2026-02-03T12:00:00", "ord-s02", "CN-ALL"),
        ("e-s02-t1", "transfer_out", "SKU1", "LOC-S", 3, "2026-02-04T09:00:00", "tr-s02", "CN-ALL"),
        ("e-s02-r2", "receipt", "SKU1", "LOC-C", 10, "2026-02-12T10:00:00", "po-s02b", "CN-ALL"),
    ]
    cash = [
        ("e-s02-p1", "payment", 20000, "2026-02-03T12:05:00", "ord-s02", "CN-ALL"),
    ]
    return inv, cash


def _s03_rows() -> tuple[list[tuple], list[tuple]]:
    """S03 跨期退款: historical payment, refund in a later period.

    physical 10-3=7; cash 30000-15000=15000; in_transit 0.
    """
    inv = [
        ("e-s03-r1", "receipt", "SKU1", "LOC-C", 10, "2026-01-05T10:00:00", "po-s03", "CN-ALL"),
        ("e-s03-f1", "fulfillment", "SKU1", "LOC-C", 3, "2026-01-10T12:00:00", "ord-s03", "CN-ALL"),
    ]
    cash = [
        ("e-s03-p1", "payment", 30000, "2026-01-10T12:05:00", "ord-s03", "CN-ALL"),
        ("e-s03-rf", "refund", 15000, "2026-03-08T12:10:00", "ord-s03", "CN-ALL"),
    ]
    return inv, cash


def _s04_rows() -> tuple[list[tuple], list[tuple]]:
    """S04 仅退款: refund without physical return (no return_receipt).

    physical 10-3=7; cash 30000-5000=25000; in_transit 0.
    """
    inv = [
        ("e-s04-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s04", "CN-ALL"),
        ("e-s04-f1", "fulfillment", "SKU1", "LOC-C", 3, "2026-02-05T12:00:00", "ord-s04", "CN-ALL"),
    ]
    cash = [
        ("e-s04-p1", "payment", 30000, "2026-02-05T12:05:00", "ord-s04", "CN-ALL"),
        ("e-s04-rf", "refund", 5000, "2026-02-08T12:10:00", "ord-s04", "CN-ALL"),
    ]
    return inv, cash


def _s05_rows() -> tuple[list[tuple], list[tuple]]:
    """S05 退回待检: physical return recorded (pending QC), refund alongside.

    physical 10-3+1=8; cash 30000-10000=20000; in_transit 0.
    Note: v1 event schema has no hold/sellable state column — return_receipt
    is the physical leg only; QC-status split is not modeled here.
    """
    inv = [
        ("e-s05-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s05", "CN-ALL"),
        ("e-s05-f1", "fulfillment", "SKU1", "LOC-C", 3, "2026-02-05T12:00:00", "ord-s05", "CN-ALL"),
        ("e-s05-rr", "return_receipt", "SKU1", "LOC-C", 1, "2026-02-08T12:00:00", "aft-s05", "CN-ALL"),
    ]
    cash = [
        ("e-s05-p1", "payment", 30000, "2026-02-05T12:05:00", "ord-s05", "CN-ALL"),
        ("e-s05-rf", "refund", 10000, "2026-02-09T12:10:00", "ord-s05", "CN-ALL"),
    ]
    return inv, cash


def _s06_rows() -> tuple[list[tuple], list[tuple]]:
    """S06 调拨未达: transfer_out with no matching transfer_in.

    physical 10-2=8; cash 20000; in_transit 4.
    """
    inv = [
        ("e-s06-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s06", "CN-ALL"),
        ("e-s06-t1", "transfer_out", "SKU1", "LOC-C", 4, "2026-02-05T09:00:00", "tr-s06", "CN-ALL"),
        ("e-s06-f1", "fulfillment", "SKU1", "LOC-C", 2, "2026-02-06T12:00:00", "ord-s06", "CN-ALL"),
    ]
    cash = [
        ("e-s06-p1", "payment", 20000, "2026-02-06T12:05:00", "ord-s06", "CN-ALL"),
    ]
    return inv, cash


def _s07_rows() -> tuple[list[tuple], list[tuple]]:
    """S07 盘差/报损: documented count_loss + damage after normal sales.

    physical 10-2-1-1=6; cash 20000; in_transit 0.
    """
    inv = [
        ("e-s07-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s07", "CN-ALL"),
        ("e-s07-f1", "fulfillment", "SKU1", "LOC-C", 2, "2026-02-05T12:00:00", "ord-s07", "CN-ALL"),
        ("e-s07-cl", "count_loss", "SKU1", "LOC-C", 1, "2026-02-10T09:00:00", "count-s07", "CN-ALL"),
        ("e-s07-dm", "damage", "SKU1", "LOC-C", 1, "2026-02-12T09:00:00", "damage-s07", "CN-ALL"),
    ]
    cash = [
        ("e-s07-p1", "payment", 20000, "2026-02-05T12:05:00", "ord-s07", "CN-ALL"),
    ]
    return inv, cash


def _s08a_rows() -> tuple[list[tuple], list[tuple]]:
    """S08a 退供: supplier_return is not a sale.

    physical 10-2-3=5; cash 30000; in_transit 0.
    """
    inv = [
        ("e-s08a-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s08a", "CN-ALL"),
        ("e-s08a-sr", "supplier_return", "SKU1", "LOC-C", 2, "2026-02-06T09:00:00", "po-s08a", "CN-ALL"),
        ("e-s08a-f1", "fulfillment", "SKU1", "LOC-C", 3, "2026-02-08T12:00:00", "ord-s08a", "CN-ALL"),
    ]
    cash = [
        ("e-s08a-p1", "payment", 30000, "2026-02-08T12:05:00", "ord-s08a", "CN-ALL"),
    ]
    return inv, cash


def _s08b_rows() -> tuple[list[tuple], list[tuple]]:
    """S08b 换货: original return + replacement fulfillment; no 0-cent payment.

    physical 10-1+1-1=9; cash 10000; in_transit 0.
    """
    inv = [
        ("e-s08b-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s08b", "CN-ALL"),
        ("e-s08b-f1", "fulfillment", "SKU1", "LOC-C", 1, "2026-02-05T12:00:00", "ord-s08b", "CN-ALL"),
        ("e-s08b-rr", "return_receipt", "SKU1", "LOC-C", 1, "2026-02-08T12:00:00", "aft-s08b", "CN-ALL"),
        ("e-s08b-f2", "fulfillment", "SKU1", "LOC-C", 1, "2026-02-09T12:00:00", "ord-s08b-x", "CN-ALL"),
    ]
    cash = [
        ("e-s08b-p1", "payment", 10000, "2026-02-05T12:05:00", "ord-s08b", "CN-ALL"),
    ]
    return inv, cash


def _s09a_rows() -> tuple[list[tuple], list[tuple]]:
    """S09a 取消(已支付未发货): payment then full refund, no fulfillment.

    physical 10; cash 5000-5000=0; in_transit 0.
    """
    inv = [
        ("e-s09a-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s09a", "CN-ALL"),
    ]
    cash = [
        ("e-s09a-p1", "payment", 5000, "2026-02-03T12:05:00", "ord-s09a", "CN-ALL"),
        ("e-s09a-rf", "refund", 5000, "2026-02-04T12:10:00", "ord-s09a", "CN-ALL"),
    ]
    return inv, cash


def _s09b_rows() -> tuple[list[tuple], list[tuple]]:
    """S09b 分批履约/多次部分退款: two fulfillment batches, two partial refunds.

    physical 10-2-3=5; cash 50000-15000=35000; in_transit 0.
    """
    inv = [
        ("e-s09b-r1", "receipt", "SKU1", "LOC-C", 10, "2026-02-01T10:00:00", "po-s09b", "CN-ALL"),
        ("e-s09b-f1", "fulfillment", "SKU1", "LOC-C", 2, "2026-02-05T12:00:00", "ord-s09b", "CN-ALL"),
        ("e-s09b-f2", "fulfillment", "SKU1", "LOC-C", 3, "2026-02-07T12:00:00", "ord-s09b", "CN-ALL"),
    ]
    cash = [
        ("e-s09b-p1", "payment", 50000, "2026-02-04T12:05:00", "ord-s09b", "CN-ALL"),
        ("e-s09b-rf1", "refund", 10000, "2026-02-10T12:10:00", "ord-s09b", "CN-ALL"),
        ("e-s09b-rf2", "refund", 5000, "2026-02-12T12:10:00", "ord-s09b", "CN-ALL"),
    ]
    return inv, cash


def _neg_orphan_refund_rows() -> tuple[list[tuple], list[tuple]]:
    """Isolated negative: refund with no matching payment source_ref."""
    inv = [
        ("e-n1-r1", "receipt", "SKU1", "LOC-C", 5, "2026-02-01T10:00:00", "po-n1", "CN-ALL"),
    ]
    cash = [
        ("e-n1-rf", "refund", 5000, "2026-02-02T12:10:00", "ord-missing", "CN-ALL"),
    ]
    return inv, cash


def _neg_duplicate_event_rows() -> tuple[list[tuple], list[tuple]]:
    """Isolated negative: same business receipt recorded twice (distinct ids)."""
    inv = [
        ("e-n2-a", "receipt", "SKU1", "LOC-C", 5, "2026-02-01T10:00:00", "po-n2", "CN-ALL"),
        ("e-n2-b", "receipt", "SKU1", "LOC-C", 5, "2026-02-01T10:00:00", "po-n2", "CN-ALL"),
    ]
    cash: list[tuple] = []
    return inv, cash


def _neg_over_refund_rows() -> tuple[list[tuple], list[tuple]]:
    """Isolated negative: refund amount exceeds payment for the same order."""
    inv = [
        ("e-n3-r1", "receipt", "SKU1", "LOC-C", 5, "2026-02-01T10:00:00", "po-n3", "CN-ALL"),
    ]
    cash = [
        ("e-n3-p1", "payment", 10000, "2026-02-02T12:05:00", "ord-n3", "CN-ALL"),
        ("e-n3-rf", "refund", 15000, "2026-02-03T12:10:00", "ord-n3", "CN-ALL"),
    ]
    return inv, cash


def _neg_transfer_over_rows() -> tuple[list[tuple], list[tuple]]:
    """Isolated negative: transfer_in without a matching transfer_out."""
    inv = [
        ("e-n4-t1", "transfer_in", "SKU1", "LOC-C", 5, "2026-02-01T09:00:00", "tr-n4", "CN-ALL"),
    ]
    cash: list[tuple] = []
    return inv, cash


def _retail_dims() -> dict[str, list[tuple[str, ...]]]:
    """retail-demo-v1 维度表：事实表存编码，这里存中文名（编译器 LEFT JOIN 取名）。"""
    return {
        "dim_region": [
            ("CN-EAST", "华东"),
            ("CN-SOUTH", "华南"),
            ("CN-NORTH", "华北"),
            ("CN-WEST", "华西"),
        ],
        "dim_branch": [
            ("BR-E1", "上海分公司", "CN-EAST"),
            ("BR-E2", "杭州分公司", "CN-EAST"),
            ("BR-S1", "广州分公司", "CN-SOUTH"),
            ("BR-S2", "深圳分公司", "CN-SOUTH"),
            ("BR-N1", "北京分公司", "CN-NORTH"),
            ("BR-W1", "成都分公司", "CN-WEST"),
        ],
        "dim_store": [
            ("ST-E11", "上海浦东店", "BR-E1"),
            ("ST-E12", "上海徐汇店", "BR-E1"),
            ("ST-E21", "杭州西湖店", "BR-E2"),
            ("ST-S11", "广州天河店", "BR-S1"),
            ("ST-S21", "深圳南山店", "BR-S2"),
            ("ST-N11", "北京朝阳店", "BR-N1"),
            ("ST-W11", "成都锦江店", "BR-W1"),
        ],
        "dim_sku": [
            ("SKU-A01", "保温杯450ml", "杯壶"),
            ("SKU-A02", "便携运动水杯", "杯壶"),
            ("SKU-B01", "不锈钢餐具四件套", "餐具"),
            ("SKU-B02", "儿童餐具五件套", "餐具"),
            ("SKU-C01", "不锈钢保温饭盒", "便当盒"),
            ("SKU-D01", "玻璃水杯", "杯壶"),
            ("SKU-D02", "咖啡随行杯", "杯壶"),
            ("SKU-E01", "便携榨汁杯", "小家电"),
        ],
    }


# 区域权重与分公司/门店结构（线上线下共用；线上无门店 → store 'ALL'）
_RETAIL_REGION_WEIGHTS = (
    ("CN-EAST", 0.40),
    ("CN-SOUTH", 0.25),
    ("CN-NORTH", 0.20),
    ("CN-WEST", 0.15),
)
_RETAIL_REGION_BRANCHES = {
    "CN-EAST": (("BR-E1", 0.65), ("BR-E2", 0.35)),
    "CN-SOUTH": (("BR-S1", 0.55), ("BR-S2", 0.45)),
    "CN-NORTH": (("BR-N1", 1.0),),
    "CN-WEST": (("BR-W1", 1.0),),
}
_RETAIL_BRANCH_STORES = {
    "BR-E1": ("ST-E11", "ST-E12"),
    "BR-E2": ("ST-E21",),
    "BR-S1": ("ST-S11",),
    "BR-S2": ("ST-S21",),
    "BR-N1": ("ST-N11",),
    "BR-W1": ("ST-W11",),
}
_RETAIL_SKUS = (
    "SKU-A01",
    "SKU-A02",
    "SKU-B01",
    "SKU-B02",
    "SKU-C01",
    "SKU-D01",
    "SKU-D02",
    "SKU-E01",
)


def _retail_demo_rows() -> tuple[list[tuple], list[tuple]]:
    """retail-demo-v1（2026-10-24 加厚）：维度表 + 数百条订单行。

    月度总额与原故事完全一致：1月净收 10,000,000 分（线上 8,000,000 +
    线下 2,000,000）→ 2月 8,000,000 分（线上 6,000,000、线下持平）；
    M01：1月 11,500,000 → 2月 10,000,000；M02：1月 1,500,000 → 2月 2,000,000。
    跨期退款保留：ord-d0103 1月支付 1,000,000，2月退 400,000。
    确定性随机（固定种子），同总额多订单拆分，行数 ~240 条现金事件。
    """
    rng = random.Random(20261024)

    def pick_region() -> str:
        x = rng.random()
        acc = 0.0
        for code, w in _RETAIL_REGION_WEIGHTS:
            acc += w
            if x <= acc:
                return code
        return "CN-EAST"

    def pick_branch(region: str) -> str:
        entries = _RETAIL_REGION_BRANCHES[region]
        x = rng.random()
        acc = 0.0
        for code, w in entries:
            acc += w
            if x <= acc:
                return code
        return entries[0][0]

    def pick_store(branch: str) -> str:
        return rng.choice(_RETAIL_BRANCH_STORES[branch])

    def split_amount(total: int, n: int, floor: int = 10000) -> list[int]:
        """总额拆 n 份：每份 ≈ 均值±35%，100 分对齐，和恰好等于总额。"""
        mean = max(floor, total // n)
        parts = []
        for _ in range(n):
            v = int(mean * rng.uniform(0.65, 1.35))
            parts.append(max(floor, (v // 100) * 100))
        diff = total - sum(parts)
        i = 0
        step = 100 if diff > 0 else -100
        guard = 0
        while diff != 0 and guard < 1_000_000:
            j = i % n
            if parts[j] + step >= floor:
                parts[j] += step
                diff -= step
            i += 1
            guard += 1
        return parts

    def ts(month: str, rng: random.Random) -> str:
        return (
            f"2026-{month}-{rng.randint(1, 27):02d}T{rng.randint(8, 21):02d}:"
            f"{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}"
        )

    cash: list[tuple] = []
    refunded: dict[str, int] = {}
    # 跨期退款预留：ord-d0103（1月支付 1,000,000）在 2月要退 400,000，
    # 先占额度，1月退款分配不得吃掉这段 headroom（validators over-refund 不变量）
    refunded["ord-d0103"] = 400_000

    def add_order(
        oid: str,
        amount: int,
        month: str,
        *,
        channel: str,
        region: str | None = None,
        branch: str | None = None,
        store: str = "ALL",
        sku: str | None = None,
        at: str | None = None,
    ) -> None:
        region = region or pick_region()
        branch = branch or pick_branch(region)
        if channel == "offline":
            store = pick_store(branch)
        sku = sku or rng.choice(_RETAIL_SKUS)
        cash.append(
            (
                f"e-{oid}",
                "payment",
                amount,
                at or ts(month, rng),
                oid,
                region,
                channel,
                branch,
                store,
                sku,
            )
        )

    def add_refunds(
        prefix: str,
        total: int,
        n_events: int,
        month: str,
        pool: list[tuple],
    ) -> None:
        """从 pool（支付事件元组）分配退款，和恰为 total（约 n_events 条）。

        退款继承订单维度（渠道/地区/分公司/门店/商品），符合真实售后归属；
        单来源累计退款 ≤ 支付（validators 的 over-refund 不变量）。
        算法：每轮从 headroom 最大的订单取 ceil(剩余/剩余条数)（100 分对齐），
        金额全程 100 对齐 → 必然精确收敛，事件数 ≈ n_events。
        """
        pool_sorted = sorted(pool, key=lambda r: -r[2])
        made = 0
        remaining = total
        guard = 0
        while remaining > 0 and guard < 10_000:
            guard += 1
            events_left = max(1, n_events - made)
            share = ((remaining + events_left - 1) // events_left // 100) * 100
            share = max(share, 10_000) if remaining >= 10_000 else remaining
            chosen = max(pool_sorted, key=lambda r: r[2] - refunded.get(r[4], 0))
            headroom = chosen[2] - refunded.get(chosen[4], 0)
            if headroom < 100:
                break  # 全池无余量（正常数据不会发生）
            take = min(share, remaining, headroom)
            take = (take // 100) * 100
            if take < 100:
                break
            made += 1
            refunded[chosen[4]] = refunded.get(chosen[4], 0) + take
            remaining -= take
            cash.append(
                (
                    f"e-{prefix}{made:02d}",
                    "refund",
                    take,
                    ts(month, rng),
                    chosen[4],
                    chosen[5],
                    chosen[6],
                    chosen[7],
                    chosen[8],
                    chosen[9],
                )
            )

    inv = [
        ("e-rd-r1", "receipt", "SKU-A01", "LOC-C", 300, "2026-01-05T10:00:00", "po-rd1", "CN-EAST"),
        ("e-rd-f1", "fulfillment", "SKU-A01", "LOC-C", 80, "2026-01-08T12:00:00", "ord-d0101", "CN-EAST"),
        ("e-rd-f2", "fulfillment", "SKU-A01", "LOC-C", 60, "2026-01-25T12:00:00", "ord-d0103", "CN-EAST"),
        ("e-rd-f3", "fulfillment", "SKU-A01", "LOC-C", 90, "2026-02-05T12:00:00", "ord-d0202", "CN-EAST"),
        ("e-rd-rr", "return_receipt", "SKU-A01", "LOC-C", 10, "2026-02-18T14:00:00", "aft-rd1", "CN-EAST"),
    ]

    # ---- 1月线上：支付 9,500,000（锚点 d0101=800,000、d0103=1,000,000 + 80 单）----
    add_order("ord-d0101", 800_000, "01", channel="online", region="CN-EAST", branch="BR-E1", sku="SKU-A01")
    add_order("ord-d0103", 1_000_000, "01", channel="online", region="CN-EAST", branch="BR-E1", sku="SKU-D01")
    bulk = split_amount(9_500_000 - 1_800_000, 80)
    for i, amt in enumerate(bulk):
        add_order(f"ord-d01{100 + i:03d}" if i == 0 else f"ord-d1{100 + i:03d}", amt, "01", channel="online")
    # ---- 1月线下：支付 2,000,000（30 单，门店绑定）----
    for i, amt in enumerate(split_amount(2_000_000, 30)):
        add_order(f"ord-d03{i + 1:03d}", amt, "01", channel="offline")
    # ---- 1月退款：1,500,000（10 条）----
    jan_payments = [r for r in cash if r[1] == "payment" and r[3] < "2026-02"]
    add_refunds("aft-d1", 1_500_000, 10, "01", jan_payments)

    # ---- 2月线上：支付 8,000,000（锚点 d0202=2,000,000 + 65 单）----
    add_order("ord-d0202", 2_000_000, "02", channel="online", region="CN-EAST", branch="BR-E1", sku="SKU-A01")
    for i, amt in enumerate(split_amount(6_000_000, 65)):
        add_order(f"ord-d2{100 + i:03d}", amt, "02", channel="online")
    # ---- 2月线下：支付 2,000,000（30 单）----
    for i, amt in enumerate(split_amount(2_000_000, 30)):
        add_order(f"ord-d04{i + 1:03d}", amt, "02", channel="offline")
    # ---- 2月退款：2,000,000（14 条；含跨期 aft-d200→ord-d0103 400,000）----
    feb_payments = [r for r in cash if r[1] == "payment" and r[3] >= "2026-02"]
    cross = feb_payments[0]
    cash.append(
        (
            "e-aft-d200",
            "refund",
            400_000,
            ts("02", rng),
            "ord-d0103",
            cross[5],
            "online",
            cross[7],
            cross[8],
            cross[9],
        )
    )
    refunded["ord-d0103"] = 400_000
    feb_pool = [r for r in feb_payments if r[4] != "ord-d0103"]
    add_refunds("aft-d2", 1_600_000, 13, "02", feb_pool)

    return inv, cash


def _retail_excludes_rows() -> tuple[list[tuple], list[tuple]]:
    """retail-excludes-v1（T32/T34）：演示故事 + **可被口径排除的测试订单**。

    这个模板存在的唯一理由：让"排除项生效"从一句空话变成一个能算的数。

    **没有可排除的行，"excludes 生效"就无从证明。**
    所以这里造一份和 retail-demo-v1 同样的故事，**额外加上**
    source_ref 以 "test-" 开头的测试订单：

    - 2026-01 测试单支付：300,000 分（3 单）
    - 2026-02 测试单支付：200,000 分（2 单）

    指标目录里 M01/M02/M04 的 ``exclude_source_prefixes: ["test-"]``
    会把它们排掉 —— 于是「同一批事件，排除前后两个数」能当场对出来。

    金额写死，不参与随机拆分，**好让 oracle 手算**。
    """
    inv, cash = _retail_demo_rows()

    extra: list[tuple] = []
    for i, amt in enumerate((100_000, 100_000, 100_000)):
        extra.append(
            (
                f"e-test-ord-t0{i + 1:02d}",
                "payment",
                amt,
                f"2026-01-{10 + i:02d}T09:00:00",
                f"test-ord-t0{i + 1:02d}",
                "CN-EAST",
                "online",
                "BR-E1",
                "ALL",
                "SKU-A01",
            )
        )
    for i, amt in enumerate((100_000, 100_000)):
        extra.append(
            (
                f"e-test-ord-t1{i + 1:02d}",
                "payment",
                amt,
                f"2026-02-{10 + i:02d}T09:00:00",
                f"test-ord-t1{i + 1:02d}",
                "CN-EAST",
                "online",
                "BR-E1",
                "ALL",
                "SKU-A01",
            )
        )

    return inv, cash + extra


def _retail_demo_v2_rows() -> tuple[list[tuple], list[tuple]]:
    """A larger 12-month demo with wide dimensions and explicit edge cases.

    v1 remains the small hand-checkable story used by existing oracle tests.
    v2 is for UI/demo and aggregate-route tests: 2026-01..2026-12, four
    regions, both channels, all stores/SKUs, partial and full refunds,
    test-prefixed orders, and inventory event variants.
    """
    inv, cash = _retail_demo_rows()
    rng = random.Random(20261205)
    cash = list(cash)
    inv = list(inv)
    refunded: dict[str, int] = {}

    def pick_region() -> str:
        x = rng.random()
        acc = 0.0
        for code, weight in _RETAIL_REGION_WEIGHTS:
            acc += weight
            if x <= acc:
                return code
        return _RETAIL_REGION_WEIGHTS[-1][0]

    def pick_branch(region: str) -> str:
        entries = _RETAIL_REGION_BRANCHES[region]
        x = rng.random()
        acc = 0.0
        for code, weight in entries:
            acc += weight
            if x <= acc:
                return code
        return entries[-1][0]

    def add_payment(
        month: int,
        seq: int,
        amount: int,
        *,
        channel: str,
        region: str,
        branch: str,
        store: str,
        sku: str,
        day: int,
        source_ref: str,
    ) -> None:
        occurred = (
            f"2026-{month:02d}-{day:02d}T"
            f"{rng.randint(8, 21):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}"
        )
        cash.append(
            (
                f"e-v2-p-{month:02d}-{seq:04d}",
                "payment",
                amount,
                occurred,
                source_ref,
                region,
                channel,
                branch,
                store,
                sku,
            )
        )

    def add_refund(
        month: int,
        seq: int,
        source_ref: str,
        amount: int,
        day: int,
        *,
        region: str,
        channel: str,
        branch: str,
        store: str,
        sku: str,
    ) -> None:
        occurred = (
            f"2026-{month:02d}-{day:02d}T"
            f"{rng.randint(8, 21):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}"
        )
        cash.append(
            (
                f"e-v2-r-{month:02d}-{seq:04d}",
                "refund",
                amount,
                occurred,
                source_ref,
                region,
                channel,
                branch,
                store,
                sku,
            )
        )

    for month in range(3, 13):
        month_payments: list[tuple] = []
        for seq in range(1, 81):
            channel = "online" if seq <= 55 else "offline"
            region = pick_region()
            branch = pick_branch(region)
            store = rng.choice(_RETAIL_BRANCH_STORES[branch]) if channel == "offline" else "ALL"
            sku = rng.choice(_RETAIL_SKUS)
            amount = rng.randrange(20_000, 600_001, 100)
            source_ref = f"ord-v2-{month:02d}-{seq:04d}"
            day = rng.randint(1, 28)
            add_payment(
                month, seq, amount, channel=channel, region=region, branch=branch,
                store=store, sku=sku, day=day, source_ref=source_ref,
            )
            month_payments.append(
                (source_ref, amount, region, channel, branch, store, sku, day)
            )

        # Excluded test orders: they must not affect published metrics or the
        # aggregate table, but remain visible in the physical wide table.
        for test_seq in range(1, 3):
            add_payment(
                month, 900 + test_seq, 100_000, channel="online",
                region="CN-EAST", branch="BR-E1", store="ALL", sku="SKU-A01",
                day=10 + test_seq, source_ref=f"test-v2-{month:02d}-{test_seq:02d}",
            )

        # Partial refunds and a few full refunds, all within paid amount.
        for refund_seq, payment in enumerate(rng.sample(month_payments, 8), start=1):
            source_ref, paid, region, channel, branch, store, sku, day = payment
            if refund_seq <= 2:
                amount = paid
            else:
                amount = max(100, (paid * rng.randint(10, 80) // 100 // 100) * 100)
            refunded[source_ref] = refunded.get(source_ref, 0) + amount
            add_refund(
                month, refund_seq, source_ref, amount, min(28, day + 2),
                region=region, channel=channel, branch=branch, store=store, sku=sku,
            )

        # Inventory variants: every event type appears across the year.
        for idx, sku in enumerate(_RETAIL_SKUS[:4], start=1):
            day = min(28, 3 + idx * 5)
            inv.append(
                (
                    f"e-v2-i-{month:02d}-{idx:02d}", "receipt", sku, "LOC-C",
                    100 + idx * 5, f"2026-{month:02d}-{day:02d}T09:00:00",
                    f"po-v2-{month:02d}-{idx:02d}", "CN-EAST",
                )
            )
            inv.append(
                (
                    f"e-v2-o-{month:02d}-{idx:02d}", "fulfillment", sku, "LOC-C",
                    20 + idx, f"2026-{month:02d}-{day:02d}T15:00:00",
                    f"ord-v2-{month:02d}-{idx:04d}", "CN-EAST",
                )
            )
        inv.extend(
            [
                (
                    f"e-v2-return-{month:02d}", "return_receipt", "SKU-A01", "LOC-C",
                    3, f"2026-{month:02d}-20T11:00:00", f"aft-v2-{month:02d}", "CN-EAST",
                ),
                (
                    f"e-v2-damage-{month:02d}", "damage", "SKU-B01", "LOC-C",
                    1, f"2026-{month:02d}-21T11:00:00", f"dmg-v2-{month:02d}", "CN-EAST",
                ),
                (
                    f"e-v2-count-{month:02d}", "count_loss", "SKU-C01", "LOC-C",
                    2, f"2026-{month:02d}-22T11:00:00", f"cnt-v2-{month:02d}", "CN-EAST",
                ),
                (
                    f"e-v2-supplier-{month:02d}", "supplier_return", "SKU-D01", "LOC-C",
                    2, f"2026-{month:02d}-23T11:00:00", f"sr-v2-{month:02d}", "CN-EAST",
                ),
            ]
        )

    return inv, cash


# template_version -> row builder. "toy-v1" is the GeneratorConfig default alias.
_ROW_BUILDERS: dict[str, Callable[[], tuple[list[tuple], list[tuple]]]] = {
    "toy-v1": _toy_rows,
    "toy-lifecycle-v1": _toy_rows,
    "retail-demo-v1": _retail_demo_rows,
    "retail-demo-v2": _retail_demo_v2_rows,
    "retail-excludes-v1": _retail_excludes_rows,
    "S01-normal": _s01_rows,
    "S02-stockout": _s02_rows,
    "S03-cross-period-refund": _s03_rows,
    "S04-refund-only": _s04_rows,
    "S05-return-pending": _s05_rows,
    "S06-transfer-in-transit": _s06_rows,
    "S07-count-damage": _s07_rows,
    "S08a-supplier-return": _s08a_rows,
    "S08b-exchange": _s08b_rows,
    "S09a-cancel-paid": _s09a_rows,
    "S09b-split-partial": _s09b_rows,
    "neg-orphan-refund": _neg_orphan_refund_rows,
    "neg-duplicate-event": _neg_duplicate_event_rows,
    "neg-over-refund": _neg_over_refund_rows,
    "neg-transfer-over": _neg_transfer_over_rows,
}


def rows_for_template(template_version: str) -> tuple[list[tuple], list[tuple]]:
    try:
        builder = _ROW_BUILDERS[template_version]
    except KeyError:
        raise KeyError(f"unknown template_version: {template_version}") from None
    return builder()


def generate(config: GeneratorConfig, candidate_dir: Path) -> DatasetManifest:
    candidate_dir.mkdir(parents=True, exist_ok=True)
    db_path = candidate_dir / "business.sqlite"
    if db_path.exists():
        db_path.unlink()

    inv, cash = rows_for_template(config.template_version)
    # Deterministic sort then write
    inv = sorted(inv, key=lambda r: r[0])
    cash = sorted(cash, key=lambda r: r[0])

    conn = sqlite3.connect(db_path)
    try:
        from .dm_views import create_dm_views, table_schema_sql, validate_dm_views

        # DM 视图段不在此执行：视图在口径数据落表后创建（见文末 create_dm_views）。
        conn.executescript(table_schema_sql())
        # 维度种子：retail 模板直接种 dim_*；其他模板留空（编码透传，行为不变）
        for table, rows in _retail_dims().items():
            if config.template_version in {
                "retail-demo-v1", "retail-demo-v2", "retail-excludes-v1"
            }:
                if table == "dim_region":
                    conn.executemany(
                        "INSERT INTO dim_region(region_code,region_name) VALUES (?,?)", rows
                    )
                elif table == "dim_branch":
                    conn.executemany(
                        "INSERT INTO dim_branch(branch_code,branch_name,region_code) VALUES (?,?,?)",
                        rows,
                    )
                elif table == "dim_store":
                    conn.executemany(
                        "INSERT INTO dim_store(store_code,store_name,branch_code) VALUES (?,?,?)",
                        rows,
                    )
                elif table == "dim_sku":
                    conn.executemany(
                        "INSERT INTO dim_sku(sku_code,sku_name,category_name) VALUES (?,?,?)",
                        rows,
                    )
        conn.executemany(
            "INSERT INTO inventory_events(event_id,event_type,sku_id,location_id,qty,occurred_at,source_ref,region_code) "
            "VALUES (?,?,?,?,?,?,?,?)",
            inv,
        )
        # 6-field legacy cash rows carry no channel/dims -> defaults;
        # 10-field retail rows carry channel+branch+store+sku
        cash_rows = [
            r + ("all", "ALL", "ALL", "ALL") if len(r) == 6 else r for r in cash
        ]
        conn.executemany(
            "INSERT INTO cash_events(event_id,event_type,amount_cent,occurred_at,source_ref,region_code,channel,branch_code,store_code,sku_code) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            cash_rows,
        )
        meta = {
            "seed": config.seed,
            "schema_version": config.schema_version,
            "template_version": config.template_version,
            "inv_count": len(inv),
            "cash_count": len(cash),
            "dim_counts": {
                t: len(rows) for t, rows in _retail_dims().items()
            }
            if config.template_version in {
                "retail-demo-v1", "retail-demo-v2", "retail-excludes-v1"
            }
            else {},
        }
        cutoff_row = conn.execute(
            "SELECT MAX(substr(occurred_at, 1, 10)) FROM cash_events"
        ).fetchone()
        if cutoff_row and cutoff_row[0]:
            meta["data_cutoff"] = str(cutoff_row[0])
        conn.execute(
            "INSERT INTO dataset_manifest(key,value) VALUES ('meta',?)",
            (json.dumps(meta, sort_keys=True),),
        )
        # 计划 25：口径的可执行形态在指标目录（computation/排除），查询时编译；
        # 库里不再落口径表 —— 造数只种明细宽表 + 维表。
        meta["counts"] = {"cash_events": len(cash), "inventory_events": len(inv)}
        conn.execute(
            "INSERT INTO dataset_manifest(key,value) VALUES ('meta',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (json.dumps(meta, sort_keys=True),),
        )
        conn.commit()
        # D0 Task 2: 口径数据落表后创建/验证 DM 消费视图；校验失败即拒绝该候选。
        create_dm_views(conn)
        dm_problems = validate_dm_views(conn)
        if dm_problems:
            raise RuntimeError("DM 视图校验未通过: " + "；".join(dm_problems))
    finally:
        conn.close()

    # hash over canonical event payload (not file mtime)
    payload = json.dumps({"inv": inv, "cash": cash, "cfg": config.__dict__}, sort_keys=True)
    dataset_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return DatasetManifest(database_path=db_path, dataset_hash=dataset_hash, config=config)
