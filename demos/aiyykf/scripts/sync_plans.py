#!/usr/bin/env python3
"""把仓库里的计划文档单向同步到 master 归档目录。

为什么需要这个脚本
------------------
`docs/superpowers/plans/2026-10-17-aiyykf/`（master 目录）与
`demos/aiyykf/docs/plans/`（仓库）过去是同一批文件的两份手工副本，
两边都被编辑过，于是出现过一次「仓库旧版覆盖 master 新版」，
整整一节（T42b 数据模型对外供给）被静默丢失。

规则（从那次事故之后确立）：
  1. **仓库是唯一编辑源** —— 只在 `demos/aiyykf/docs/plans/` 里改计划。
  2. master 目录是**只读镜像** —— 由本脚本单向写出，不手工编辑。
  3. 每次同步写一份哈希清单；下次同步前先校验，
     若镜像文件被外部改动过（哈希对不上），**拒绝同步并报错**，
     而不是默默覆盖回去。

用法
----
    python scripts/sync_plans.py            # 同步 + 校验
    python scripts/sync_plans.py --check    # 只校验，不写入

退出码：0 成功；1 有外部改动或文件缺失，需人工确认。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PROJECT = REPO.parent.parent

SOURCE = REPO / "docs" / "plans"
MIRROR = PROJECT / "docs" / "superpowers" / "plans" / "2026-10-17-aiyykf"
MANIFEST = MIRROR / ".plans-sync-manifest.json"

# 只在仓库里有、master 目录不需要的辅助文件
NOT_MIRRORED = {"README.md"}

# plan-validation.json 是 verify_plan.py 在 **master 侧**运行后生成的报告，
# 数据方向是 镜像 → 源，与计划文档正相反。让它受守卫约束会在每次重新
# 校验后报"镜像被外部修改"，是假警报。故不纳入镜像清单。
GENERATED_IN_MIRROR = {"plan-validation.json"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mirrored_files() -> list[Path]:
    return sorted(
        p for p in SOURCE.iterdir()
        if p.is_file()
        and p.name not in NOT_MIRRORED
        and p.name not in GENERATED_IN_MIRROR
    )


def check() -> list[str]:
    """返回问题列表；空列表表示镜像与仓库一致。"""
    problems: list[str] = []
    if not SOURCE.is_dir():
        return [f"源目录不存在：{SOURCE}"]
    if not MIRROR.is_dir():
        return [f"镜像目录不存在：{MIRROR}"]

    manifest = {}
    if MANIFEST.exists():
        try:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            problems.append(f"清单损坏，无法解析：{MANIFEST}")
    previous = manifest.get("files", {})

    for src in mirrored_files():
        rel = src.name
        dst = MIRROR / rel
        if not dst.exists():
            problems.append(f"镜像缺失（将被补写）：{rel}")
            continue
        if rel in previous:
            if sha256(dst) != previous[rel]:
                problems.append(
                    f"镜像被外部修改，拒绝覆盖：{rel}\n"
                    f"    同步前哈希 {previous[rel][:12]} ≠ 当前 {sha256(dst)[:12]}\n"
                    f"    请先人工确认哪一版正确，再决定改仓库还是改镜像。"
                )
            elif sha256(dst) != sha256(src):
                problems.append(f"仓库与镜像不一致（将被同步）：{rel}")
        else:
            problems.append(f"镜像不在上次清单中（将被写入）：{rel}")

    # 镜像里多出来的文件：只提示，不删（master 目录还有个人学习文档）
    source_names = {p.name for p in mirrored_files()}
    for extra in sorted(MIRROR.glob("*.md")):
        if extra.name not in source_names and extra.name not in NOT_MIRRORED:
            if extra.name not in previous:
                continue  # master 独有的个人学习文档，正常
            if extra.name in GENERATED_IN_MIRROR:
                continue  # 由 verify_plan.py 在镜像侧生成，不受守卫约束
            problems.append(f"镜像多出仓库没有的文件：{extra.name}")

    return problems


def sync() -> list[str]:
    MIRROR.mkdir(parents=True, exist_ok=True)
    files = {}
    for src in mirrored_files():
        dst = MIRROR / src.name
        shutil.copyfile(src, dst)
        files[src.name] = sha256(dst)
    MANIFEST.write_text(
        json.dumps(
            {
                "source": str(SOURCE),
                "mirror": str(MIRROR),
                "files": files,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return files


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="只校验，不写入")
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="首次建立哈希清单：要求镜像与仓库当前完全一致，否则拒绝引导",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="镜像被外部修改时强制以仓库为准覆盖（仅在人工确认仓库版本正确后使用）",
    )
    args = parser.parse_args()

    if args.bootstrap:
        if MANIFEST.exists():
            print(f"清单已存在，无需引导：{MANIFEST}", file=sys.stderr)
            return 1
        mismatched = [
            src.name for src in mirrored_files()
            if not (MIRROR / src.name).exists()
            or sha256(MIRROR / src.name) != sha256(src)
        ]
        if mismatched:
            print("引导中止：镜像与仓库当前不一致，先解决差异", file=sys.stderr)
            for name in mismatched:
                print(f"  - {name}", file=sys.stderr)
            return 1
        files = sync()
        print(f"已建立清单并同步 {len(files)} 个文件 → {MIRROR}")
        return 0

    problems = check()
    blocking = [p for p in problems if "拒绝覆盖" in p or "缺失" in p and "将被补写" not in p]
    if blocking and not args.force:
        print("同步中止：镜像存在外部改动，需人工确认", file=sys.stderr)
        for p in blocking:
            print(f"  - {p}", file=sys.stderr)
        print(
            "\n确认仓库版本正确后，用 --force 以仓库为准覆盖镜像。",
            file=sys.stderr,
        )
        return 1
    if blocking and args.force:
        print("--force：忽略镜像外部改动，以仓库为准覆盖", file=sys.stderr)

    if args.check:
        if problems:
            print("镜像与仓库存在差异：")
            for p in problems:
                print(f"  - {p}")
            return 1
        print(f"镜像与仓库一致（{len(mirrored_files())} 个文件）")
        return 0

    files = sync()
    print(f"已同步 {len(files)} 个文件 → {MIRROR}")
    for p in problems:
        print(f"  · {p.splitlines()[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
