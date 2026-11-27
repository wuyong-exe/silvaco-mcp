"""`.str` → :class:`Structure`。

关键细节（详见 ``docs/FORMAT.md``）：

- ``c`` 的节点 id 从 1 开始，``n`` 的节点 id 从 0 开始，两者差 1
- ``t`` 的节点 id 引用 ``c`` 的 1-based id，``-1024`` 表示无邻居
- 保存了哪些场量取决于 deck 的 ``save`` 语句，**不能假设字段齐全**
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .errors import FieldConsistencyError, FormatError, NotStructureFile
from .fields import MAGNITUDE_TRIPLETS, describe_structure_code
from .models import Structure
from .ssf import (
    build_meta,
    declared_count,
    first_line,
    iter_records,
    parse_counted_codes,
    parse_w_line,
)

#: 幅值-分量自检的相对容差（与 TonyPlotPy 一致）
_MAGNITUDE_RTOL = 2e-3
#: 绝对容差取全局最大幅值的一个极小比例，避免小量级场量被误判
_MAGNITUDE_ATOL_FRACTION = 1e-6


def read_structure(path: Path | str) -> Structure:
    """读取一个 Atlas ASCII ``.str`` 文件。"""
    source = Path(path)
    tool: str | None = None
    comments: list[str] = []
    coordinates: dict[int, tuple[float, float]] = {}
    triangles_raw: list[tuple[int, int, int]] = []
    triangle_regions: list[int] = []
    node_values: dict[int, tuple[float, ...]] = {}
    node_material: dict[int, int] = {}
    codes: tuple[int, ...] | None = None
    region_materials: dict[int, int] = {}
    electrodes: dict[str, int] = {}
    diagnostics: list[str] = []

    for record in iter_records(source):
        kind = record.kind
        if kind == "v":
            if record.tokens:
                tool = record.tokens[0]
        elif kind == "#":
            comments.append(record.raw)
        elif kind == "c":
            tokens = record.tokens
            if len(tokens) < 3:
                raise FormatError("c 记录字段不足", path=source,
                                  line_no=record.line_no, line=record.raw)
            coordinates[int(tokens[0])] = (float(tokens[1]), float(tokens[2]))
        elif kind == "t":
            tokens = record.tokens
            if len(tokens) < 5:
                raise FormatError("t 记录字段不足", path=source,
                                  line_no=record.line_no, line=record.raw)
            region = int(tokens[1])
            triangle_regions.append(region)
            triangles_raw.append(
                (int(tokens[2]), int(tokens[3]), int(tokens[4]))
            )
        elif kind == "s":
            codes = parse_counted_codes(record, source, strict=False)
            stated = declared_count(record)
            if stated is not None and stated != len(codes):
                diagnostics.append(
                    f"第 {record.line_no} 行 s 记录声明 {stated} 个字段，"
                    f"实际列出 {len(codes)} 个；以实际为准"
                )
        elif kind == "n":
            tokens = record.tokens
            if len(tokens) < 2:
                raise FormatError("n 记录字段不足", path=source,
                                  line_no=record.line_no, line=record.raw)
            node_id = int(tokens[0])
            node_material[node_id] = int(tokens[1])
            try:
                node_values[node_id] = tuple(float(item) for item in tokens[2:])
            except ValueError:
                raise FormatError("n 记录中存在非数值", path=source,
                                  line_no=record.line_no, line=record.raw) from None
        elif kind == "r":
            tokens = record.tokens
            if len(tokens) >= 2:
                region_materials[int(tokens[0])] = int(tokens[1])
        elif kind == "w":
            name = parse_w_line(record)
            if name and record.tokens:
                try:
                    electrodes[name.lower()] = int(record.tokens[0])
                except ValueError:
                    pass

    if not coordinates or not triangles_raw:
        raise NotStructureFile(
            source,
            first_line=first_line(source),
            detail="缺少 c/t 网格记录",
        )
    if codes is None:
        # 纯几何结构：Athena 的 CMP/刻蚀终态常常只写 c/t/r，没有 s/n 场量记录。
        # 这类文件依然有完整形貌，可解析、可画材料图，只是 field_codes 为空。
        diagnostics.append("结构不含场量记录（纯几何），field_codes 为空")
        codes = ()
    elif not node_values:
        # 有 s 声明却没有 n 数据：这是截断/损坏，不能当纯几何放过
        raise NotStructureFile(
            source,
            first_line=first_line(source),
            detail="有 s 场量声明但缺少 n 记录",
        )

    node_count = len(coordinates)
    if node_values and len(node_values) != node_count:
        raise FormatError(
            f"节点数不一致：c 记录 {node_count} 个，n 记录 {len(node_values)} 个",
            path=source,
        )
    expected_ids = set(range(node_count))
    if node_values and set(node_values) != expected_ids:
        raise FormatError(
            "n 记录编号不连续（应为 0..N-1）", path=source
        )

    node_ids = np.array(sorted(coordinates), dtype=np.int64)
    id_to_index = {node_id: index for index, node_id in enumerate(node_ids)}
    xy = np.array([coordinates[node_id] for node_id in node_ids], dtype=float)

    code_count = len(codes)
    for node_id, values in node_values.items():
        if len(values) != code_count:
            raise FormatError(
                f"n 记录 {node_id} 有 {len(values)} 个数值，s 记录声明 {code_count} 个",
                path=source,
            )

    def column(position: int) -> np.ndarray:
        return np.array(
            [node_values[node_id - 1][position] for node_id in node_ids],
            dtype=float,
        )

    fields = {code: column(position) for position, code in enumerate(codes)}
    node_materials = np.array(
        [node_material.get(node_id - 1, 0) for node_id in node_ids], dtype=np.int32
    )

    try:
        triangles = np.array(
            [[id_to_index[a], id_to_index[b], id_to_index[c]]
             for a, b, c in triangles_raw],
            dtype=np.int32,
        )
    except KeyError as exc:
        raise FormatError(
            f"t 记录引用了不存在的节点 id {exc.args[0]}", path=source
        ) from None

    structure = Structure(
        meta=build_meta(tool, comments),
        source=source,
        node_ids=node_ids,
        xy=xy,
        triangles=triangles,
        triangle_regions=np.array(triangle_regions, dtype=np.int32),
        region_materials=region_materials,
        electrodes=electrodes,
        field_codes=codes,
        fields=fields,
        node_materials=node_materials,
        diagnostics=tuple(diagnostics),
    )
    _check_magnitudes(structure)
    return structure


def _check_magnitudes(structure: Structure) -> None:
    """幅值必须等于分量的模，否则说明字段编号与版本不匹配。"""
    for magnitude, x_code, y_code in MAGNITUDE_TRIPLETS:
        if not (structure.has(magnitude) and structure.has(x_code) and structure.has(y_code)):
            continue
        actual = structure.field(magnitude)
        expected = np.hypot(structure.field(x_code), structure.field(y_code))
        scale = float(np.max(np.abs(expected))) if expected.size else 0.0
        tolerance = np.maximum(_MAGNITUDE_RTOL * np.abs(expected),
                               _MAGNITUDE_ATOL_FRACTION * scale)
        bad = np.abs(actual - expected) > tolerance
        if bool(np.any(bad)):
            index = int(np.argmax(bad))
            raise FieldConsistencyError(
                f"{structure.source}: 码 {magnitude} 与 hypot(码 {x_code}, 码 {y_code}) 不符"
                f"（节点 {index}: {actual[index]:.6g} vs {expected[index]:.6g}）；"
                "请核对 .str 字段映射与该 Silvaco 版本是否匹配"
            )


def describe_fields(structure: Structure) -> list[tuple[int, str, str | None, str | None]]:
    """返回 ``(码, 名称, 单位, 可信度)``，供 CLI 与上层工具展示。"""
    rows = []
    for code in structure.field_codes:
        spec = describe_structure_code(code)
        rows.append((code, spec.name, spec.unit, spec.confidence))
    return rows
