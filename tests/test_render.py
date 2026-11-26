from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import FieldNotFound
from silvaco_mcp.log import read_curves
from silvaco_mcp.render import render_curves, render_field, render_materials
from silvaco_mcp.structure import read_structure

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_render_curves_produces_png(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    data = render_curves(curve_set, 2, [20])
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 5000


def test_render_all_curves_by_default(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    data = render_curves(curve_set, 2)
    assert data.startswith(PNG_MAGIC)


def test_render_log_scale_drops_nonpositive(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    with pytest.raises(ValueError):
        # 21 号信号全为负、2 号信号无正值段之外的问题：这里 x 与 y 都取非正会失败
        render_curves(curve_set, 21, [21], log_x=True, log_y=False)


def test_render_field_produces_png(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")
    data = render_field(structure, 115)
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 5000


def test_render_field_missing_code(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")
    with pytest.raises(FieldNotFound):
        render_field(structure, 211)


def test_region_index_renders_categorically(fixtures: Path) -> None:
    """513 是分类量：离散色标，不把编号插值成渐变。"""
    from silvaco_mcp.render.contours import _categorical_scale

    structure = read_structure(fixtures / "minimal_str.ssf")
    data = render_field(structure, 513)
    assert data.startswith(PNG_MAGIC)

    class _Regions:
        region_materials = {1: 3, 2: 1}

    boundaries, fill, cmap, norm, ticks, labels = _categorical_scale(
        _Regions(), np.array([1.0, 2.0, -1022.0])
    )
    assert ticks == [-1022, 1, 2]
    assert labels == ["no region (-1022)", "R1 Silicon", "R2 SiO2"]
    assert np.all(np.diff(boundaries) > 0), "等值线层级必须递增"
    assert len(cmap.colors) == 3


def test_render_materials_produces_png(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")
    data = render_materials(structure)
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 5000


def test_tonyplot_layout_matches_reference(fixtures: Path) -> None:
    """取向 A：800×600、外围灰底、绘图区按参考图的绝对位置（含黑框）。"""
    import io

    from PIL import Image

    structure = read_structure(fixtures / "minimal_str.ssf")
    image = Image.open(io.BytesIO(render_materials(structure))).convert("RGB")

    assert image.size == (800, 600)
    assert image.getpixel((5, 5)) == (216, 216, 216), "外围应为 #D8D8D8"
    # 绘图区上边框在 y=60、左边框在 x=128（实测自 TonyPlot 截图）
    assert sum(image.getpixel((400, 60))) < 240
    assert sum(image.getpixel((128, 300))) < 240
    assert sum(image.getpixel((400, 300))) > 240, "绘图区内部应为浅色背景"


def test_rendering_does_not_mutate_model(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    before = curve_set.signal(2).values.copy()
    render_curves(curve_set, 2, [20], max_points=2)
    np.testing.assert_array_equal(curve_set.signal(2).values, before)
    assert curve_set.points == 5


def test_net_doping_is_derived_when_only_nd_and_na_exist(fixtures: Path) -> None:
    """Athena 的 .str 只有 71/72；净掺杂按 Nd−Na 派生（与 TonyPlot 同定义）。"""
    from dataclasses import replace

    structure = read_structure(fixtures / "minimal_str.ssf")
    stripped = replace(
        structure,
        field_codes=tuple(code for code in structure.field_codes if code != 115),
        fields={code: values for code, values in structure.fields.items() if code != 115},
    )
    assert not stripped.has(115)

    data = render_field(stripped, 115)
    assert data.startswith(PNG_MAGIC)


def test_curve_ticks_follow_tonyplot_notation(fixtures: Path) -> None:
    from silvaco_mcp.render.curves import _sci_tick, _tonyplot_label

    assert _sci_tick(0) == "0"
    assert _sci_tick(0.5) == "0.5"
    assert _sci_tick(4e-5) == "$4\\mathrm{x}10^{-05}$"
    assert _tonyplot_label("gate voltage (V)") == "Gate Voltage (V)"
    assert _tonyplot_label("drain current (A/um)") == "Drain Current (A/um)"
