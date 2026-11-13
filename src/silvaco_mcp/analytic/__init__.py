"""解析对照库：教科书解析解 + 偏差量化。"""

from __future__ import annotations

from .compare import Deviation, compare, compare_curve
from .ideal import (
    EPS0,
    EPS0_CM,
    EPS_R_SI,
    EPS_R_SIO2,
    K_B,
    NI_SI_300,
    Q_E,
    builtin_potential,
    depletion_width,
    ideal_diode_current,
    junction_capacitance,
    mos_capacitance,
    saturation_current,
    surface_potential,
    thermal_voltage,
)

__all__ = [
    "EPS0",
    "EPS0_CM",
    "EPS_R_SI",
    "EPS_R_SIO2",
    "K_B",
    "NI_SI_300",
    "Q_E",
    "Deviation",
    "builtin_potential",
    "compare",
    "compare_curve",
    "depletion_width",
    "ideal_diode_current",
    "junction_capacitance",
    "mos_capacitance",
    "saturation_current",
    "surface_potential",
    "thermal_voltage",
]
