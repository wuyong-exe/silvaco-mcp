from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import ContractError
from silvaco_mcp.exec.record import InputRef
from silvaco_mcp.metrics import recipes as recipe_mod
from silvaco_mcp.metrics.recipes import (
    deal_grove_constants,
    deal_grove_thickness,
    run_deal_grove,
    run_diode_ideality,
    run_si_consumption,
)
from silvaco_mcp.models import SsfMeta, Structure

from helpers import write_sample


def make_structure(oxide_top: float, oxide_bottom: float,
                   silicon_bottom: float) -> Structure:
    """两材料合成结构：上层 SiO2（区域 2），下层硅（区域 1）。"""
    xy = np.array([
        [0.0, oxide_top], [1.0, oxide_top],
        [0.0, oxide_bottom], [1.0, oxide_bottom],
        [0.0, silicon_bottom], [1.0, silicon_bottom],
    ], dtype=float)
    triangles = np.array([[0, 1, 2], [2, 1, 3], [2, 3, 4], [4, 3, 5]], dtype=np.int32)
    return Structure(
        meta=SsfMeta(), source=Path("synthetic.str"),
        node_ids=np.arange(1, 7), xy=xy, triangles=triangles,
        triangle_regions=np.array([2, 2, 1, 1], dtype=np.int32),
        region_materials={1: 3, 2: 1}, electrodes={},
        field_codes=(), fields={}, node_materials=np.zeros(6, dtype=np.int32),
    )


# --- 配方自证：diode.ideality ----------------------------------------------

def _ideal_curve(n: float = 1.02, isat: float = 1e-12, vmax: float = 0.45):
    vt = 0.025852
    v = np.arange(0.15, vmax + 1e-9, 0.01)
    i = isat * np.expm1(v / (n * vt))
    return v, i


def test_ideality_recovers_known_n() -> None:
    v, i = _ideal_curve(n=1.02)
    envelope = run_diode_ideality(v, i, [InputRef(file="synthetic", sha256="ab")])
    assert envelope.value == pytest.approx(1.02, rel=1e-3)
    assert envelope.verification == "analytic-pass"
    assert envelope.residuals["r2"] >= 0.995
    envelope.validate()


def test_ideality_series_resistance_guard_shrinks_window() -> None:
    v, i = _ideal_curve(n=1.02, vmax=0.5)
    rs = 10000.0
    vt = 0.025852
    i = 1e-12 * np.expm1((v - i * rs) / (1.02 * vt))   # 串联电阻压降（自洽迭代）
    envelope = run_diode_ideality(v, i, [InputRef(file="synthetic", sha256="ab")])
    # 守卫应收缩窗口到低电压区并仍然恢复 n；不允许静默输出被污染的 n
    assert envelope.verification == "analytic-pass"
    assert envelope.value == pytest.approx(1.02, rel=0.02)
    assert envelope.params["window_v"][1] < 0.5 or envelope.note


def test_ideality_rejects_insufficient_points() -> None:
    v = np.array([0.1, 0.2, 0.3])
    i = np.array([1e-12, 2e-12, 4e-12])
    envelope = run_diode_ideality(v, i, [InputRef(file="synthetic", sha256="ab")])
    assert envelope.verification == "failed"
    assert "少于" in (envelope.note or "")


# --- 自洽配方：proc.si-consumption -----------------------------------------

def test_si_consumption_passes_on_textbook_ratio() -> None:
    structure = make_structure(oxide_top=-0.305, oxide_bottom=0.252, silicon_bottom=1.0)
    envelope = run_si_consumption(structure, [InputRef(file="s.str", sha256="ab")])
    assert envelope.value == pytest.approx(0.252 / 0.557, abs=3e-3)
    assert envelope.verification == "self-consistency-pass"
    envelope.validate()


def test_si_consumption_rejects_wrong_ratio() -> None:
    structure = make_structure(oxide_top=-1.0, oxide_bottom=0.252, silicon_bottom=1.0)
    envelope = run_si_consumption(structure, [InputRef(file="s.str", sha256="ab")])
    assert envelope.verification == "failed"
    assert "偏离" in (envelope.note or "")


# --- 解析对照：proc.deal-grove ----------------------------------------------

def test_deal_grove_constants_at_1000c_wet() -> None:
    constants = deal_grove_constants(1000.0)
    # 数值来自 Illinois ECE444/GT8 Arrhenius 系数换算（见源码出处）；
    # 断言锁定实现与引用的换算一致，防止系数被无声改动
    assert constants["B"] == pytest.approx(0.331, rel=0.02)
    assert constants["B_over_A"] == pytest.approx(0.650, rel=0.02)


def test_deal_grove_thickness_solves_own_equation() -> None:
    t_min = 90.0
    x = deal_grove_thickness(1000.0, t_min)
    constants = deal_grove_constants(1000.0)
    target = constants["B"] * (t_min / 60.0)
    residual = x * x + constants["A"] * x - target
    assert residual == pytest.approx(0.0, abs=1e-6)


def test_deal_grove_agrees_with_simulation_within_tolerance() -> None:
    deck = "go athena\ndiffuse tim=90 tem=1000 weto2\n"
    structure = make_structure(oxide_top=-0.305, oxide_bottom=0.252, silicon_bottom=1.0)
    envelope = run_deal_grove(structure, [InputRef(file="s.str", sha256="ab")],
                              deck_text=deck)
    assert envelope.value == pytest.approx(deal_grove_thickness(1000.0, 90.0), rel=1e-6)
    # 实测 0.557 µm vs 模型 ~0.495 µm：偏差 ~12%，在声明的 25% 容差内
    assert envelope.verification == "analytic-pass"
    assert abs(envelope.residuals["rel_dev"]) <= recipe_mod.RECIPES[
        "proc.deal-grove@1"].tolerance
    envelope.validate()


def test_deal_grove_flags_large_deviation() -> None:
    deck = "go athena\ndiffuse tim=300 tem=1000 weto2\n"
    structure = make_structure(oxide_top=-0.305, oxide_bottom=0.252, silicon_bottom=1.0)
    envelope = run_deal_grove(structure, [InputRef(file="s.str", sha256="ab")],
                              deck_text=deck)
    assert envelope.verification == "failed"
    assert "偏差" in (envelope.note or "")


def test_deal_grove_requires_declared_conditions() -> None:
    structure = make_structure(-0.3, 0.25, 1.0)
    envelope = run_deal_grove(structure, [InputRef(file="s.str", sha256="ab")],
                              deck_text="go athena\nsolve init\n")
    assert envelope.verification == "failed"
    assert "未找到" in (envelope.note or "")


def test_unknown_recipe_id() -> None:
    with pytest.raises(ContractError, match="未注册"):
        recipe_mod.get_recipe("nope@9")
