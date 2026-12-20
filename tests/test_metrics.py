from __future__ import annotations

import math

import numpy as np
import pytest

from silvaco_mcp.metrics import primitives as prim


def test_linear_fit_exact_line() -> None:
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y = 2.5 * x + 1.0
    fit = prim.linear_fit(x, y)
    assert fit.slope == pytest.approx(2.5)
    assert fit.intercept == pytest.approx(1.0)
    assert fit.r2 == pytest.approx(1.0)
    assert fit.points == 4


def test_linear_fit_r2_flags_nonlinear() -> None:
    x = np.linspace(0, 1, 20)
    y = x ** 2                      # 明显非线性
    fit = prim.linear_fit(x, y)
    assert fit.r2 < 0.99


def test_value_at_rejects_extrapolation() -> None:
    x = np.array([0.0, 1.0])
    y = np.array([0.0, 1.0])
    assert prim.value_at(x, y, 0.5) == pytest.approx(0.5)
    with pytest.raises(ValueError, match="超出数据范围"):
        prim.value_at(x, y, 2.0)


def test_extrema() -> None:
    out = prim.extrema(np.array([3.0, -1.0, 5.0]))
    assert out["min"] == -1.0 and out["argmin"] == 1
    assert out["max"] == 5.0 and out["argmax"] == 2


def test_max_slope_and_tangent_intercept() -> None:
    # 理想二极管形状：在拐点处斜率最大，切线交 x 轴于阈值位置
    v = np.linspace(0.0, 1.0, 1001)
    i = np.exp(v / 0.025)
    out = prim.max_slope_point(v, np.log(i))
    assert out["slope"] == pytest.approx(1 / 0.025, rel=0.05)
    # 恒等式：切线在拐点处的截距可计算且有限
    intercept = prim.tangent_intercept(v, np.log(i), out["index"])
    assert math.isfinite(intercept)


def test_tangent_intercept_rejects_zero_slope() -> None:
    with pytest.raises(ValueError, match="斜率为零"):
        prim.tangent_intercept(np.array([0.0, 1.0]), np.array([1.0, 1.0]), 0)


def test_integrate_trapezoid() -> None:
    x = np.array([0.0, 1.0])
    assert prim.integrate(x, np.array([1.0, 1.0])) == pytest.approx(1.0)


def test_column_intervals_orders_by_depth() -> None:
    xy = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0],
                   [0.0, 2.0], [1.0, 2.0]])
    triangles = np.array([[0, 1, 2], [2, 1, 3], [2, 3, 4], [4, 3, 5]])
    materials = np.array([1, 1, 3, 3])          # 上 SiO2，下硅
    intervals = prim.column_intervals(xy, triangles, materials, 0.5)
    by_mat = {item["material"]: item for item in intervals}
    assert by_mat[1]["y_top"] == pytest.approx(0.0, abs=2.5e-3)
    assert by_mat[1]["y_bottom"] == pytest.approx(1.0, abs=2.5e-3)
    assert by_mat[3]["y_top"] == pytest.approx(1.0, abs=2.5e-3)
    assert by_mat[3]["y_bottom"] == pytest.approx(2.0, abs=2.5e-3)


def test_top_surface_profile_step_and_vertical_wall() -> None:
    """台阶剖面：竖直壁正好落在取样线上时取最上点，不插值退化边。"""
    # 左侧台面顶 y=-1（h=1），右侧台面顶 y=-0.5（h=0.5），x=1 处是垂直台阶
    xy = np.array([
        [0.0, -1.0], [1.0, -1.0], [1.0, 0.0], [0.0, 0.0],
        [1.0, -0.5], [2.0, -0.5], [2.0, 0.0], [1.0, 0.0],
    ])
    triangles = np.array([[0, 1, 3], [1, 2, 3], [4, 5, 7], [5, 6, 7]])

    h = prim.top_surface_profile(xy, triangles, np.array([0.0, 0.5, 1.0, 1.5, 2.0]))

    np.testing.assert_allclose(h, [1.0, 1.0, 1.0, 0.5, 0.5])
    assert np.isnan(prim.top_surface_profile(xy, triangles, np.array([3.0]))[0])


def test_top_surface_profile_handles_empty_mesh() -> None:
    h = prim.top_surface_profile(
        np.array([[0.0, 0.0]]), np.empty((0, 3), dtype=np.int32), np.array([0.0])
    )
    assert np.isnan(h[0])


def test_top_surface_profile_matches_colmp_manual_measure() -> None:
    """CMP 实数据的口径核对：场区 1.000、槽心 0.5006、台阶 0.4994（本地有料才跑）。"""
    from pathlib import Path

    from silvaco_mcp import read_structure

    path = Path(__file__).resolve().parents[1] / "08CMP_test" / "pre_polish.str"
    if not path.is_file():
        pytest.skip("本地无 CMP 结构")
    structure = read_structure(path)
    xs = np.arange(0.0, 3.0001, 0.0025)
    h = prim.top_surface_profile(structure.xy, structure.triangles, xs)

    field = np.concatenate([h[(xs >= 0.2) & (xs <= 0.9)], h[(xs >= 2.1) & (xs <= 2.8)]])
    assert float(np.nanmean(field)) == pytest.approx(1.0, abs=5e-3)
    assert float(h[600]) == pytest.approx(0.5006, abs=2e-3)
    assert float(np.nanmean(field)) - float(h[600]) == pytest.approx(0.4994, abs=2e-3)
