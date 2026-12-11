#!/usr/bin/env python
"""在 Silvaco 示例库里检索 deck（只读）。

第一版是 skill 内的脚本，不产品化为 MCP 工具（DESIGN §10.3 不重造手册检索）。
用法::

    python find_examples.py --solver athena
    python find_examples.py --statement polish --solver athena
    python find_examples.py --keyword "soft polish" --limit 10

输出 JSON（默认）或文本。示例是只读的，本脚本不写任何文件。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DEFAULT_ROOTS = (
    Path(r"C:\sedatools\examples"),
)

_GO = re.compile(r"(?im)^\s*go\s+(\w+)")


def read_deck(path: Path) -> str:
    return path.read_text(encoding="latin-1", errors="replace")


def go_targets(text: str) -> list[str]:
    return [item.lower() for item in _GO.findall(text)]


def search(
    root: Path,
    *,
    solver: str | None = None,
    statements: tuple[str, ...] = (),
    keyword: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """按求解器 / 语句 / 关键词过滤；三者同时给出时取交集。"""
    results: list[dict] = []
    if not root.is_dir():
        return results

    for path in sorted(root.rglob("*.in")):
        try:
            text = read_deck(path)
        except OSError:
            continue
        targets = go_targets(text)
        if solver and solver.lower() not in targets:
            continue

        hits: list[dict] = []
        for statement in statements:
            pattern = re.compile(
                rf"(?im)^\s*{re.escape(statement)}\b[^\n]*$"
            )
            for match in pattern.finditer(text):
                hits.append({
                    "statement": statement,
                    "line": text[: match.start()].count("\n") + 1,
                    "text": match.group(0).strip(),
                })
        if statements and not hits:
            continue
        if keyword and keyword.lower() not in text.lower():
            continue

        results.append({
            "path": str(path),
            "first_go": targets[0] if targets else None,
            "go_targets": sorted(set(targets)),
            "statements": hits[:5],
        })
        if len(results) >= limit:
            break
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检索 Silvaco 示例 deck（只读）")
    parser.add_argument("--root", type=Path, default=None,
                        help="示例库根目录（默认 C:\\sedatools\\examples）")
    parser.add_argument("--solver", default=None, help="按 go 目标过滤")
    parser.add_argument("--statement", action="append", default=[],
                        help="按语句首词过滤，可重复")
    parser.add_argument("--keyword", default=None, help="全文关键词")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认）")
    args = parser.parse_args(argv)

    root = args.root
    if root is None:
        root = next((item for item in DEFAULT_ROOTS if item.is_dir()), DEFAULT_ROOTS[0])

    results = search(
        root,
        solver=args.solver,
        statements=tuple(args.statement),
        keyword=args.keyword,
        limit=args.limit,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(main())
