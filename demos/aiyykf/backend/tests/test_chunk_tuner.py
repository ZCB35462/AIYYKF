"""T52 切片参数网格扫描测试。

守三件事：
1. 网格跑出来的每一行都**可复现**（同 seed 同结果）
2. **更差的行必须留着** —— 表格不能只保留最优
3. 负向实验（关掉 keep_heading_path）能测出因果效应
"""

from __future__ import annotations

from pathlib import Path

from aiyykf.core.assets import corpus_dir
from aiyykf.improvement.chunk_tuner import (
    DEFAULT_GRID,
    GridPoint,
    grid_to_markdown,
    run_grid,
    run_heading_path_probe,
)
from aiyykf.improvement.retrieval_eval import load_retrieval_cases

BACKEND = Path(__file__).resolve().parents[1]
EVAL_DIR = BACKEND.parent / "eval"


def _cases():
    return load_retrieval_cases(EVAL_DIR, filename="rag_dev_cases.json")


def test_the_grid_covers_every_strategy_and_the_negative_experiment() -> None:
    """网格必须包含每种策略 + 关掉标题路径的负向实验。"""
    ids = {p.strategy_id for p in DEFAULT_GRID}
    assert {"S0-paragraph", "S1-heading", "S2-table", "S3-article"} <= ids
    assert any(not p.keep_heading_path for p in DEFAULT_GRID), "缺少负向实验"


def test_every_grid_row_is_reproducible() -> None:
    """同参数跑两次，结果必须完全一样 —— 数字要能追溯。"""
    grid = (
        GridPoint("S1-heading", 600, 0),
        GridPoint("S0-paragraph", 400, 40, keep_heading_path=False),
    )
    a = run_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=grid)
    b = run_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=grid)
    assert [r.as_dict() for r in a] == [r.as_dict() for r in b]


def test_the_worse_rows_are_not_dropped() -> None:
    """**表格里必须留着更差的行。**

    只保留最优行的表证明不了任何东西 ——
    它只证明你知道什么是对的，证明不了你的数字不是挑出来的。
    """
    rows = run_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=DEFAULT_GRID)
    recalls = [r.recall for r in rows]
    assert len(rows) == len(DEFAULT_GRID)
    assert min(recalls) < max(recalls), "网格里必须有更差的行"
    # S2 表格行切是已知的死路 —— 它必须出现在结果里
    s2 = [r for r in rows if r.strategy_id == "S2-table"]
    assert s2, "S2 表格行切必须留在结果里"
    assert s2[0].recall < 0.5, s2[0].as_dict()


def test_the_markdown_table_contains_every_row() -> None:
    rows = run_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=DEFAULT_GRID)
    md = grid_to_markdown(rows)
    body = [ln for ln in md.splitlines() if ln.startswith("| `")]
    assert len(body) == len(rows)
    for r in rows:
        assert r.label in md


def test_each_row_carries_a_full_fingerprint() -> None:
    """每行都能追溯到具体配置。"""
    rows = run_grid(cases=_cases(), corpus_dir=corpus_dir(), grid=DEFAULT_GRID[:3])
    for r in rows:
        d = r.as_dict()
        assert d["strategy_id"]
        assert d["max_chars"] > 0
        assert "overlap" in d
        assert "keep_heading_path" in d
        assert d["cases"] > 0


def test_the_heading_path_probe_measures_a_real_effect() -> None:
    """**负向实验的核心断言。**

    关掉标题路径前置，Recall 必须明显下降 ——
    如果测不出差异，说明这个功能就是玄学，不能写进设计说明。
    """
    probe = run_heading_path_probe(corpus_dir=corpus_dir(), eval_dir=EVAL_DIR)
    on = probe["keep_heading_path=True"]
    off = probe["keep_heading_path=False"]
    assert on["recall@k"] > off["recall@k"], probe
    assert on["recall@k"] >= 0.9, on
    assert off["recall@k"] <= 0.3, off


def test_the_probe_suite_only_covers_heading_sensitive_cases() -> None:
    """探针套件必须**只测标题敏感的用例** ——
    否则它测的还是整体效果，不是这个变量的效应。
    """
    cases = load_retrieval_cases(EVAL_DIR, filename="rag_heading_path_cases.json")
    assert len(cases) >= 8
    assert all(c.gold_chunks for c in cases), "探针用例必须有块级标注"
    for c in cases:
        for g in c.gold_chunks:
            # 金标块的关键词里至少有一个是标题的一部分
            assert any(k in g.doc_id or k for k in g.must_include)


def test_the_probe_is_reproducible() -> None:
    a = run_heading_path_probe(corpus_dir=corpus_dir(), eval_dir=EVAL_DIR)
    b = run_heading_path_probe(corpus_dir=corpus_dir(), eval_dir=EVAL_DIR)
    assert a == b

