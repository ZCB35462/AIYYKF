"""H2：自然语言期间解析（纯函数，Asia/Shanghai 语义，左闭右开）。

支持短语（确定性；today 由调用方注入，便于测试）：
  * 相对：本月 / 上月 / 今年 / 去年 / 本季度 / 上季度 / 最近N个月（N 中文或阿拉伯数字）
  * 绝对：2026-02、2026年2月、2026 年 2 月、2026年1月至2月（至/到/-/~）、2026 Q1（Q1..Q4）
  * 裸月份（补全为 today.year）：2月、2月份、12月；裸月区间：1月至2月
返回 {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}（左闭右开）或 None（解析不出）。
失败不抛异常、不猜：调用方拿 None 走澄清。
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

_CN_NUM: dict[str, int] = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

_MONTH_ABS_RE = re.compile(r"(?<!\d)(\d{4})\s*[-年./]\s*(\d{1,2})\s*月(?!\d)")
_MONTH_PLAIN_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})(?!\d)")
_MONTH_RANGE_RE = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*[至到~\-]\s*(\d{1,2})\s*月"
)
# 裸月份/裸月区间（不带年份）→ 补全为 today.year（如「2月」「1月至2月」）；
# 带年份的形式由上面的正则先命中，这里只兜自然语言简写。
_MONTH_BARE_RANGE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*月(?:份)?\s*[至到~\-]\s*(\d{1,2})\s*月"
)
_MONTH_BARE_RE = re.compile(r"(?<![\d\-])(\d{1,2})\s*月(?:份)?(?!\d)")
_QUARTER_RE = re.compile(r"(?<!\d)(\d{4})\s*[Qq]\s*([1-4])(?!\d)")
_RECENT_N_RE = re.compile(r"最近\s*(\d{1,2}|[一二两三四五六七八九十])\s*个?月")


def _first_of_month(d: date) -> date:
    return date(d.year, d.month, 1)


def _add_months(d: date, n: int) -> date:
    total = d.year * 12 + (d.month - 1) + n
    return date(total // 12, total % 12 + 1, 1)


def _iso(d: date) -> str:
    return d.isoformat()


def _pack(start: date, end: date) -> dict[str, str]:
    return {"start": _iso(start), "end": _iso(end)}


def inclusive_end(period: dict[str, Any] | None) -> str:
    """Human-facing inclusive end for a left-closed/right-open period."""
    raw = str((period or {}).get("end") or "")[:10]
    try:
        return (date.fromisoformat(raw) - timedelta(days=1)).isoformat()
    except ValueError:
        return raw


def human_period(period: dict[str, Any] | None) -> str:
    """Render a period with the inclusive end users see in the date control."""
    start = str((period or {}).get("start") or "")[:10]
    end = inclusive_end(period)
    return f"{start} 至 {end}（含）" if start and end else f"{start} 至 {end}"


def parse_period(text: str, today: date) -> dict[str, str] | None:
    """解析自然语言期间；解析不出返回 None（不猜、不抛）。"""
    t = str(text or "")
    if not t:
        return None

    # —— 绝对形式优先 ——
    m = _MONTH_RANGE_RE.search(t)
    if m:
        year, m1, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= m1 <= 12 and 1 <= m2 <= 12 and m1 <= m2:
            return _pack(date(year, m1, 1), _add_months(date(year, m2, 1), 1))
        return None
    m = _QUARTER_RE.search(t)
    if m:
        year, q = int(m.group(1)), int(m.group(2))
        return _pack(date(year, (q - 1) * 3 + 1, 1), date(year + 1, 1, 1) if q == 4 else date(year, q * 3 + 1, 1))
    m = _MONTH_ABS_RE.search(t)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            start = date(year, month, 1)
            return _pack(start, _add_months(start, 1))
        return None
    m = _MONTH_PLAIN_RE.search(t)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12:
            start = date(year, month, 1)
            return _pack(start, _add_months(start, 1))
        return None

    # —— 裸月份/裸月区间（不带年份 → 当年）——
    m = _MONTH_BARE_RANGE_RE.search(t)
    if m:
        m1, m2 = int(m.group(1)), int(m.group(2))
        if 1 <= m1 <= 12 and 1 <= m2 <= 12 and m1 <= m2:
            return _pack(
                date(today.year, m1, 1), _add_months(date(today.year, m2, 1), 1)
            )
        return None
    m = _MONTH_BARE_RE.search(t)
    if m:
        month = int(m.group(1))
        if 1 <= month <= 12:
            start = date(today.year, month, 1)
            return _pack(start, _add_months(start, 1))
        return None

    # —— 相对形式 ——
    this_month = _first_of_month(today)
    if "本月" in t or "这个月" in t or "当月" in t:
        return _pack(this_month, _add_months(this_month, 1))
    if "上月" in t or "上个月" in t:
        start = _add_months(this_month, -1)
        return _pack(start, this_month)
    if "今年" in t:
        return _pack(date(today.year, 1, 1), date(today.year + 1, 1, 1))
    if "去年" in t:
        return _pack(date(today.year - 1, 1, 1), date(today.year, 1, 1))
    q_start_month = (today.month - 1) // 3 * 3 + 1
    if "本季度" in t or "本季" in t:
        start = date(today.year, q_start_month, 1)
        return _pack(start, _add_months(start, 3))
    if "上季度" in t or "上季" in t:
        start = _add_months(date(today.year, q_start_month, 1), -3)
        return _pack(start, _add_months(start, 3))
    m = _RECENT_N_RE.search(t)
    if m:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else _CN_NUM.get(raw, 0)
        if n >= 1:
            start = _add_months(this_month, -(n - 1))
            return _pack(start, _add_months(this_month, 1))
    return None
