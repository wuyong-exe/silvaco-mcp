"""结果回读：extract 标量优先，其次曲线与云图。

原则（DESIGN.md §3.5/§9.2）：**官方 extract 的结果优先于 Python 重算**；
Python 只做忠实解析与带出处的派生——每个数值都是信封，可回到
文件、hash、信号、参数与假设。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..errors import SilvacoError
from ..fields import AC_FREQUENCY_CODE, AC_S_PARAMETER_CODES, STRUCTURE_FIELDS
from ..log import read_curves
from ..metrics import recipes as recipe_mod
from ..models import CurveSet, Structure
from ..render import render_curves, render_field, render_materials, render_profile_1d
from ..render.style import TONYPLOT_DPI
from ..structure import read_structure
from .check import parse_statements
from .extract import ExtractResult, read_extract
from .record import ExperimentRecord, InputRef, RecordStore, ValueEnvelope, sha256_of
from .workspace import CaseWorkspace

#: 电极电流码族（20..23），用作默认纵轴
_CURRENT_CODES = (20, 21, 22, 23)
#: 瞬态时间轴码（实测，LOG_EXACT 里是 Time）
TIME_CODE = 61
#: 默认云图字段：净掺杂优先
_DEFAULT_FIELDS = (115, 100, 149, 124)


@dataclass
class Collected:
    extract: ExtractResult
    curves: CurveSet | None = None
    structure: Structure | None = None
    pngs: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _select(
    case_dir: Path, pattern: str, requested: str | None
) -> tuple[Path | None, str | None]:
    """按名称选产物；未指名时取最新。返回 ``(路径, 问题说明)``。

    一个 deck 可以写出多个 ``.str``/``.log``（如"湿法段 + 干法段"合并 deck），
    只读"最新的那个"会让另一个结果无法取回，所以给出显式选择入口。
    """
    candidates = sorted(case_dir.rglob(pattern), key=lambda p: p.stat().st_mtime)
    if requested:
        matches = [path for path in candidates if path.name == requested]
        if matches:
            return matches[-1], None
        available = ", ".join(path.name for path in candidates) or "无"
        return None, f"指定的 {pattern} 文件 {requested} 不存在；可用: {available}"
    return (candidates[-1] if candidates else None), None


def default_xy(curve_set: CurveSet) -> tuple[int, tuple[int, ...]]:
    """给一个合理默认：DC 取电压-电流；AC 取频点-S；瞬态取时间-电流。

    AC 默认只取 S11/S21 的实部/虚部（码 40 作横轴）；全部 33 列画在
    一张图上没有可读性。缺 S 码时退回"除频点与 IV 之外的列"。

    瞬态必须有时轴码 61（Time）。**没有就报错，不拿首码冒充时间**：
    实测 47% 的瞬态日志没有码 61，而 `latchex02.log` 的首码是源电压，
    用它当时间轴会画出电压-电流曲线且看起来像 DC。
    """
    codes = curve_set.codes
    if curve_set.suspected_transient:
        raise ValueError(
            "日志疑似瞬态但缺少时间轴码 61（Time）；请用 x_code/--x 显式指定横轴"
        )
    if curve_set.analysis == "ac" and AC_FREQUENCY_CODE in codes:
        x_code = AC_FREQUENCY_CODE
        preferred = [
            code
            for name in ("S11", "S21")
            for code in AC_S_PARAMETER_CODES[name]
            if code in codes
        ]
        y_codes = tuple(preferred)
        if not y_codes:
            skip = {AC_FREQUENCY_CODE, *range(2, 8), *range(20, 28)}
            y_codes = tuple(code for code in codes if code not in skip)[:2]
        return x_code, y_codes
    if curve_set.analysis == "transient":
        if TIME_CODE not in codes:
            raise ValueError(
                "瞬态日志缺少时间轴码 61（Time）；请用 x_code/--x 显式指定横轴"
            )
        y_codes = tuple(code for code in _CURRENT_CODES if code in codes)
        if not y_codes:
            y_codes = tuple(code for code in codes if code != TIME_CODE)[:2]
        return TIME_CODE, y_codes
    x_code = 2 if 2 in codes else (61 if 61 in codes else codes[0])
    y_codes = tuple(code for code in _CURRENT_CODES if code in codes and code != x_code)
    if not y_codes:
        y_codes = tuple(code for code in codes if code != x_code)[:2]
    return x_code, y_codes


def default_field(structure: Structure) -> int:
    """挑一个信息量最大的字段。

    优先常用物理量（掺杂），其次"确实有变化"的已收录码，最后退回区域
    索引（513，分类色标）——工艺终态结构常常只剩形状可看，此时形貌本身
    就是结果。全常数场量（如全 0 的码）画出来是一张纯色图，没有信息。

    **无电极的多区域结构**（纯工艺输出）直接给区域索引：掺杂图在这类
    结构上常常整片均匀或只剩掩膜边界，形貌反而不易读（07keshi D11）；
    有电极的器件结构仍按掺杂优先。
    """
    known = [
        code for code in structure.field_codes
        if code in STRUCTURE_FIELDS and code != 513
    ]
    if (
        513 in structure.field_codes
        and not structure.electrodes
        and len(structure.region_materials) > 1
    ):
        return 513
    for code in _DEFAULT_FIELDS:
        if code in known:
            return code
    for code in known:
        values = structure.field(code)
        finite = values[np.isfinite(values)]
        if finite.size and float(finite.max()) != float(finite.min()):
            return code
    if 513 in structure.field_codes:
        return 513
    return structure.field_codes[0]


def _varies(values: np.ndarray) -> bool:
    finite = values[np.isfinite(values)]
    return bool(finite.size) and float(finite.max()) != float(finite.min())


def default_profile_code(structure: Structure) -> int:
    """1D 剖面的默认字段：掺杂类优先，不用区域索引。

    优先级：**有变化**的 72（受主）/ 71（施主）→ .str 自带 Q 标签里的
    掺杂物种（Boron/Arsenic/…，同样要求有变化）→ 第一个有变化的字段。
    ``diffus`` 生成的 1D 结构常带一条全零的 72，照抄优先级会画出一条
    零线（对数轴直接出不了图），所以"有变化"是硬条件。
    """
    for code in (72, 71):
        if structure.has(code) and _varies(structure.field(code)):
            return code
    for code, label in structure.code_labels.items():
        lowered = label.lower()
        if any(name in lowered for name in
               ("boron", "arsenic", "phosph", "indium", "antimony", "dopant")):
            if structure.has(code) and _varies(structure.field(code)):
                return code
    for code in structure.field_codes:
        if _varies(structure.field(code)):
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


def _has_oxidation(deck_text: str | None) -> bool:
    """deck 里是否有氧化/扩散类步骤（缩写 ``diffus`` / ``oxid`` 都算）。"""
    if not deck_text:
        return False
    statements, _ = parse_statements(deck_text)
    return any(
        statement.keyword.startswith(("diffus", "oxid")) for statement in statements
    )


def compute_values(
    curves: CurveSet | None,
    structure: Structure | None,
    *,
    deck_text: str | None = None,
    deck_path: str | None = None,
    curve_sha256: str | None = None,
    structure_sha256: str | None = None,
    deck_sha256: str | None = None,
    notes: list[str] | None = None,
) -> list[ValueEnvelope]:
    """对可用数据运行已注册配方，返回结果信封。

    输入缺失时对应配方返回 ``verification=failed`` 的信封（带原因），
    不影响其它配方。

    **不适用就不注册**：氧化类配方（消耗比、Deal-Grove）在刻蚀/注入等
    没有 ``diffuse``/``oxidize`` 的 deck 上必然失败，注册它们只会给每次
    正常读取带上两条 ``failed`` 噪音——按"适用性判定"跳过并在 ``notes``
    里说明原因，语义上比"失败"准确。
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

    if structure is not None and structure.dimension != 2:
        # 1D（Coord1D）/ 3D：氧化/面形配方按 2D 三角网格定义，不适用
        if notes is not None:
            if structure.dimension == 1:
                notes.append(
                    "1D 结构：氧化类/面形配方不适用，已跳过"
                    "（剖面指标用 profile1d 原语自算）"
                )
            else:
                notes.append(
                    "3D 结构：氧化类/面形配方按 2D 截面定义，不适用，已跳过"
                    "（切片需用 inspect --png --z-layer <n>；看摘要与材料分层统计）"
                )
    elif structure is not None:
        str_ref = InputRef(file=str(structure.source), sha256=structure_sha256 or "")
        if _has_oxidation(deck_text):
            envelopes.append(recipe_mod.run_si_consumption(structure, [str_ref]))
            if deck_text:
                envelopes.append(recipe_mod.run_deal_grove(
                    structure, [str_ref],
                    deck_text=deck_text,
                    deck_path=deck_path,
                    deck_sha256=deck_sha256,
                ))
        elif notes is not None:
            notes.append(
                "氧化类配方跳过：deck 中没有 diffuse/oxidize 语句"
                "（si-consumption / deal-grove 不适用，不是失败）"
            )

    return envelopes


def collect_results(
    case_dir: Path,
    *,
    deck_path: Path | None = None,
    stdout_path: Path | None = None,
    x_code: int | None = None,
    y_codes: tuple[int, ...] | None = None,
    field_code: int | None = None,
    structure_name: str | None = None,
    log_name: str | None = None,
    render: bool = True,
    dpi: int = TONYPLOT_DPI,
) -> Collected:
    case_dir = Path(case_dir)
    collected = Collected(extract=read_extract(
        case_dir, deck_path=deck_path, stdout_path=stdout_path
    ))

    deck_text: str | None = None
    if deck_path is not None and Path(deck_path).is_file():
        deck_text = Path(deck_path).read_text(encoding="latin-1", errors="replace")

    log_path, log_issue = _select(case_dir, "*.log", log_name)
    if log_issue:
        collected.notes.append(log_issue)
    if log_path is not None:
        try:
            collected.curves = read_curves(log_path, deck_text=deck_text)
        except SilvacoError as error:
            collected.notes.append(f"曲线读取失败: {error}")
    elif not log_issue:
        collected.notes.append("未找到 .log 曲线文件")

    str_path, str_issue = _select(case_dir, "*.str", structure_name)
    if str_issue:
        collected.notes.append(str_issue)
    if str_path is not None:
        try:
            collected.structure = read_structure(str_path)
        except SilvacoError as error:
            collected.notes.append(f"结构读取失败: {error}")
    elif not str_issue:
        collected.notes.append("未找到 .str 结构文件")

    if not render:
        return collected

    workspace = CaseWorkspace(case_dir)
    workspace.results.mkdir(parents=True, exist_ok=True)
    if collected.curves is not None and collected.curves.points > 0:
        chosen_x, chosen_y = x_code, y_codes
        if chosen_x is None or not chosen_y:
            try:
                default_x, default_y = default_xy(collected.curves)
            except ValueError as error:
                default_x = default_y = None
                if chosen_x is not None:
                    # 显式横轴仍可出图：不要报"跳过"，如实说明默认横轴被拒
                    collected.notes.append(
                        f"默认横轴被拒（{error}）；已按显式 x_code={chosen_x} 出图"
                    )
                    if not chosen_y:
                        # 纵轴退回电流码，不再依赖时间轴
                        chosen_y = tuple(
                            code for code in _CURRENT_CODES
                            if code in collected.curves.codes
                        ) or tuple(
                            code for code in collected.curves.codes
                            if code != chosen_x
                        )[:2]
                else:
                    collected.notes.append(f"曲线出图跳过: {error}")
            if default_x is not None:
                chosen_x = chosen_x if chosen_x is not None else default_x
                chosen_y = chosen_y or default_y
        if chosen_x is not None and chosen_y:
            try:
                data = render_curves(
                    collected.curves, chosen_x, list(chosen_y), dpi=dpi,
                    log_x=collected.curves.analysis == "ac",
                )
            except (ValueError, KeyError) as error:
                collected.notes.append(f"曲线出图失败: {error}")
            else:
                target = workspace.results / f"curves-{collected.curves.source.stem}.png"
                target.write_bytes(data)
                collected.pngs.append({
                    "kind": "curves", "path": str(target), "bytes": len(data),
                    "x_code": chosen_x, "y_codes": list(chosen_y),
                })

    if collected.structure is not None:
        if collected.structure.dimension == 1:
            _render_profile_1d_result(collected, workspace, field_code, dpi)
        elif collected.structure.dimension == 3:
            _report_structure_3d(collected)
        else:
            _render_structure_2d(collected, workspace, field_code, dpi)

    return collected


def _report_structure_3d(collected: Collected) -> None:
    """3D 结构：默认不出图（切片需显式层），只留摘要/材料分层统计。"""
    structure = collected.structure
    assert structure is not None
    collected.notes.append(
        "3D 结构：默认不出图（切片需用 inspect --png --z-layer <n>）；"
        "已跳过 2D 材料图/云图，结果给 JSON 摘要与材料分层统计"
    )
    if not structure.field_codes:
        collected.notes.append("3D 结构没有任何场量")


def _render_profile_1d_result(
    collected: Collected,
    workspace: CaseWorkspace,
    field_code: int | None,
    dpi: int,
) -> None:
    """1D 结构：出深度剖面（不是材料图/云图）。"""
    structure = collected.structure
    assert structure is not None
    if not structure.field_codes:
        collected.notes.append("1D 结构没有任何场量，无法出剖面")
        return
    code = field_code if field_code is not None else default_profile_code(structure)
    label = structure.code_labels.get(code) or f"code:{code}"
    try:
        data = render_profile_1d(structure, code, dpi=dpi)
    except (ValueError, SilvacoError) as error:
        collected.notes.append(f"1D 剖面出图失败: {error}")
        return
    target = workspace.results / f"profile-{code}.png"
    target.write_bytes(data)
    collected.pngs.append({
        "kind": "profile", "path": str(target), "bytes": len(data),
        "code": code, "label": label, "dimension": 1,
    })
    collected.notes.append(
        f"1D 结构：输出深度剖面（字段 {code} {label}），不是材料图/云图"
    )


def _render_structure_2d(
    collected: Collected,
    workspace: CaseWorkspace,
    field_code: int | None,
    dpi: int,
) -> None:
    structure = collected.structure
    assert structure is not None
    # 材料结构图：工艺仿真的主要输出形态。单材料结构（刻蚀/剥离终态）
    # 也照样出图——形貌本身就是结果，只有轮廓/单一填充也要画出来
    stem = structure.source.stem
    single_material = len(set(structure.region_materials.values())) <= 1
    try:
        data = render_materials(structure, dpi=dpi)
    except (ValueError, SilvacoError) as error:
        collected.notes.append(f"材料图出图失败: {error}")
    else:
        target = workspace.results / f"materials-{stem}.png"
        target.write_bytes(data)
        collected.pngs.append({
            "kind": "materials", "path": str(target), "bytes": len(data),
            "structure": stem,
        })
        if single_material:
            collected.notes.append(
                "单材料结构：材料图只有轮廓与单一填充（形貌即结果）"
            )

    if structure.field_codes:
        chosen_field = field_code if field_code is not None else default_field(structure)
        if chosen_field == 513:
            if field_code is None and not structure.electrodes:
                collected.notes.append(
                    "默认字段：区域索引（无电极工艺结构，形貌比掺杂更可读）"
                )
            else:
                collected.notes.append(
                    "未发现可用的物理场量，改绘区域索引（分类色标）"
                )
        try:
            data = render_field(structure, chosen_field, dpi=dpi)
        except (ValueError, SilvacoError) as error:
            collected.notes.append(f"云图出图失败: {error}")
        else:
            target = workspace.results / f"field-{chosen_field}-{stem}.png"
            target.write_bytes(data)
            collected.pngs.append({
                "kind": "field", "path": str(target), "bytes": len(data),
                "code": chosen_field, "structure": stem,
            })
    else:
        collected.notes.append("结构里没有任何场量，无法出云图")


def _relative_names(case_dir: Path, pattern: str) -> list[str]:
    """案例目录（含 stages/ 子目录）内的候选文件名，按路径排序。"""
    if not case_dir.is_dir():
        return []
    names = []
    for path in sorted(case_dir.rglob(pattern)):
        try:
            names.append(str(path.relative_to(case_dir)))
        except ValueError:      # pragma: no cover - rglob 结果必在目录内
            names.append(path.name)
    return names


def summarize(collected: Collected, case_dir: Path) -> dict:
    payload: dict = {
        "case_dir": str(case_dir),
        "extract": collected.extract.as_dict(),
        "pngs": collected.pngs,
        "notes": collected.notes,
        # 案例里的全部候选产物：多结构/多曲线 deck 需要调用方显式指名读取
        "available": {
            ".str": _relative_names(case_dir, "*.str"),
            ".log": _relative_names(case_dir, "*.log"),
        },
    }
    if collected.curves is not None:
        payload["curves"] = {
            "source": str(collected.curves.source),
            "points": collected.curves.points,
            "analysis": collected.curves.analysis,
            "frequency_code": collected.curves.frequency_code,
            "suspected_transient": collected.curves.suspected_transient,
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
            "dimension": collected.structure.dimension,
            "nodes": collected.structure.node_count,
            "triangles": collected.structure.triangle_count,
            "electrodes": dict(collected.structure.electrodes),
            "fields": [
                {"code": code, "label": collected.structure.code_labels.get(code)}
                for code in collected.structure.field_codes
            ],
        }
        if collected.structure.depth is not None:
            depth = collected.structure.depth
            payload["structure"]["depth_range"] = [
                float(depth.min()), float(depth.max())
            ]
        if collected.structure.dimension == 3:
            structure = collected.structure
            payload["structure"]["bounds3d"] = list(structure.bounds3d())
            payload["structure"]["prisms"] = structure.prisms
            payload["structure"]["z_levels"] = (
                sorted({float(value) for value in structure.xyz[:, 2]})
                if structure.xyz is not None else []
            )
            payload["structure"]["layer_materials"] = layer_materials(structure)
            payload["structure"]["diagnostics"] = list(structure.diagnostics)
    return payload


def layer_materials(structure: Structure) -> list[dict]:
    """3D：每个 z 层的节点数与材料分布（按 z 升序）。"""
    if structure.xyz is None or structure.xyz.size == 0:
        return []
    z_values = structure.xyz[:, 2]
    rows: list[dict] = []
    for level in sorted({float(value) for value in z_values}):
        mask = z_values == level
        counts: dict[str, int] = {}
        for material in structure.node_materials[mask]:
            key = str(int(material))
            counts[key] = counts.get(key, 0) + 1
        rows.append({
            "z": level,
            "nodes": int(mask.sum()),
            "materials": dict(sorted(counts.items())),
        })
    return rows
