"""P1-A 企业知识库构建器：只读 zsk 源 → 100 篇企业制度文档（云栖零售口径）。

输入（全部只读）：
  * D:/Program Files/AI/ZSK/zsk（12 类 100 份 .md + 清单_manifest.txt）
  * reports/enterprise-p0/doc-manifest.json（P0-A 冻结清单：sha256/版本/责任部门）
  * assets/enterprise-demo/vocabulary.yaml（术语/部门/系统口径）
  * assets/enterprise-demo/adjudications.yaml（ADJ-F01..ADJ-F13 裁决与替换规则）

输出：
  * assets/enterprise-demo/docs/*.md（100 篇；frontmatter 严格等于
    backend corpus.DocumentMeta 必需字段：doc_id/version/title/category/
    status/effective_range/applicability_event/read_scopes）
  * assets/enterprise-demo/manifest.json（doc_id/source_path/sha256/
    source_version/category/read_scopes/doc_type/裁决引用 + status）

红线：源目录只读；不覆盖 assets/reviewed-corpus/；正文文末溯源只写
相对路径 + sha256 + 源版本；历史会议纪要正文不改写（留候选区）。

用法：
  python scripts/build_enterprise_kb.py --zsk-root "D:/Program Files/AI/ZSK/zsk"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
BASE = REPO / "assets" / "enterprise-demo"
DOCS_OUT = BASE / "docs"
P0_MANIFEST = REPO / "reports" / "enterprise-p0" / "doc-manifest.json"
BACKEND_SRC = REPO / "backend" / "src"

CATEGORY_DIRS = [
    "人力资源", "财务报销", "信息安全", "行政办公", "产品技术", "合规法务",
    "会议纪要与决策", "培训材料", "销售客户", "研发流程", "质量测试", "入职与赋能",
]

# ADJ-F01：分类 → 唯一责任部门（培训类两份例外在 EXCEPTION_OWNERS）
CANON_OWNER = {
    "人力资源": "人力资源部",
    "财务报销": "财务部",
    "信息安全": "信息技术部（安全归口）",
    "行政办公": "行政部",
    "合规法务": "法务合规部",
    "培训材料": "人力资源部",
    "销售客户": "销售部（市场归口）",
    "研发流程": "研发中心",
    "质量测试": "质量保障部",
    "入职与赋能": "人力资源部",
    # 会议纪要与决策：召集部门即责任部门（历史记录不改写）
    "会议纪要与决策": "",
}
EXCEPTION_OWNERS = {
    "ZSK-TRN-072": ("人力资源部", "信息技术部（供稿）"),
    "ZSK-TRN-074": ("人力资源部", "研发中心（供稿）"),
}
ENG_KEYS = ("042_API", "044_微服务", "045_数据", "046_灰度", "047_监控", "050_性能", "051_灾备", "052_容器")


def canon_owner_for(doc_number: str, category: str, source_path: str) -> str:
    if doc_number in EXCEPTION_OWNERS:
        return EXCEPTION_OWNERS[doc_number][0]
    if category == "产品技术":
        return "研发中心" if any(k in source_path for k in ENG_KEYS) else "产品部"
    return CANON_OWNER[category]


# read_scopes：P1 权限建议（reports/enterprise-p0/doc-permissions.md），无 "*"
CATEGORY_SCOPES = {
    "人力资源": ["hr", "manager"],
    "财务报销": ["finance", "manager"],
    "信息安全": ["security", "employee"],
    "行政办公": ["employee", "ops"],
    "产品技术": ["tech"],
    "合规法务": ["legal", "manager"],
    "会议纪要与决策": ["manager"],
    "培训材料": ["employee"],
    "销售客户": ["ops", "manager"],
    "研发流程": ["tech"],
    "质量测试": ["tech"],
    "入职与赋能": ["employee", "hr"],
}
SCOPE_OVERRIDES = {
    "ZSK-FIN-013": ["employee", "finance", "manager"],
    "ZSK-FIN-014": ["employee", "finance", "manager"],
    "ZSK-FIN-019": ["finance"],
    "ZSK-FIN-020": ["finance"],
    "ZSK-SEC-023": ["employee", "security"],
    "ZSK-SEC-027": ["employee", "security"],
    "ZSK-SEC-029": ["employee", "security"],
    "ZSK-SEC-033": ["employee", "security"],
    "ZSK-SEC-026": ["security", "manager"],
    "ZSK-SEC-030": ["security", "manager"],
    "ZSK-SEC-031": ["security", "manager"],
    "ZSK-SEC-032": ["security", "manager"],
    "ZSK-SEC-034": ["security", "manager"],
    "ZSK-SEC-024": ["security", "ops"],
    "ZSK-SEC-025": ["security", "ops"],
    "ZSK-SEC-028": ["security", "ops"],
    "ZSK-ADM-037": ["ops", "manager"],
    "ZSK-ADM-040": ["ops", "manager"],
    "ZSK-PRD-049": ["tech", "security"],
    "ZSK-LEG-053": ["legal", "manager", "finance"],
    "ZSK-LEG-054": ["legal", "security", "manager"],
    "ZSK-LEG-055": ["legal", "security", "manager"],
    "ZSK-LEG-060": ["legal", "security", "manager"],
    "ZSK-MTG-061": ["manager", "tech"],
    "ZSK-MTG-065": ["manager", "tech"],
    "ZSK-MTG-069": ["manager", "tech"],
    "ZSK-MTG-064": ["manager", "security"],
    "ZSK-MTG-062": ["manager", "finance"],
    "ZSK-MTG-070": ["manager", "finance"],
    "ZSK-MTG-066": ["manager", "ops"],
    "ZSK-TRN-074": ["tech"],
    "ZSK-TRN-073": ["manager"],
    "ZSK-TRN-072": ["employee", "security"],
    "ZSK-SAL-081": ["ops", "manager", "finance"],
    "ZSK-SAL-084": ["ops", "manager", "finance"],
    "ZSK-RND-091": ["tech", "manager"],
    "ZSK-QA-093": ["tech", "manager"],
    "ZSK-QA-096": ["tech", "manager"],
    "ZSK-ONB-098": ["manager", "hr"],
    "ZSK-ONB-100": ["hr", "manager"],
}

APPLICABILITY_EVENT = {
    "人力资源": "员工在职事项",
    "财务报销": "费用与资金事项",
    "信息安全": "信息安全事项",
    "行政办公": "办公行政事项",
    "产品技术": "产品技术事项",
    "合规法务": "合规法务事项",
    "会议纪要与决策": "会议决议事项",
    "培训材料": "培训学习事项",
    "销售客户": "销售与客户事项",
    "研发流程": "研发过程事项",
    "质量测试": "质量测试事项",
    "入职与赋能": "入职与试用事项",
}


def build_transforms(meta: dict, doc_number: str) -> tuple[list, list]:
    """返回 (替换规则 [(pattern, repl, flags)], 适用裁决 id 列表)。"""
    rules: list = []
    adjs: list = []
    eff = meta["effective_date"]
    owner_old = meta["owner_dept"]
    cat = meta["category"]

    if doc_number.startswith("ZSK-MTG-"):
        # 历史会议纪要：正文一律不改写（含术语/日期绑定），只加裁决注记。
        if doc_number in {"ZSK-MTG-062", "ZSK-MTG-063", "ZSK-MTG-070"}:
            adjs.extend(["ADJ-F07", "ADJ-F08"])
        return rules, sorted(set(adjs))

    # ADJ-F11：术语统一（全局）
    rules.append((r"归口管理部门", "责任部门", 0))
    rules.append((r"归口部门", "责任部门", 0))
    adjs.append("ADJ-F11")
    # ADJ-F13：附则绑定日期（全局）
    rules.append((r"自生效之日起", f"自 {eff}（见文档元数据生效日期）起", 0))
    adjs.append("ADJ-F13")

    canon = canon_owner_for(doc_number, cat, meta["source_path"])
    if owner_old and owner_old != canon and not doc_number.startswith("ZSK-MTG-"):
        # ADJ-F01：错配部门整体替换（会议纪要除外——历史记录不改写）
        if doc_number in EXCEPTION_OWNERS:
            # 例外：只改归口语义，供稿关系在文首注记
            rules.append((re.escape(owner_old), canon, 0))
        else:
            rules.append((re.escape(owner_old), canon, 0))
        adjs.append("ADJ-F01")

    # ADJ-F02：月结口径唯一（P0 筛出 6 篇，P1 全文扫描补获 FIN-017/018 的「每月 1 日」变体）
    rules.append((r"每月\s*\d+\s*日前完成上月单据归档与付款", "每月 10 日前完成上月单据归档与付款", 0))
    if doc_number.startswith("ZSK-FIN-"):
        adjs.append("ADJ-F02")
    if doc_number.startswith("ZSK-SEC-") and doc_number != "ZSK-SEC-026":
        rules.append((
            r"发现异常须在\s*\d+\s*小时内上报[^，。；]*",
            "发现异常须在 4 小时内上报信息技术部（安全归口）；一经确认为安全事件，按 ZSK-SEC-026 于 1 小时内上报",
            0,
        ))
        adjs.append("ADJ-F03")
        adjs.append("ADJ-F04")
    if doc_number == "ZSK-SEC-026":
        adjs.append("ADJ-F04")
    # ADJ-F10：系统真源统一为文档协作平台知识库（vocabulary.systems 全局映射）
    rules.append((r"OA\s*系统知识库", "文档协作平台知识库", 0))
    adjs.append("ADJ-F10")
    if doc_number == "ZSK-SAL-083":
        rules.append((r"≤\s*2000\s*元", "≤ 800 元", 0))
        rules.append((r"超过\s*2000\s*元", "超过 800 元", 0))
        adjs.append("ADJ-F05")
    if doc_number == "ZSK-SAL-085":
        rules.append((r"超过\s*200\s*元", "超过 1500 元", 0))
        rules.append((r"质量保障部审核伙伴资质与合规", "法务合规部审核合规性与伙伴资质", 0))
        adjs.append("ADJ-F06")
    if doc_number == "ZSK-SAL-080":
        rules.append((r"行政部审核合规性与财务会签", "法务合规部审核合规性、财务部会签", 0))
        adjs.append("ADJ-F06")
    if doc_number == "ZSK-SAL-082":
        rules.append((r"研发中心评估可行性、财务会签", "法务合规部审核合规性、财务部会签", 0))
        adjs.append("ADJ-F06")
    if doc_number in {"ZSK-SEC-023", "ZSK-SEC-024", "ZSK-SEC-025", "ZSK-SEC-026"}:
        rules.append((r"安全委员会", "管理层（安全委员会待设立）", 0))
        adjs.append("ADJ-F09")
    if doc_number == "ZSK-SEC-025":
        rules.append((r"数据治理委员会", "管理层（数据治理委员会待设立）", 0))
    if doc_number == "ZSK-PRD-048":
        rules.append((r"技术委员会", "管理层（技术委员会待设立）", 0))
        adjs.append("ADJ-F09")

    if doc_number == "ZSK-ONB-098":
        rules.append((r"（一般\s*3\s*个月）", "（试用期以劳动合同约定为准，见 ZSK-HR-005）", 0))
        adjs.append("ADJ-F12")

    # —— K3（2026-11-11）补裁决 ADJ-F14..F20：同类不同值收敛 / 适用范围标注 ——
    if doc_number.startswith("ZSK-FIN-"):
        if doc_number != "ZSK-FIN-014":
            # F14/F15：差旅口径唯一真源 ZSK-FIN-014 —— 其余引用不各留数值
            # 引用写 doc_id、不复述标题 —— 复述标题会在检索里与真源争位
            # （K3 实测：9 篇复述标题后 kb-fin-014-material 被顶答 013/015/018）。
            rules.append((
                r"差旅交通凭票报销，市内交通单日上限 ¥\d+；住宿参照[^差]*?差标执行。",
                "差旅交通凭票报销；市内交通单日上限与住宿差标基准以 ZSK-FIN-014 为准。",
                0,
            ))
            rules.append((r"单日上限 ¥\d+，", "单日上限见 ZSK-FIN-014，", 0))
            rules.append((
                r"参照(成都|西安|广州|上海|深圳)差标执行",
                "参照 ZSK-FIN-014 差标执行",
                0,
            ))
            adjs.extend(["ADJ-F14", "ADJ-F15"])
        # F16：费用单笔审批阶梯唯一 ¥3000（真源 ZSK-FIN-013），含会签档复述句
        rules.append((
            r"单笔 ≤ ¥\d+ 由部门负责人审批；> ¥\d+ 须财务部会签并报分管副总",
            "单笔 ≤ ¥3000 由部门负责人审批；> ¥3000 须财务部会签并报分管副总",
            0,
        ))
        rules.append((r"超过 ¥\d+ 的单据由财务部会签", "超过 ¥3000 的单据由财务部会签", 0))
        rules.append((r"金额超过 ¥\d+ 的，核验", "金额超过 ¥3000 的，核验", 0))
        rules.append((r"超过 ¥\d+ 的由财务部会签并报分管副总", "超过 ¥3000 的由财务部会签并报分管副总", 0))
        adjs.append("ADJ-F16")
    if doc_number.startswith("ZSK-SAL-"):
        # F17（补 ADJ-F05 覆盖）：折扣阶梯唯一 ¥800（真源 ZSK-SAL-081）
        rules.append((r"折扣 ≤ \d+ 由销售负责人批", "折扣 ≤ 800 由销售负责人批", 0))
        adjs.append("ADJ-F17")
    if doc_number.startswith("ZSK-SEC-"):
        # F18：抽查样本量下限统一（取现行最大值，风险从严）
        rules.append((
            r"每季度抽取不少于 \d+ 份记录进行合规抽查",
            "每季度抽取不少于 30 份记录进行合规抽查",
            0,
        ))
        adjs.append("ADJ-F18")
    if doc_number.startswith("ZSK-LEG-"):
        # F19：保留期写明适用范围 —— 「所有记录」歧义改「本文件所辖记录」
        rules.append((r"所有记录存档不少于 (\d+) 年", r"本文件所辖记录存档不少于 \1 年", 0))
        adjs.append("ADJ-F19")
    if doc_number.startswith("ZSK-ADM-"):
        # F20：各流程 SLA 适用范围标注（数值保留）
        rules.append((
            r"审批链路不超过 (\d+) 个工作日",
            r"审批链路不超过 \1 个工作日（本流程适用）",
            0,
        ))
        adjs.append("ADJ-F20")

    if doc_number.startswith("ZSK-MTG-"):
        # 历史记录：仅注记，不改写正文
        for a in ("ADJ-F07", "ADJ-F08"):
            if doc_number in {"ZSK-MTG-062", "ZSK-MTG-063", "ZSK-MTG-070"}:
                adjs.append(a)
    return rules, sorted(set(adjs))


def transform_body(body: str, rules: list) -> str:
    for pattern, repl, _flags in rules:
        body = re.sub(pattern, repl, body)
    return body


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zsk-root", default="D:/Program Files/AI/ZSK/zsk")
    args = ap.parse_args()
    src = Path(args.zsk_root)
    p0 = json.loads(P0_MANIFEST.read_text(encoding="utf-8"))
    p0_by_path = {d["source_path"]: d for d in p0["docs"]}

    DOCS_OUT.mkdir(parents=True, exist_ok=True)
    out_manifest = []
    parse_failures = []
    candidate_docs = []

    for cat in CATEGORY_DIRS:
        for p in sorted((src / cat).glob("*.md")):
            rel = f"{cat}/{p.name}"
            m = p0_by_path.get(rel)
            if m is None:
                parse_failures.append((rel, "P0 manifest 缺失"))
                continue
            doc_number = m["doc_number"]
            text = p.read_text(encoding="utf-8")
            lines = text.splitlines()
            # 源结构：第1行标题、头部连续 > 元数据块、其后为正文。
            # 只在前 14 行内识别头部块，避免误吞正文里的引用块。
            header_end = 0
            for i, ln in enumerate(lines[:14]):
                if re.match(r"^>\s*[^：:]+[：:]\s*", ln):
                    header_end = i + 1
            body = "\n".join(lines[header_end:]).strip()
            rules, adjs = build_transforms(m, doc_number)
            body = transform_body(body, rules)
            canon = canon_owner_for(doc_number, cat, rel) or m["owner_dept"]

            is_meeting = doc_number.startswith("ZSK-MTG-")
            status = "candidate" if is_meeting else "active"
            scopes = SCOPE_OVERRIDES.get(doc_number, CATEGORY_SCOPES[cat])

            head_note = (
                f"责任部门：{canon}（2026-11-10 按 ADJ-F01 裁决修订）\n"
            )
            if doc_number in EXCEPTION_OWNERS:
                head_note += f"（培训归口：{EXCEPTION_OWNERS[doc_number][0]}，{EXCEPTION_OWNERS[doc_number][1]}）\n"
            if is_meeting:
                head_note = (
                    "> 裁决注记（2026-11-10）：本文为历史会议记录，正文不改写；"
                    "与唯一口径冲突的表述以 assets/enterprise-demo/adjudications.yaml 为准"
                    "（ADJ-F07 覆盖率、ADJ-F08 长账龄等）。本文留候选区（status=candidate）。\n"
                )

            provenance = (
                "\n---\n\n"
                f"> 来源溯源（只读引用）：zsk/{rel}｜源版本 {m['version']}｜"
                f"源 SHA256 {m['sha256']}｜裁决 {', '.join(adjs) if adjs else '无'}\n"
            )

            meta = {
                "doc_id": doc_number,
                "version": m["version"],
                "title": m["title"],
                "category": cat,
                "status": status,
                "effective_range": f"{m['effective_date']}/",
                "applicability_event": APPLICABILITY_EVENT[cat],
                "read_scopes": list(scopes),
            }
            fm = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
            out_text = f"---\n{fm}---\n{head_note}\n{body}\n{provenance}"
            out_path = DOCS_OUT / f"{doc_number}.md"
            out_path.write_text(out_text, encoding="utf-8")

            if is_meeting:
                candidate_docs.append((doc_number, "历史会议记录：正文不改写（ADJ-F07/F08 冲突留注记）"))

            out_manifest.append({
                "doc_id": doc_number,
                "source_path": rel,
                "sha256": m["sha256"],
                "source_version": m["version"],
                "category": cat,
                "read_scopes": list(scopes),
                "doc_type": m["doc_type"],
                "adjudications": adjs,
                "status": status,
                "generated_path": f"assets/enterprise-demo/docs/{doc_number}.md",
            })

    (BASE / "manifest.json").write_text(
        json.dumps(
            {
                "build": "P1-A 企业知识库（云栖零售口径）",
                "date": "2026-11-10",
                "source_root": "zsk（只读，见各文档文末溯源）",
                "counts": {"documents": len(out_manifest)},
                "docs": out_manifest,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )

    # 验证：corpus.build_document / parse_frontmatter 全量过检
    sys.path.insert(0, str(BACKEND_SRC))
    from aiyykf.knowledge.corpus import build_document, parse_frontmatter

    fail = list(parse_failures)
    cat_counts: dict = {}
    for d in sorted(DOCS_OUT.glob("*.md")):
        try:
            meta, body = parse_frontmatter(d.read_text(encoding="utf-8"), source=d.name)
            build_document(meta, body, source=d.name)
            cat_counts[meta["category"]] = cat_counts.get(meta["category"], 0) + 1
            if "*" in (meta.get("read_scopes") or []):
                fail.append((d.name, "read_scopes 含 *"))
        except Exception as exc:  # noqa: BLE001
            fail.append((d.name, str(exc)[:120]))

    print("generated:", len(out_manifest))
    print("parse_failures:", len(fail), fail[:5])
    print("category_counts:", json.dumps(cat_counts, ensure_ascii=True))
    print("candidate_docs:", len(candidate_docs))
    for c in candidate_docs:
        print("  candidate:", c[0], c[1])
    print("no_star_scopes:", all("*" not in d["read_scopes"] for d in out_manifest))
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
