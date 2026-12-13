"""`.log` → :class:`CurveSet`。

Atlas 的 SSF 曲线日志结构：``p`` 声明列码，``d`` 行给出数值。
名称可能来自 ``Q``（码 → 标签）或 ``o``（序号/码 → 名称），
但**两者都可能缺失**，因此必须允许"只有码、没有名字"。
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .errors import EmptyDataError, FormatError, NotCurveFile
from .fields import AC_FREQUENCY_CODE, describe_log_code, is_ac_matrix_code
from .models import CurveSet, Signal
from .ssf import (
    build_meta,
    declared_count,
    first_line,
    iter_records,
    parse_counted_codes,
    parse_f_line,
    parse_o_label,
    parse_quoted_label,
)

#: TonyPlotPy 使用的 o 记录映射：code = 2999 + 序号
_O_INDEX_OFFSET = 2999


def read_curves(
    path: Path | str,
    *,
    deck_text: str | None = None,
) -> CurveSet:
    """读取一个 Atlas SSF ``.log`` 文件。

    非曲线文件（无 ``p`` 记录）抛 :class:`NotCurveFile`；
    有声明但无有效数据抛 :class:`EmptyDataError`。

    ``deck_text`` 可选：给了就用它判定 ``analysis``（瞬态关键字）；
    外部产物的调用方往往只有 ``.log``，此时退回码族判定。
    """
    source = Path(path)
    tool: str | None = None
    comments: list[str] = []
    electrodes: tuple[str, ...] = ()
    codes: tuple[int, ...] | None = None
    q_labels: dict[int, str] = {}
    o_labels: dict[int, str] = {}
    rows: list[tuple[float, ...]] = []
    skipped = 0
    observed_widths: dict[int, int] = {}
    diagnostics: list[str] = []

    for record in iter_records(source):
        kind = record.kind
        if kind == "v":
            if record.tokens:
                tool = record.tokens[0]
        elif kind == "#":
            comments.append(record.raw)
        elif kind == "f":
            electrodes = parse_f_line(record)
        elif kind == "Q":
            if len(record.tokens) >= 2:
                try:
                    code = int(record.tokens[0])
                except ValueError:
                    continue
                label = parse_quoted_label(record)
                if label:
                    q_labels[code] = label
        elif kind == "o":
            parsed = parse_o_label(record)
            if parsed is not None:
                o_labels[parsed[0]] = parsed[1]
        elif kind == "p":
            parsed = parse_counted_codes(record, source, strict=False)
            if codes is None:
                codes = parsed
                stated = declared_count(record)
                if stated is not None and stated != len(parsed):
                    diagnostics.append(
                        f"第 {record.line_no} 行 p 记录声明 {stated} 列，"
                        f"实际列出 {len(parsed)} 列；以实际列数为准"
                    )
            elif parsed != codes:
                raise FormatError(
                    "文件包含多条 p 记录且列码不同；本工具只支持单数据集",
                    path=source,
                    line_no=record.line_no,
                    line=record.raw,
                )
        elif kind == "d":
            if codes is None:
                # 数据出现在声明之前——格式错误，但先计数，统一在末尾报错
                skipped += 1
                continue
            if len(record.tokens) != len(codes):
                observed_widths[len(record.tokens)] = (
                    observed_widths.get(len(record.tokens), 0) + 1
                )
                skipped += 1
                continue
            try:
                rows.append(tuple(float(item) for item in record.tokens))
            except ValueError:
                observed_widths[len(record.tokens)] = (
                    observed_widths.get(len(record.tokens), 0) + 1
                )
                skipped += 1

    if codes is None:
        raise NotCurveFile(
            source,
            first_line=first_line(source),
            detail="未找到 p 记录，可能是运行控制台日志或纯列文本",
        )
    if not rows:
        detail = f"有 p 声明（{len(codes)} 列）但没有有效的 d 数据行"
        if observed_widths:
            widths = ", ".join(
                f"{width} 列 × {count} 行" for width, count in sorted(observed_widths.items())
            )
            detail += f"；实际数据: {widths}（声明与数据列数不一致，拒绝猜测映射）"
        raise EmptyDataError(f"{source}: {detail}")

    values = np.asarray(rows, dtype=float)
    resolved_o = _resolve_o_labels(o_labels, set(codes))

    signals: list[Signal] = []
    unknown: list[int] = []
    for index, code in enumerate(codes):
        spec = describe_log_code(
            code,
            electrodes=electrodes,
            q_labels=q_labels,
            o_labels=resolved_o,
        )
        if spec.confidence is None:
            unknown.append(code)
        signals.append(
            Signal(
                code=code,
                values=values[:, index],
                name=spec.name,
                unit=spec.unit,
                name_source=_name_source(code, q_labels, resolved_o, spec),
                confidence=spec.confidence,
            )
        )

    analysis, frequency_code, analysis_note = _detect_analysis(codes, deck_text)
    if analysis_note:
        diagnostics.append(analysis_note)

    return CurveSet(
        meta=build_meta(tool, comments),
        source=source,
        codes=codes,
        signals=tuple(signals),
        electrodes=electrodes,
        unknown_codes=tuple(unknown),
        skipped_rows=skipped,
        diagnostics=tuple(diagnostics),
        analysis=analysis,
        frequency_code=frequency_code,
    )


def _deck_is_transient(deck_text: str) -> bool:
    """deck 是否含时间步进语句（注释行排除）。

    关键字来自实测语料 242 个 deck：``tfinal`` / ``tstep`` / ``transient`` /
    ``tstop`` / ``ramptime``。只扫前三个会漏 180 个（``tstop``/``ramptime``）。
    """
    for line in deck_text.splitlines():
        line = line.split("#", 1)[0]
        if re.search(r"\b(tfinal|tstep|tstop|ramptime|transient)\b", line,
                     re.IGNORECASE):
            return True
    return False


def _detect_analysis(
    codes: tuple[int, ...],
    deck_text: str | None,
) -> tuple[str, int | None, str | None]:
    """判定分析类型（文件证据优先）。

    1. 有已确认的 S/Y 参数码 → ``ac``
    2. 码 61（Time）→ ``transient``：实测瞬态日志全部含 61
       （ganfetex09 / optoex03 / thermalex08 / mos2ex01_t_tr /
       bjtex09_tr 等）；瞬态目录里无 61 的日志是**同 deck 的 DC 段**
       （如 ``mos2ex02_0_01s.log`` 是瞬态步后的 DC 栅扫）
    3. 只有码 40（频点/波长轴）没有 S/Y → ``unknown``
    4. deck 含时间步进语句但本日志无 61 → ``dc`` + 诊断
       （可能来自同 deck 的 DC 段；不凭 deck 就把 DC 日志标成瞬态）
    5. 其余 → ``dc``

    码 61 只覆盖"瞬态目录内全部日志"的 53%，但**瞬态日志本身**
    实测 12/12 都含它；这个区别决定了不能用 deck 文本覆盖日志自身证据。
    """
    if any(is_ac_matrix_code(code) for code in codes):
        frequency = AC_FREQUENCY_CODE if AC_FREQUENCY_CODE in codes else None
        note = "识别为 AC 小信号分析（含 S/Y 参数码）"
        if frequency is not None:
            note += f"；频点码 {frequency}"
        return "ac", frequency, note
    if 61 in codes:
        return "transient", None, "按码 61（Time）识别为瞬态分析"
    if AC_FREQUENCY_CODE in codes:
        return (
            "unknown",
            AC_FREQUENCY_CODE,
            "含码 40（频点轴）但没有 S/Y 参数，无法判定为 AC",
        )
    if deck_text is not None and _deck_is_transient(deck_text):
        return (
            "dc",
            None,
            "deck 含时间步进语句，但本日志没有码 61（Time）；"
            "按 DC 处理（同 deck 的 DC 段常见）",
        )
    return "dc", None, None


def _resolve_o_labels(labels: dict[int, str], codes: set[int]) -> dict[int, str]:
    """``o`` 记录的键可能是序号也可能是码，按实际码集合择一。"""
    resolved: dict[int, str] = {}
    for key, name in labels.items():
        offset_key = _O_INDEX_OFFSET + key
        if offset_key in codes:
            resolved[offset_key] = name
        elif key in codes:
            resolved[key] = name
        else:
            # 码集合里两处都没有：保留推导形式，便于诊断
            resolved[offset_key] = name
    return resolved


def _name_source(
    code: int,
    q_labels: dict[int, str],
    o_labels: dict[int, str],
    spec,
) -> str | None:
    if code in q_labels:
        return "Q"
    if code in o_labels:
        return "o"
    if spec.confidence is not None:
        return "builtin"
    return None
