"""AC 小信号：解析判定、S 直读、Y 矩阵与自洽判据。

夹具 ``ac_minimal.log`` 是手算样本（3 频点、器件宽度 100µm）：
- 点 1：Y=0 → S=I
- 点 2：Y11=Y22=1e-4 S（器件口径）→ A=0.5，S11=S22=1/3
- 点 3：Y12=Y21=1e-4 S → S11=S22=5/3，S12=S21=-4/3
日志里的 G 取器件导纳的相反数（Atlas 端口电流约定）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.log import read_curves
from silvaco_mcp.metrics import ac

FIXTURE = "ac_minimal.log"


def _read(fixtures: Path):
    return read_curves(fixtures / FIXTURE)


# ---------------------------------------------------------------- 解析


def test_ac_detection(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    assert curve_set.analysis == "ac"
    assert curve_set.frequency_code == 40
    assert curve_set.points == 3
    assert curve_set.skipped_rows == 0
    assert curve_set.electrodes == ("source", "drain", "gate")
    assert curve_set.unknown_codes == ()
    assert any("AC 小信号" in note for note in curve_set.diagnostics)


def test_ac_code_names(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    assert curve_set.signal(40).label == "frequency (Hz)"
    assert curve_set.signal(811).name == "S11 real"
    assert curve_set.signal(921).name == "S21 imag"
    # Y 码的名称来自文件自带 Q 记录
    assert curve_set.signal(3000000).name == "Mhos/um"
    assert curve_set.signal(3000000).name_source == "Q"


def test_dc_log_unchanged(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    assert curve_set.analysis == "dc"
    assert curve_set.frequency_code is None


def test_frequency_without_matrix_is_unknown(tmp_path: Path) -> None:
    path = tmp_path / "freq_only.log"
    path.write_text(
        "v ATLAS\n"
        "f 1 \"anode\"\n"
        "p 2 40 20\n"
        "d 1.0e9 1.0e-3\n"
        "d 2.0e9 2.0e-3\n",
        encoding="latin-1",
    )
    curve_set = read_curves(path)
    assert curve_set.analysis == "unknown"
    assert curve_set.frequency_code == 40
    assert any("无法判定为 AC" in note for note in curve_set.diagnostics)


def test_bad_row_is_skipped_not_guessed(tmp_path: Path) -> None:
    path = tmp_path / "bad_row.log"
    path.write_text(
        "v ATLAS\n"
        "f 2 \"anode\" \"cathode\"\n"
        "p 3 40 811 911\n"
        "d 1.0e9 0.5 0.1\n"
        "d 2.0e9 0.5\n",
        encoding="latin-1",
    )
    curve_set = read_curves(path)
    assert curve_set.points == 1
    assert curve_set.skipped_rows == 1
    assert curve_set.analysis == "ac"


# ---------------------------------------------------------------- S 直读


def test_s_parameters_direct(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    s = ac.s_parameters(curve_set)
    np.testing.assert_allclose(s["S11"], [1.0, 1 / 3, 5 / 3], rtol=1e-6)
    np.testing.assert_allclose(s["S22"], [1.0, 1 / 3, 5 / 3], rtol=1e-6)
    np.testing.assert_allclose(s["S12"], [0.0, 0.0, -4 / 3], rtol=1e-6)
    np.testing.assert_allclose(s["S21"], [0.0, 0.0, -4 / 3], rtol=1e-6)

    magnitude = ac.s_magnitude(curve_set)
    assert magnitude["S11"][1] == pytest.approx(1 / 3, rel=1e-6)
    assert ac.s_phase_deg(curve_set)["S12"][2] == pytest.approx(180.0)


def test_missing_s_codes_are_reported(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    from dataclasses import replace

    broken = replace(curve_set, codes=tuple(c for c in curve_set.codes if c != 911))
    with pytest.raises(ValueError, match="S11"):
        ac.s_parameters(broken)


# ---------------------------------------------------------------- Y 矩阵


def test_y_matrix_and_s_conversion(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    y = ac.y_parameters(curve_set, width_um=100.0)
    assert y.shape == (3, 3, 3)
    # 器件导纳已翻正：1e-4 S/µm × 100µm
    assert y[1, 1, 1].real == pytest.approx(0.01)
    assert y[1, 2, 2].real == pytest.approx(0.01)
    assert y[0].real.max() == pytest.approx(0.0)

    two_port = ac.select_ports(y, (2, 1))
    calculated = ac.y_to_s(two_port)
    logged = ac.s_parameters(curve_set)
    matrix = np.array([
        [[logged["S11"][i], logged["S12"][i]],
         [logged["S21"][i], logged["S22"][i]]]
        for i in range(curve_set.points)
    ])
    np.testing.assert_allclose(calculated, matrix, rtol=1e-9, atol=1e-12)


def test_y_width_scaling(fixtures: Path) -> None:
    """宽度进 Z0·W：1µm 宽时 A=0.005，S=(1-A)/(1+A)=0.99005。"""
    curve_set = _read(fixtures)
    y = ac.select_ports(ac.y_parameters(curve_set, width_um=1.0), (2, 1))
    assert y[1, 0, 0].real == pytest.approx(1e-4)
    s = ac.y_to_s(y)
    assert s[1, 0, 0].real == pytest.approx((1 - 0.005) / (1 + 0.005))


def test_y_requires_complete_pairs(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    from dataclasses import replace

    broken = replace(curve_set, codes=tuple(c for c in curve_set.codes if c != 2001001))
    with pytest.raises(ValueError, match="不成对"):
        ac.y_parameters(broken)


# ---------------------------------------------------------------- 判据


def test_passivity_margin_positive_and_negative() -> None:
    passive = np.array([[[0.01, 0.002], [0.002, 0.01]]], dtype=complex)
    assert ac.passivity_margin(passive)[0] == pytest.approx(0.008)

    active = np.array([[[0.01, 0.0], [0.05, 0.01]]], dtype=complex)
    assert ac.passivity_margin(active)[0] == pytest.approx(-0.015)


def test_reciprocity_error() -> None:
    reciprocal = np.array([[[0.01, 0.002], [0.002, 0.01]]], dtype=complex)
    assert ac.reciprocity_error(reciprocal)[0] == pytest.approx(0.0)

    non_reciprocal = np.array([[[0.01, 0.0], [0.05, 0.01]]], dtype=complex)
    assert ac.reciprocity_error(non_reciprocal)[0] == pytest.approx(0.05)


def test_metrics_are_pure_functions(fixtures: Path) -> None:
    """原语不改输入：重复调用给相同结果。"""
    curve_set = _read(fixtures)
    first = ac.s_parameters(curve_set)["S11"].copy()
    _ = ac.s_magnitude(curve_set)
    second = ac.s_parameters(curve_set)["S11"]
    np.testing.assert_array_equal(first, second)
