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


def test_render_materials_produces_png(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")
    data = render_materials(structure)
    assert data.startswith(PNG_MAGIC)
    assert len(data) > 5000


def test_rendering_does_not_mutate_model(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    before = curve_set.signal(2).values.copy()
    render_curves(curve_set, 2, [20], max_points=2)
    np.testing.assert_array_equal(curve_set.signal(2).values, before)
    assert curve_set.points == 5
