"""Print the demo answer from the API response JSON (T44).

Kept as a separate file so the shell script does not need a heredoc: a
here-doc inside the script would break on shells that re-encode it, and the
Chinese text has to be decoded as UTF-8.
"""

from __future__ import annotations

import json
import sys

# The answer is Chinese; on a Windows console the default encoding is the
# OEM codepage, which would mangle it or raise UnicodeEncodeError.
# Reconfigure stdout so the text always comes out as UTF-8.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, OSError):  # pragma: no cover - very old/odd runtimes
    pass


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: print_demo_answer.py <answer.json>", file=sys.stderr)
        return 2
    try:
        with open(sys.argv[1], encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"could not read the answer: {exc}", file=sys.stderr)
        return 1

    answer = (data.get("answer") or "").strip()
    if not answer:
        print("(empty answer)", file=sys.stderr)
        return 1
    print("  " + answer[:600])

    # Be explicit when the answer came from the scripted stub: a demo that
    # silently looks real is worse than one that says it was not.
    if data.get("used_stub_model"):
        print(
            "  [!] 本次回答来自脚本化 stub —— 未配置模型密钥，Agent 没有真的推理。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
