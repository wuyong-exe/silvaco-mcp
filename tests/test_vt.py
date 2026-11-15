from __future__ import annotations

import numpy as np
import pytest

from silvaco_mcp.exec.record import InputRef
from silvaco_mcp.metrics.recipes import run_mos_vt


def _piecewise_idvg(vt_true: float = 0.8, k: float = 1e-4, vd: float = 0.1):
    """分段线性 MOS Id-Vg：Vg<Vt 时截止，之后线性区。

    已知答案：max-slope 切线交 x 轴于 Vt（斜率恒为 k），
    官方定义再减 Vd/2，所以配方返回 Vt_true - vd/2。
    """
    vg = np.linspace(0.0, 3.0, 61)
    ids = np.where(vg <= vt_true, 1e-14, k * (vg - vt_true) * vd)
    return vg, ids


def test_vt_recovers_known_threshold() -> None:
    vg, ids = _piecewise_idvg(vt_true=0.8, vd=0.1)
    envelope = run_mos_vt(vg, ids, [InputRef(file="synthetic", sha256="ab")],
                          drain_voltage=0.1)
    assert envelope.value == pytest.approx(0.8 - 0.05, abs=0.05)
    assert envelope.verification == "analytic-pass"
    envelope.validate()


def test_vt_is_definition_not_comparison() -> None:
    """语义确认：该配方是官方 extract 定义的复刻，
    对仿真数据默认 unverified 语义由 note 说明——这里只断言字段齐全。"""
    vg, ids = _piecewise_idvg()
    envelope = run_mos_vt(vg, ids, [InputRef(file="synthetic", sha256="ab")],
                          drain_voltage=0.1)
    assert envelope.recipe == "mos.vt.max-slope@1"
    assert envelope.source == "derived"
    assert envelope.assumptions


def test_vt_rejects_insufficient_points() -> None:
    vg = np.array([0.0, 1.0, 2.0])
    ids = np.array([0.0, 1e-5, 2e-5])
    envelope = run_mos_vt(vg, ids, [InputRef(file="synthetic", sha256="ab")])
    assert envelope.verification == "failed"
    assert "少于" in (envelope.note or "")
