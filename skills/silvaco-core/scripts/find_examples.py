#!/usr/bin/env python
"""在 Silvaco 示例库里检索 deck（只读）。

第一版是 skill 内的脚本，不产品化为 MCP 工具（DESIGN §10.3 不重造手册检索）。
用法::

    python find_examples.py --solver athena
    python find_examples.py --statement polish --solver athena
    python find_examples.py --keyword "soft polish" --limit 10

路径解析优先级：``--root`` > ``SILVACO_EXAMPLES`` > ``SILVACO_HOME/examples``
> 常见安装路径自动探测。输出 JSON 对象（含 ``root`` / ``root_source`` /
``results``），示例库只读，本脚本不写任何文件。

退出码：0 = 有匹配；0 = 示例库存在但无匹配（stderr 提示）；2 = 示例库未找到/不可用。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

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


def resolve_root(cli_root: Path | None) -> tuple[Path | None, str]:
    """解析示例库根，返回 ``(候选路径, 来源)``；不保证路径存在。"""
    if cli_root is not None:
        return Path(cli_root), "arg"
    env_value = os.environ.get("SILVACO_EXAMPLES")
    if env_value:
        return Path(env_value), "env"
    try:
        from silvaco_mcp.config import resolve_examples_root
    except Exception:
        home = os.environ.get("SILVACO_HOME")
        if home:
            candidate = Path(home) / "examples"
            if candidate.is_dir():
                return candidate, "derived"
        return None, "missing"
    home = os.environ.get("SILVACO_HOME")
    return resolve_examples_root(install_root=Path(home) if home else None)


def _missing_message(root: Path | None, source: str) -> str:
    if root is not None:
        return (
            f"示例库路径不存在或不是目录: {root}（来源 {source}）；"
            "请用 --root 指定或设置 SILVACO_EXAMPLES=<examples 根>；"
            "缺失时新写 deck 需按 R4 提供参考 deck"
        )
    return (
        "未找到 Silvaco 示例库；请用 --root 指定或设置 SILVACO_EXAMPLES=<examples 根>；"
        "缺失时新写 deck 需按 R4 提供参考 deck"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检索 Silvaco 示例 deck（只读）")
    parser.add_argument("--root", type=Path, default=None,
                        help="示例库根目录（默认按 SILVACO_EXAMPLES > "
                             "SILVACO_HOME/examples > 自动探测）")
    parser.add_argument("--solver", default=None, help="按 go 目标过滤")
    parser.add_argument("--statement", action="append", default=[],
                        help="按语句首词过滤，可重复")
    parser.add_argument("--keyword", default=None, help="全文关键词")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--json", action="store_true", help="输出 JSON（默认）")
    args = parser.parse_args(argv)

    root, source = resolve_root(args.root)
    if root is None or not root.is_dir():
        message = _missing_message(root, source)
        print(json.dumps({
            "root": str(root) if root is not None else None,
            "root_source": source,
            "results": [],
            "error": message,
        }, ensure_ascii=False, indent=2))
        print(message, file=sys.stderr)
        return 2

    results = search(
        root,
        solver=args.solver,
        statements=tuple(args.statement),
        keyword=args.keyword,
        limit=args.limit,
    )
    payload: dict = {
        "root": str(root),
        "root_source": source,
        "results": results,
    }
    if not results:
        note = "示例库存在，但未匹配到任何 deck；可放宽筛选条件"
        payload["note"] = note
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print(note, file=sys.stderr)
        return 0
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
