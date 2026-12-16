"""extract 结果读取。

实测事实（见 ``docs/FORMAT.md``）：

- 标量 extract 结果写入 ``results.final``：每行 ``name=value``，后跟空行；
- 带 ``outfile=`` 的曲线 extract 写成 ``.dat``：4 行头 + 两列数据，
  ``no.header`` 时只有两列；实验数据 ``.exp`` 与 ``.dat`` 同构（实测
  aniiex04_1.exp / sicex04_0.exp），复用同一个解析器；
- ``.log`` 文件里**没有** extract 结果。

因此这里按 ``results.final`` → ``.dat`` → stdout 的顺序取，且 stdout 只在
能对上 deck 里声明的 extract 名称时才采信，避免误抓普通输出。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .runner import tail_text

_RESULT_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.\- ]*?)\s*=\s*(\S+)\s*$")
_DAT_HEADER_RE = re.compile(r"^\s*(\d+)\s+2\s+2\s*$")
_EXTRACT_NAME_RE = re.compile(r'extract\s+.*?name\s*=\s*"([^"]+)"', re.IGNORECASE)


@dataclass
class ScalarResult:
    name: str
    value: float
    source: str

    def as_dict(self) -> dict:
        return {"name": self.name, "value": self.value, "source": self.source}


@dataclass
class CurveResult:
    name: str
    x_label: str
    y_label: str
    x: np.ndarray
    y: np.ndarray
    source: str

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "x_label": self.x_label,
            "y_label": self.y_label,
            "points": int(self.x.size),
            "source": self.source,
        }


@dataclass
class ExtractResult:
    scalars: list[ScalarResult] = field(default_factory=list)
    curves: list[CurveResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def scalar_map(self) -> dict[str, float]:
        return {item.name: item.value for item in self.scalars}

    def as_dict(self) -> dict:
        return {
            "scalars": [s.as_dict() for s in self.scalars],
            "curves": [c.as_dict() for c in self.curves],
            "notes": list(self.notes),
        }


def read_results_final(path: Path) -> tuple[list[ScalarResult], list[str]]:
    """解析 ``results.final``；同名条目保留最后一次（追加写）。"""
    notes: list[str] = []
    latest: dict[str, float] = {}
    order: list[str] = []
    try:
        text = path.read_text(encoding="latin-1", errors="replace")
    except OSError as error:
        return [], [f"读取 {path.name} 失败: {error}"]

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _RESULT_LINE_RE.match(stripped)
        if not match:
            continue
        name, raw = match.group(1).strip(), match.group(2)
        try:
            value = float(raw)
        except ValueError:
            notes.append(f"{path.name}: 无法解析的条目 {stripped[:60]}")
            continue
        if name not in latest:
            order.append(name)
        latest[name] = value

    return [ScalarResult(name, latest[name], path.name) for name in order], notes


def read_dat_curve(path: Path) -> tuple[CurveResult | None, list[str]]:
    """解析 ``outfile=`` 写出的两列曲线文件。"""
    notes: list[str] = []
    try:
        lines = path.read_text(encoding="latin-1", errors="replace").splitlines()
    except OSError as error:
        return None, [f"读取 {path.name} 失败: {error}"]

    if not lines:
        return None, [f"{path.name}: 空文件"]

    title = lines[0].strip()
    start = 0
    x_label, y_label = "x", "y"
    name = path.stem

    if len(lines) > 3 and _DAT_HEADER_RE.match(lines[1]):
        start = 4
        x_label = lines[2].strip() or "x"
        y_label = lines[3].strip() or "y"
        name = f"{y_label} vs {x_label}"
    elif " vs " in title:
        notes.append(f"{path.name}: 头部不完整，按无头两列处理")
        start = 0

    rows: list[tuple[float, float]] = []
    for index, line in enumerate(lines[start:], start + 1):
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except ValueError:
            notes.append(f"{path.name}:{index}: 跳过非数值行")
            continue

    if not rows:
        return None, notes + [f"{path.name}: 没有可解析的数据行"]

    array = np.asarray(rows, dtype=float)
    return CurveResult(name=name, x_label=x_label, y_label=y_label,
                       x=array[:, 0], y=array[:, 1],
                       source=path.name), notes


def read_stdout_scalars(
    path: Path,
    expected_names: set[str],
) -> tuple[list[ScalarResult], list[str]]:
    """从 stdout 末尾抓 ``name=value``，仅采信 deck 里声明过的名字。"""
    if not expected_names:
        return [], []
    text = tail_text(path)
    found: dict[str, float] = {}
    for line in text.splitlines():
        stripped = line.strip()
        match = _RESULT_LINE_RE.match(stripped)
        if not match:
            continue
        name = match.group(1).strip()
        if name not in expected_names:
            continue
        try:
            found[name] = float(match.group(2))
        except ValueError:
            continue
    return [ScalarResult(name, value, "stdout") for name, value in found.items()], []


def read_extract(
    case_dir: Path,
    *,
    deck_path: Path | None = None,
    stdout_path: Path | None = None,
) -> ExtractResult:
    """汇总一个案例目录里的 extract 结果。"""
    result = ExtractResult()

    final_path = case_dir / "results.final"
    if final_path.is_file():
        scalars, notes = read_results_final(final_path)
        result.scalars.extend(scalars)
        result.notes.extend(notes)
    else:
        result.notes.append("未找到 results.final（可能没有标量 extract，或未被写出）")

    curve_files = sorted(
        [*case_dir.glob("*.dat"), *case_dir.glob("*.exp")],
        key=lambda path: path.name,
    )
    for curve_path in curve_files:
        curve, notes = read_dat_curve(curve_path)
        result.notes.extend(notes)
        if curve is not None:
            result.curves.append(curve)

    if stdout_path is not None and stdout_path.is_file():
        expected: set[str] = set()
        if deck_path is not None and deck_path.is_file():
            text = deck_path.read_text(encoding="latin-1", errors="replace")
            expected = set(_EXTRACT_NAME_RE.findall(text))
        if expected:
            scalars, notes = read_stdout_scalars(stdout_path, expected)
            result.notes.extend(notes)
            known = {item.name for item in result.scalars}
            result.scalars.extend(item for item in scalars if item.name not in known)

    return result
