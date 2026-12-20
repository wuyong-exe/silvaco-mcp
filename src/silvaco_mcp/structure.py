"""`.str` → :class:`Structure`。

关键细节（详见 ``docs/FORMAT.md``）：

- ``c`` 的节点 id 从 1 开始，``n`` 的节点 id 从 0 开始，两者差 1
- ``t`` 的节点 id 引用 ``c`` 的 1-based id，``-1024`` 表示无邻居
- 保存了哪些场量取决于 deck 的 ``save`` 语句，**不能假设字段齐全**
- 3D（``mesh three.d``）：``c`` 是截面节点（z=0），``Z`` 记录给 z 层，
  ``n`` 每个截面节点每层一条（码 600 是层号），``P`` 记录是三棱柱单元
"""

from __future__ import annotations

import re
from dataclasses import replace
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
#: ``Q <code> <n> <name> ...``，name 可能是单 token 或引号包起来的多词
_Q_NAME = re.compile(r'^Q\s+\d+\s+\d+\s+(?:"([^"]*)"|(\S+))')
#: 3D 的层号码（实测：diodeex06 的 n 记录里为 1..L）
_LAYER_CODE = 600


def read_structure(path: Path | str) -> Structure:
    """读取一个 Atlas ASCII ``.str`` 文件。"""
    source = Path(path)
    tool: str | None = None
    comments: list[str] = []
    coordinates: dict[int, tuple[float, float, float]] = {}
    triangles_raw: list[tuple[int, int, int]] = []
    triangle_regions: list[int] = []
    node_values: dict[int, tuple[float, ...]] = {}
    node_material: dict[int, int] = {}
    node_records: dict[int, list[tuple[int, tuple[float, ...]]]] = {}
    codes: tuple[int, ...] | None = None
    region_materials: dict[int, int] = {}
    electrodes: dict[str, int] = {}
    diagnostics: list[str] = []
    code_labels: dict[int, str] = {}
    skipped_sentinels = 0
    z_records: list[tuple[int, float]] = []
    p_records: list[tuple[int, int, int, int, int]] = []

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
            # 第 3 个数值是 z（2D 里恒 0，1D 无意义，3D 稀疏网格会用到）
            z = float(tokens[3]) if len(tokens) >= 4 else 0.0
            coordinates[int(tokens[0])] = (
                float(tokens[1]), float(tokens[2]), z
            )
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
        elif kind == "Z":
            # 3D z 层：Z <序号> <z值>
            tokens = record.tokens
            if len(tokens) >= 2:
                try:
                    z_records.append((int(tokens[0]), float(tokens[1])))
                except ValueError:
                    pass
        elif kind == "P":
            # 3D 三棱柱：P <单元号> <t 记录号> <区域> <下层号> <上层号>
            tokens = record.tokens
            if len(tokens) >= 5:
                try:
                    p_records.append(tuple(int(item) for item in tokens[:5]))
                except ValueError:
                    pass
        elif kind == "Q":
            # .str 自带码→名称（文件自述）；格式 Q <code> <n> "<name>" ...
            tokens = record.tokens
            if tokens:
                try:
                    label_code = int(tokens[0])
                except ValueError:
                    label_code = None
                if label_code is not None:
                    match = _Q_NAME.match(record.raw)
                    name = (match.group(1) or match.group(2)) if match else ""
                    if name:
                        code_labels[label_code] = name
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
            material = int(tokens[1])
            # 气侧/界面会追加一条同 id 的 material 0 + -1022 哨兵记录；
            # 它跟在实体记录之后，不能让哨兵覆盖实体节点的材料与场量
            if (node_id in node_values and material == 0
                    and node_material.get(node_id, 0) != 0):
                skipped_sentinels += 1
                continue
            node_material[node_id] = material
            try:
                values = tuple(float(item) for item in tokens[2:])
            except ValueError:
                raise FormatError("n 记录中存在非数值", path=source,
                                  line_no=record.line_no, line=record.raw) from None
            node_values[node_id] = values
            node_records.setdefault(node_id, []).append((material, values))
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

    is_1d = any("Coord1D" in comment for comment in comments)
    is_3d = (not is_1d) and (
        bool(z_records)
        or bool(p_records)
        or any(coord[2] != 0.0 for coord in coordinates.values())
    )

    if not coordinates:
        raise NotStructureFile(
            source,
            first_line=first_line(source),
            detail="缺少 c 坐标记录",
        )
    if not triangles_raw and not is_1d and not is_3d:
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
    layered_3d = is_3d and bool(z_records)
    if layered_3d:
        if set(node_records) != set(range(node_count)):
            raise FormatError(
                "n 记录编号不连续（3D 基础节点应为 0..N-1）", path=source
            )
    else:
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
    depth: np.ndarray | None = None
    xyz: np.ndarray | None = None
    prisms = 0
    code_count = len(codes)

    if is_1d:
        depth = np.array(
            [coordinates[node_id][1] for node_id in node_ids], dtype=float
        )
        # 唯一自变量放 x，y 置 0 占位；下游靠 dimension 判定，不靠 y 恒为 0 猜
        xy = np.column_stack([depth, np.zeros_like(depth)])
        for node_id, values in node_values.items():
            if len(values) != code_count:
                raise FormatError(
                    f"n 记录 {node_id} 有 {len(values)} 个数值，"
                    f"s 记录声明 {code_count} 个",
                    path=source,
                )
        fields = {
            code: np.array(
                [node_values[node_id - 1][position] for node_id in node_ids],
                dtype=float,
            )
            for position, code in enumerate(codes)
        }
        node_materials = np.array(
            [node_material.get(node_id - 1, 0) for node_id in node_ids],
            dtype=np.int32,
        )
        if skipped_sentinels:
            diagnostics.append(
                f"忽略 {skipped_sentinels} 条 material 0 的重复 n 记录（气侧哨兵）"
            )
        diagnostics.append(
            "1D 结构（Coord1D）：无三角网格；surface_profile 不适用"
        )
    elif is_3d:
        cx = np.array(
            [coordinates[node_id][0] for node_id in node_ids], dtype=float
        )
        cy = np.array(
            [coordinates[node_id][1] for node_id in node_ids], dtype=float
        )
        cz = np.array(
            [coordinates[node_id][2] for node_id in node_ids], dtype=float
        )
        if layered_3d:
            z_sorted = sorted(z_records, key=lambda item: item[0])
            if [index for index, _ in z_sorted] != list(
                range(1, len(z_sorted) + 1)
            ):
                diagnostics.append(
                    "Z 记录序号不是连续的 1..L；按序号排序使用"
                )
            z_levels = np.array(
                [value for _, value in z_sorted], dtype=float
            )
            n_layers = int(z_levels.size)
            total = node_count * n_layers
            record_count = sum(len(recs) for recs in node_records.values())
            if record_count != total:
                raise FormatError(
                    f"3D 节点数不一致：{node_count} 个截面节点 × {n_layers} 层"
                    f" = {total}，n 记录 {record_count} 条",
                    path=source,
                )
            for recs in node_records.values():
                for _, values in recs:
                    if len(values) != code_count:
                        raise FormatError(
                            f"n 记录有 {len(values)} 个数值，"
                            f"s 记录声明 {code_count} 个",
                            path=source,
                        )
            field_arrays = {
                code: np.empty(total, dtype=float) for code in codes
            }
            node_materials = np.empty(total, dtype=np.int32)
            layer_position = (
                codes.index(_LAYER_CODE) if _LAYER_CODE in codes else None
            )
            for base in range(node_count):
                recs = node_records.get(base)
                if recs is None or len(recs) != n_layers:
                    raise FormatError(
                        f"3D 截面节点 {base} 的层记录数为 "
                        f"{0 if recs is None else len(recs)}，应为 {n_layers}",
                        path=source,
                    )
                seen_layers: set[int] = set()
                for sequence, (material, values) in enumerate(recs):
                    if layer_position is not None:
                        layer = int(round(values[layer_position])) - 1
                    else:
                        layer = sequence
                    if not 0 <= layer < n_layers or layer in seen_layers:
                        raise FormatError(
                            f"3D 截面节点 {base} 的层号无效或重复: {layer + 1}",
                            path=source,
                        )
                    seen_layers.add(layer)
                    index = layer * node_count + base
                    node_materials[index] = material
                    for position, code in enumerate(codes):
                        field_arrays[code][index] = values[position]
            xy = np.column_stack([
                np.tile(cx, n_layers), np.tile(cy, n_layers)
            ])
            xyz = np.column_stack([xy, np.repeat(z_levels, node_count)])
            fields = field_arrays
            node_ids = np.arange(1, total + 1, dtype=np.int64)
            prisms = len(p_records)
            diagnostics.append(
                f"3D 结构：{node_count} 个截面节点 × {n_layers} 层（Z 记录）"
                f"展开为 {total} 个节点；{len(triangles_raw)} 个截面三角形、"
                f"{prisms} 个三棱柱单元（P 记录）"
            )
            if layer_position is not None:
                diagnostics.append(
                    f"码 {_LAYER_CODE} 为 z 层号（1..{n_layers}），"
                    "用于把 n 记录挂到层；未写入字段码表"
                )
            diagnostics.append(
                "3D 结构：2D 表面轮廓/材料图/云图不适用；"
                "切片需按 z 层（inspect --png --z-layer <n>）"
            )
        else:
            for node_id, values in node_values.items():
                if len(values) != code_count:
                    raise FormatError(
                        f"n 记录 {node_id} 有 {len(values)} 个数值，"
                        f"s 记录声明 {code_count} 个",
                        path=source,
                    )
            xy = np.column_stack([cx, cy])
            xyz = np.column_stack([cx, cy, cz])
            fields = {
                code: np.array(
                    [node_values[node_id - 1][position] for node_id in node_ids],
                    dtype=float,
                )
                for position, code in enumerate(codes)
            }
            node_materials = np.array(
                [node_material.get(node_id - 1, 0) for node_id in node_ids],
                dtype=np.int32,
            )
            prisms = len(p_records)
            diagnostics.append(
                f"3D 结构：使用 c 记录 z 坐标（{node_count} 个节点）；"
                "2D 表面轮廓/材料图/云图不适用；非 Z 层叠网格不支持按层切片"
            )
        if skipped_sentinels:
            diagnostics.append(
                f"忽略 {skipped_sentinels} 条 material 0 的重复 n 记录（气侧哨兵）"
            )
        if p_records and layered_3d:
            max_triangle = len(triangles_raw)
            max_layer = len(z_records)
            bad_p = sum(
                1
                for _, triangle, _, lower, upper in p_records
                if not (1 <= triangle <= max_triangle
                        and 1 <= lower < upper <= max_layer)
            )
            if bad_p:
                diagnostics.append(
                    f"P 记录中有 {bad_p} 条的单元号/层号越界（仅计为单元数，未用于几何）"
                )
    else:
        xy = np.array(
            [[coordinates[node_id][0], coordinates[node_id][1]]
             for node_id in node_ids],
            dtype=float,
        )
        for node_id, values in node_values.items():
            if len(values) != code_count:
                raise FormatError(
                    f"n 记录 {node_id} 有 {len(values)} 个数值，"
                    f"s 记录声明 {code_count} 个",
                    path=source,
                )
        fields = {
            code: np.array(
                [node_values[node_id - 1][position] for node_id in node_ids],
                dtype=float,
            )
            for position, code in enumerate(codes)
        }
        node_materials = np.array(
            [node_material.get(node_id - 1, 0) for node_id in node_ids],
            dtype=np.int32,
        )

    if triangles_raw:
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
    else:
        triangles = np.empty((0, 3), dtype=np.int32)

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
        dimension=1 if is_1d else (3 if is_3d else 2),
        depth=depth,
        xyz=xyz,
        prisms=prisms,
        code_labels=code_labels,
    )
    _check_magnitudes(structure)
    return structure


def slice_layer(structure: Structure, layer: int) -> Structure:
    """把 3D 层叠结构按 z 层（0-based）取出一张 2D 切片视图。

    节点按 layer-major 展开：``index = layer * base_count + base``；
    ``triangles`` / ``triangle_regions`` / ``region_materials`` 是截面级
    （直接复用），``fields`` / ``node_materials`` 按展开索引切片。
    切片视图 ``dimension=2``，可交给现有 2D 渲染器复用（不改渲染函数）。
    """
    if structure.dimension != 3:
        raise ValueError(
            f"slice_layer 只支持 3D 结构，收到 dimension={structure.dimension}"
        )
    if structure.xyz is None or structure.xyz.ndim != 2 or structure.xyz.shape[1] < 3:
        raise ValueError("3D 结构缺少 xyz 坐标，无法按层切片")
    if not isinstance(layer, (int, np.integer)) or isinstance(layer, bool):
        raise ValueError("层号必须是整数（0-based）")

    total = structure.node_count
    z_values = structure.xyz[:, 2]
    # 层优先展开：连续同 z 的块大小必须一致，且 z 层不重复出现
    unique_z: list[float] = []
    block_sizes: list[int] = []
    for value in z_values:
        z = float(value)
        if not unique_z or not np.isclose(z, unique_z[-1], rtol=0.0, atol=1e-12):
            if z in unique_z:
                raise ValueError(
                    "3D 结构的 z 层不是连续分层（非层优先展开），无法按层切片"
                )
            unique_z.append(z)
            block_sizes.append(1)
        else:
            block_sizes[-1] += 1
    if len(set(block_sizes)) != 1 or not block_sizes:
        raise ValueError("3D 结构的 z 块大小不一致（非层优先展开），无法按层切片")
    n_layers = len(unique_z)
    base_count = block_sizes[0]
    if base_count * n_layers != total:
        raise ValueError("3D 结构节点数与 z 层数不匹配，无法按层切片")
    if (
        structure.triangles.size
        and int(structure.triangles.max()) >= base_count
    ):
        raise ValueError(
            "3D 结构的 triangles 索引超出截面节点范围（不是层叠截面），无法按层切片"
        )
    if int(layer) < 0 or int(layer) >= n_layers:
        raise ValueError(
            f"层号超出范围：收到 0-based {int(layer)}，共 {n_layers} 层"
            f"（CLI --z-layer 用 1..{n_layers}）"
        )

    layer_index = int(layer)
    start = layer_index * base_count
    indices = np.arange(start, start + base_count, dtype=np.int64)
    z = unique_z[layer_index]
    fields = {
        code: structure.fields[code][indices].copy()
        for code in structure.field_codes
        if code in structure.fields
    }
    diagnostics = (
        f"3D 第 {layer_index + 1}/{n_layers} 层切片（z={z:.4g}）；"
        "按 2D 渲染；不含体渲染/等值面/表面指标",
    )
    return replace(
        structure,
        node_ids=np.arange(1, base_count + 1, dtype=np.int64),
        xy=structure.xy[indices].copy(),
        fields=fields,
        node_materials=structure.node_materials[indices].copy(),
        dimension=2,
        xyz=None,
        depth=None,
        prisms=0,
        diagnostics=diagnostics,
    )


def _check_magnitudes(structure: Structure) -> None:
    """幅值必须等于分量的模，否则说明字段编号与版本不匹配。

    3D 的场量分量可能含 z 分量，2D 的 hypot 自检不适用，跳过。
    """
    if structure.dimension == 3:
        return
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
