from __future__ import annotations

import math

import numpy as np
import pytest

from silvaco_mcp.analytic import (
    EPS0_CM,
    EPS_R_SI,
    EPS_R_SIO2,
    Q_E,
    builtin_potential,
    compare,
    depletion_width,
    ideal_diode_current,
    junction_capacitance,
    mos_capacitance,
    saturation_current,
    surface_potential,
    thermal_voltage,
)


def test_thermal_voltage_at_300k() -> None:
    assert thermal_voltage(300.0) == pytest.approx(0.025852, rel=1e-4)


def test_thermal_voltage_rejects_nonpositive() -> None:
    with pytest.raises(ValueError):
        thermal_voltage(0.0)


def test_builtin_potential_matches_textbook() -> None:
    # Na=1e17, Nd=1e16, ni=1e10 → Vbi ≈ 0.774 V
    value = builtin_potential(1e17, 1e16)
    assert value == pytest.approx(0.7737, rel=1e-3)


def test_builtin_potential_rejects_nonpositive() -> None:
    with pytest.raises(ValueError):
        builtin_potential(0.0, 1e16)


def test_depletion_width_shrinks_under_forward_bias() -> None:
    vbi = builtin_potential(1e17, 1e16)
    equilibrium = depletion_width(1e17, 1e16, vbi, bias=0.0)
    forward = depletion_width(1e17, 1e16, vbi, bias=0.3)
    reverse = depletion_width(1e17, 1e16, vbi, bias=-0.5)
    assert 0 < forward < equilibrium < reverse


def test_depletion_width_rejects_flat_band() -> None:
    with pytest.raises(ValueError):
        depletion_width(1e17, 1e16, vbi=0.7, bias=0.7)


def test_junction_capacitance_scales_with_area() -> None:
    vbi = builtin_potential(1e17, 1e16)
    small = junction_capacitance(1e-4, 1e17, 1e16, vbi)
    large = junction_capacitance(2e-4, 1e17, 1e16, vbi)
    assert large == pytest.approx(2 * small, rel=1e-9)
    assert small > 0


def test_ideal_diode_zero_at_zero_bias() -> None:
    assert ideal_diode_current(0.0, 1e-12) == 0.0


def test_ideal_diode_exponential_ratio() -> None:
    isat = 1e-12
    low = ideal_diode_current(0.2, isat)
    high = ideal_diode_current(0.4, isat)
    ratio = high / low
    # (e^{2x} - 1) / (e^x - 1) = e^x + 1
    expected = math.exp(0.2 / thermal_voltage(300.0)) + 1.0
    assert ratio == pytest.approx(expected, rel=1e-6)


def test_ideal_diode_does_not_overflow() -> None:
    value = ideal_diode_current(10.0, 1e-12)
    assert math.isfinite(value)


def test_ideal_diode_raises_instead_of_silently_clamping() -> None:
    with pytest.raises(OverflowError):
        ideal_diode_current(100.0, 1e-12)


def test_saturation_current_positive() -> None:
    value = saturation_current(
        1e-4, 1e10, 1e17, 1e16,
        diffusivity_n=35.0, diffusivity_p=12.0,
        length_n=1e-3, length_p=1e-3,
    )
    assert value > 0


def test_mos_capacitance_equals_oxide_at_flat_band() -> None:
    tox_cm = 1e-6  # 10 nm
    # 1 F/m = 0.01 F/cm，故 eps0 = 8.854e-14 F/cm
    cox = EPS_R_SIO2 * EPS0_CM / tox_cm
    value = mos_capacitance(0.0, 1e17, tox_cm, area=1.0)
    assert value == pytest.approx(cox, rel=1e-6)


def test_oxide_capacitance_absolute_value() -> None:
    """固定绝对值，防止单位换算再次写反（10 nm SiO2 约 3.45e-7 F/cm^2）。"""
    tox_cm = 1e-6
    value = mos_capacitance(0.0, 1e17, tox_cm, area=1.0)
    assert value == pytest.approx(3.453e-7, rel=0.01)


def test_mos_capacitance_decreases_in_depletion() -> None:
    tox_cm = 1e-6
    flat = mos_capacitance(0.0, 1e17, tox_cm)
    depleted = mos_capacitance(0.5, 1e17, tox_cm)
    assert depleted < flat


def test_surface_potential_satisfies_governing_equation() -> None:
    """直接验证 cm 制下的单位换算：解必须满足原方程。"""
    na = 1e17
    cox = 3.453e-7  # F/cm^2
    vg = 0.5
    psi = surface_potential(vg, na, cox)
    assert 0.0 < psi < vg
    lhs = psi + math.sqrt(2.0 * EPS_R_SI * EPS0_CM * Q_E * na * psi) / cox
    assert lhs == pytest.approx(vg, rel=1e-6)


def test_compare_identical_is_zero() -> None:
    x = np.linspace(0, 1, 11)
    deviation = compare(x, 2 * x, lambda grid: 2 * grid)
    assert deviation.max_abs == 0.0
    assert deviation.rms == 0.0
    assert deviation.points == 11


def test_compare_reports_offset() -> None:
    x = np.linspace(0, 1, 11)
    deviation = compare(x, x + 0.5, x)
    assert deviation.max_abs == pytest.approx(0.5)
    # 相对误差在最小的非零参考值 0.1 处最大
    assert deviation.max_rel == pytest.approx(5.0)


def test_compare_rejects_shape_mismatch() -> None:
    with pytest.raises(ValueError):
        compare(np.linspace(0, 1, 5), np.zeros(5), np.zeros(4))
