"""结果回读：extract 标量优先，其次曲线与云图。

原则（DESIGN.md §3.5/§9.2）：**官方 extract 的结果优先于 Python 重算**；
Python 只做忠实解析与带出处的派生——每个数值都是信封，可回到
文件、hash、信号、参数与假设。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..errors import SilvacoError
from ..fields import STRUCTURE_FIELDS
from ..log import read_curves
from ..metrics import recipes as recipe_mod
from ..models import CurveSet, Structure
from ..render import render_curves, render_field, render_materials
from ..structure import read_structure
from .extract import ExtractResult, read_extract
from .record import ExperimentRecord, InputRef, RecordStore, ValueEnvelope, sha256_of
from .workspace import CaseWorkspace

#: 电极电流码族（20..23），用作默认纵轴
_CURRENT_CODES = (20, 21, 22, 23)
#: 默认云图字段：净掺杂优先
_DEFAULT_FIELDS = (115, 100, 149, 124)


@dataclass
class Collected:
    extract: ExtractResult
    curves: CurveSet | None = None
    structure: Structure | None = None
    pngs: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _newest(directory: Path, pattern: str) -> Path | None:
    # rglob：分段执行的产物在 stages/<nn>-<sim>/ 子目录里
    files = sorted(directory.rglob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def default_xy(curve_set: CurveSet) -> tuple[int, tuple[int, ...]]:
    """给一个合理默认：横轴取电极电压，纵轴取电极电流。"""
    codes = curve_set.codes
    x_code = 2 if 2 in codes else (61 if 61 in codes else codes[0])
    y_codes = tuple(code for code in _CURRENT_CODES if code in codes and code != x_code)
    if not y_codes:
        y_codes = tuple(code for code in codes if code != x_code)[:2]
    return x_code, y_codes


def default_field(structure: Structure) -> int:
    for code in _DEFAULT_FIELDS:
        if structure.has(code):
            return code
    return structure.field_codes[0]


def curve_metrics(curve_set: CurveSet) -> list[dict]:
    """曲线的基础统计。

    **这不是 extract 的替代品**：``extract`` 语句由 DeckBuild 解释，而我们的
    执行路径直接调用 ``silvaco.exe <app>``，实测 extract 被静默忽略。这里只给
    客观的极值/端点，不计算阈值电压之类的物理量——那属于 skill 层的判断。
    """
    metrics: list[dict] = []
    for signal in curve_set.signals:
        values = signal.values
        if values.size == 0:
            continue
        metrics.append(
            {
                "code": signal.code,
                "name": signal.name,
                "unit": signal.unit,
                "source": "statistic",
                "points": int(values.size),
                "min": float(values.min()),
                "max": float(values.max()),
                "first": float(values[0]),
                "last": float(values[-1]),
                "argmin": int(values.argmin()),
                "argmax": int(values.argmax()),
            }
        )
    return metrics


def compute_values(
    curves: CurveSet | None,
    structure: Structure | None,
    *,
    deck_text: str | None = None,
    deck_path: str | None = None,
    curve_sha256: str | None = None,
    structure_sha256: str | None = None,
    deck_sha256: str | None = None,
) -> list[ValueEnvelope]:
    """对可用数据运行已注册配方，返回结果信封。

    输入缺失或适用性检查不通过时，对应配方返回 ``verification=failed``
    的信封（带原因），不影响其它配方。
    """
    envelopes: list[ValueEnvelope] = []

    if curves is not None and curves.points > 0:
        voltage_code = next((c for c in (2, 3, 4, 5) if c in curves.codes), None)
        current_code = next((c for c in (20, 21, 22, 23) if c in curves.codes), None)
        if voltage_code is not None and current_code is not None:
            refs = [
                InputRef(file=str(curves.source), sha256=curve_sha256 or "",
                         signal=voltage_code),
                InputRef(file=str(curves.source), sha256=curve_sha256 or "",
                         signal=current_code),
            ]
            envelopes.append(recipe_mod.run_diode_ideality(
                curves.signal(voltage_code).values,
                curves.signal(current_code).values,
                refs,
            ))

    if structure is not None:
        str_ref = InputRef(file=str(structure.source), sha256=structure_sha256 or "")
        envelopes.append(recipe_mod.run_si_consumption(structure, [str_ref]))
        if deck_text:
            envelopes.append(recipe_mod.run_deal_grove(
                structure, [str_ref],
                deck_text=deck_text,
                deck_path=deck_path,
                deck_sha256=deck_sha256,
            ))

    return envelopes


def collect_results(
    case_dir: Path,
    *,
    deck_path: Path | None = None,
    stdout_path: Path | None = None,
    x_code: int | None = None,
    y_codes: tuple[int, ...] | None = None,
    field_code: int | None = None,
    render: bool = True,
    dpi: int = 150,
) -> Collected:
    case_dir = Path(case_dir)
    collected = Collected(extract=read_extract(
        case_dir, deck_path=deck_path, stdout_path=stdout_path
    ))

    log_path = _newest(case_dir, "*.log")
    if log_path is not None:
        try:
            collected.curves = read_curves(log_path)
        except SilvacoError as error:
            collected.notes.append(f"曲线读取失败: {error}")
    else:
        collected.notes.append("未找到 .log 曲线文件")

    str_path = _newest(case_dir, "*.str")
    if str_path is not None:
        try:
            collected.structure = read_structure(str_path)
        except SilvacoError as error:
            collected.notes.append(f"结构读取失败: {error}")
    else:
        collected.notes.append("未找到 .str 结构文件")

    if not render:
        return collected

    workspace = CaseWorkspace(case_dir)
    workspace.results.mkdir(parents=True, exist_ok=True)
    if collected.curves is not None and collected.curves.points > 0:
        chosen_x = x_code if x_code is not None else default_xy(collected.curves)[0]
        chosen_y = y_codes if y_codes else default_xy(collected.curves)[1]
        try:
            data = render_curves(collected.curves, chosen_x, list(chosen_y), dpi=dpi)
        except (ValueError, KeyError) as error:
            collected.notes.append(f"曲线出图失败: {error}")
        else:
            target = workspace.results / "curves.png"
            target.write_bytes(data)
            collected.pngs.append({
                "kind": "curves", "path": str(target), "bytes": len(data),
                "x_code": chosen_x, "y_codes": list(chosen_y),
            })

    if collected.structure is not None:
        # 材料结构图：工艺仿真（如鸟嘴剖面）的主要输出形态
        distinct_materials = set(collected.structure.region_materials.values())
        if len(distinct_materials) > 1:
            try:
                data = render_materials(collected.structure, dpi=dpi)
            except (ValueError, SilvacoError) as error:
                collected.notes.append(f"材料图出图失败: {error}")
            else:
                target = workspace.results / "materials.png"
                target.write_bytes(data)
                collected.pngs.append({
                    "kind": "materials", "path": str(target), "bytes": len(data),
                })
        else:
            # 单材料结构（刻蚀/剥离终态常见）：不静默跳过，让调用方能区分
            # "策略跳过"与"出图失败"，并知道该看区域/字段图
            collected.notes.append(
                "材料图跳过：结构只有单一材料（区域图/字段图可见形貌）"
            )

        known_fields = [
            code for code in collected.structure.field_codes
            if code in STRUCTURE_FIELDS and code != 513
        ]
        if known_fields:
            chosen_field = (
                field_code if field_code is not None else default_field(collected.structure)
            )
            try:
                data = render_field(collected.structure, chosen_field, dpi=dpi)
            except (ValueError, SilvacoError) as error:
                collected.notes.append(f"云图出图失败: {error}")
            else:
                target = workspace.results / f"field-{chosen_field}.png"
                target.write_bytes(data)
                collected.pngs.append({
                    "kind": "field", "path": str(target), "bytes": len(data),
                    "code": chosen_field,
                })
        else:
            collected.notes.append(
                "未发现已收录的场量码（Athena 场量编号与 Atlas 不同，码表待补充），"
                "仅输出材料结构图"
            )

    return collected


def summarize(collected: Collected, case_dir: Path) -> dict:
    payload: dict = {
        "case_dir": str(case_dir),
        "extract": collected.extract.as_dict(),
        "pngs": collected.pngs,
        "notes": collected.notes,
    }
    if collected.curves is not None:
        payload["curves"] = {
            "source": str(collected.curves.source),
            "points": collected.curves.points,
            "electrodes": list(collected.curves.electrodes),
            "signals": [
                {"code": s.code, "name": s.name, "unit": s.unit,
                 "confidence": s.confidence}
                for s in collected.curves.signals
            ],
            "unknown_codes": list(collected.curves.unknown_codes),
            "skipped_rows": collected.curves.skipped_rows,
            "diagnostics": list(collected.curves.diagnostics),
        }
        payload["metrics"] = curve_metrics(collected.curves)
    if collected.structure is not None:
        payload["structure"] = {
            "source": str(collected.structure.source),
            "nodes": collected.structure.node_count,
            "triangles": collected.structure.triangle_count,
            "electrodes": dict(collected.structure.electrodes),
            "fields": [
                {"code": code} for code in collected.structure.field_codes
            ],
        }
    return payload
