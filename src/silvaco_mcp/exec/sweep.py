"""参数扫描：显式点列表 → 逐点 deck + 计划文件。

设计要点（DESIGN §3.8）：

- **点集由调用方显式给出**：不做笛卡尔积、不内置任何默认点集（CMP 的 12 点
  是测试条件，不是通用默认值）。笛卡尔积最多由调用方自己先生成。
- **改写是声明式的**：只替换调用方点名的 ``key=value``；每处改动记
  :class:`~silvaco_mcp.exec.pipeline.Transformation`（原文 / 注入 / 理由），
  原 deck 的 sha256 入计划。约束是"不许暗中改"，不是"不许改"。
- **输出名必须互不覆盖，且只能是纯文件名**：Athena 对带目录的
  ``structure outf=`` 不报错（日志照常回显、退出码 0），但文件不会写出——
  而运行器的成功判定是"退出码 0 + 无失败签名"，会把这种情况判成 done。
  见 ``docs/FORMAT.md`` §4.7。
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from pathlib import Path

from ..config import Settings
from .pipeline import Transformation
from .record import sha256_of
from .workspace import slugify

#: 点名只允许这些字符：它同时进目录名、deck 文件名与案例名
POINT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
#: 输出语句：structure/save 上的 outf=/outfile=
_OUTPUT_RE = re.compile(
    r"\b(?:outf|outfile)\s*=\s*(\"[^\"]*\"|'[^']*'|\S+)", re.IGNORECASE
)
_OUTPUT_KEYWORDS = frozenset({"structure", "save"})
#: 任意 key=value（用于"键不存在"时给出 deck 里的实际写法）
_ASSIGN_RE = re.compile(r"\b([A-Za-z_][\w.]*)\s*=")


class SweepError(Exception):
    """计划阶段可预期的输入问题（参数不存在、输出名无法判定等）。"""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("latin-1", "replace")).hexdigest()


def _format_value(value) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _replace_param(
    text: str, key: str, value
) -> tuple[str, list[Transformation]]:
    """把 deck 里所有 ``key=...`` 的值替换成 ``value``。

    只在赋值右侧动刀，其余字符逐字保留——评测方两次都用"去掉被扫描行后
    diff 为空"核对过，这条必须成立。找不到键时报错并列出 deck 里的实际写法。
    """
    pattern = re.compile(
        rf"(?<![\w.]){re.escape(key)}\s*=\s*(\"[^\"]*\"|'[^']*'|\S+)"
    )
    formatted = _format_value(value)
    lines = text.splitlines()
    changes: list[Transformation] = []
    matches = 0

    for index, line in enumerate(lines, 1):
        stripped = line.lstrip()
        if stripped.startswith("#") or stripped.startswith("*"):
            continue
        new_line = line
        offset = 0
        for match in pattern.finditer(line):
            start, end = match.span(1)
            new_line = (
                new_line[: start + offset]
                + formatted
                + new_line[end + offset:]
            )
            offset += len(formatted) - (end - start)
            matches += 1
        if new_line != line:
            changes.append(Transformation(
                kind="param",
                at_line=index,
                original=line.strip(),
                injected=new_line.strip(),
                reason=f"扫描参数 {key}={formatted}",
            ))
            lines[index - 1] = new_line

    if matches == 0:
        known = sorted(set(_ASSIGN_RE.findall(text)))
        hint = ", ".join(known[:20]) if known else "（没有 key=value 形式的赋值）"
        raise SweepError(
            f"参数 {key!r} 未在 deck 中找到；deck 中出现的键有: {hint}"
        )
    return "\n".join(lines), changes


def _rewrite_outputs(text: str, point_name: str) -> tuple[str, list[Transformation]]:
    """给每点的结构输出改一个互不覆盖的**纯文件名**。

    规则：``<原 stem>_<点名><原后缀>``。原文件名带目录时一并剥掉目录——
    Athena 只认纯文件名，带目录会静默丢文件。
    """
    lines = text.splitlines()
    changes: list[Transformation] = []
    rewrites = 0

    for index, line in enumerate(lines, 1):
        tokens = line.split()
        if not tokens or tokens[0].lower() not in _OUTPUT_KEYWORDS:
            continue
        match = _OUTPUT_RE.search(line)
        if not match:
            continue
        original_name = match.group(1).strip("\"'")
        path = Path(original_name)
        new_name = f"{path.stem}_{point_name}{path.suffix or '.str'}"
        new_line = line[: match.start(1)] + new_name + line[match.end(1):]
        changes.append(Transformation(
            kind="output-name",
            at_line=index,
            original=line.strip(),
            injected=new_line.strip(),
            reason=(
                f"输出名改为纯文件名 {new_name}"
                if Path(original_name).name == original_name
                else f"输出名剥掉目录并改为纯文件名 {new_name}"
                "（Athena 不认带目录的结构输出，带目录会静默丢文件）"
            ),
        ))
        lines[index - 1] = new_line
        rewrites += 1

    if rewrites == 0:
        raise SweepError(
            "deck 中没有 structure/save 的 outf= 输出语句，无法为多点生成"
            "互不覆盖的产物名；请先在 deck 里加 structure outfile=<名>.str"
        )
    return "\n".join(lines), changes


def build_sweep_plan(
    *,
    deck_text: str,
    deck_name: str,
    points: list[dict],
    case: str,
    sweep_id: str,
    budget: dict,
) -> dict:
    """构造计划（不落盘）。``points`` 元素为 ``{"name", "params"}``。"""
    if not points:
        raise SweepError("points 不能为空：点集必须由调用方显式给出")
    if not POINT_NAME_RE.match(case):
        raise SweepError(f"案例名 {case!r} 含非法字符（只允许字母数字 . _ -）")

    seen: set[str] = set()
    built: list[dict] = []
    for spec in points:
        if not isinstance(spec, dict):
            raise SweepError("每个点必须是对象：{\"name\": ..., \"params\": {...}}")
        name = str(spec.get("name") or "").strip()
        if not name or not POINT_NAME_RE.match(name):
            raise SweepError(
                f"点名 {name!r} 含非法字符（只允许字母数字 . _ -，且不能为空）"
            )
        if name in seen:
            raise SweepError(f"点名重复: {name}")
        seen.add(name)

        params = spec.get("params")
        if not isinstance(params, dict) or not params:
            raise SweepError(f"点 {name} 的 params 必须是非空对象")

        text = deck_text
        transformations: list[Transformation] = []
        for key, value in params.items():
            text, changes = _replace_param(text, key, value)
            transformations.extend(changes)
        text, changes = _rewrite_outputs(text, name)
        transformations.extend(changes)
        if not text.endswith("\n"):
            text += "\n"

        built.append({
            "name": name,
            "params": dict(params),
            "case_name": slugify(f"{sweep_id}-{name}"),
            "deck_name": deck_name,
            "deck_text": text,
            "transformations": [item.as_dict() for item in transformations],
        })

    return {
        "sweep_id": sweep_id,
        "case": case,
        "created_at": time.time(),
        "source": {"name": deck_name, "sha256": _sha256_text(deck_text)},
        "points": built,
        "budget": dict(budget),
    }


def write_sweep_plan(plan: dict, settings: Settings) -> Path:
    """落盘：``sweeps/<id>/plan.json`` + ``points/<点名>/<deck>``。

    返回 ``plan.json`` 路径；每份 deck 的实际 sha256 写回计划。
    """
    sweep_dir = settings.sweep_dir(plan["sweep_id"])
    sweep_dir.mkdir(parents=True, exist_ok=True)

    serializable = {
        key: value for key, value in plan.items() if key != "points"
    }
    serializable["points"] = []
    for point in plan["points"]:
        deck_path = sweep_dir / "points" / point["name"] / point["deck_name"]
        deck_path.parent.mkdir(parents=True, exist_ok=True)
        deck_path.write_text(point["deck_text"], encoding="latin-1")
        entry = {key: value for key, value in point.items() if key != "deck_text"}
        entry["deck"] = str(deck_path.relative_to(sweep_dir)).replace("\\", "/")
        entry["deck_sha256"] = sha256_of(deck_path)
        point["deck"] = entry["deck"]
        point["deck_sha256"] = entry["deck_sha256"]
        serializable["points"].append(entry)

    plan_path = sweep_dir / "plan.json"
    plan_path.write_text(
        json.dumps(serializable, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return plan_path


def load_sweep_plan(sweep_id: str, settings: Settings) -> dict | None:
    path = settings.sweep_dir(sweep_id) / "plan.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def verify_sweep_plan(plan: dict, settings: Settings) -> list[str]:
    """重算每份 deck 的 sha256；返回不一致的点名（空 = 计划未被改动）。"""
    sweep_dir = settings.sweep_dir(plan["sweep_id"])
    changed: list[str] = []
    for point in plan["points"]:
        path = sweep_dir / point["deck"]
        if sha256_of(path) != point.get("deck_sha256"):
            changed.append(point["name"])
    return changed


def new_sweep_id() -> str:
    return uuid.uuid4().hex[:12]
