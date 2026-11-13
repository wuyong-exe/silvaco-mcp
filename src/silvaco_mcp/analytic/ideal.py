"""教科书解析解。

这些函数的用途是**给仿真结果做对照**，不是替代仿真：
理想情形下的解析式可以完全自动化地量化偏差。

约定：
- 浓度单位 ``cm^-3``，长度 ``cm``，面积 ``cm^2``，电压 ``V``，电流 ``A``
- 硅材料参数集中在此文件顶部，允许调用方覆盖
"""

from __future__ import annotations

import math
import sys

# --- 物理常数（SI） ---
Q_E = 1.602176634e-19       # C
K_B = 1.380649e-23          # J/K
EPS0 = 8.8541878128e-12     # F/m
#: 同一常数换成 cm 制：1 F/m = 0.01 F/cm，故 eps0 = 8.854e-14 F/cm
EPS0_CM = EPS0 * 1e-2       # F/cm

# --- 硅材料参数 ---
EPS_R_SI = 11.7
EPS_R_SIO2 = 3.9
NI_SI_300 = 1.0e10          # cm^-3，300 K
T_REFERENCE = 300.0         # K


def thermal_voltage(temperature: float = T_REFERENCE) -> float:
    """热电压 ``kT/q``（V）。"""
    if temperature <= 0:
        raise ValueError("温度必须为正（K）")
    return K_B * temperature / Q_E


def builtin_potential(
    acceptor: float,
    donor: float,
    *,
    ni: float = NI_SI_300,
    temperature: float = T_REFERENCE,
) -> float:
    """突变结内建电势 ``Vbi = Vt * ln(Na*Nd/ni^2)``（V）。

    注意 ``ni`` 与 ``temperature`` 必须自洽：默认 ``ni`` 是 300 K 的值。
    若在其它温度下使用，请显式传入该温度对应的 ``ni``，否则结果会偏大。
    """
    if acceptor <= 0 or donor <= 0 or ni <= 0:
        raise ValueError("浓度与 ni 必须为正")
    return thermal_voltage(temperature) * math.log(acceptor * donor / (ni * ni))


def depletion_width(
    acceptor: float,
    donor: float,
    vbi: float,
    *,
    bias: float = 0.0,
    eps_r: float = EPS_R_SI,
) -> float:
    """突变结耗尽层总宽度（cm）。正向 ``bias`` 减小宽度。"""
    if acceptor <= 0 or donor <= 0:
        raise ValueError("浓度必须为正")
    available = vbi - bias
    if available <= 0:
        raise ValueError("vbi - bias 必须为正（结已进入大注入区，本式不适用）")
    eps = eps_r * EPS0
    na = acceptor * 1e6  # cm^-3 → m^-3
    nd = donor * 1e6
    width_m = math.sqrt(2.0 * eps * available / Q_E * (1.0 / na + 1.0 / nd))
    return width_m * 100.0  # m → cm


def junction_capacitance(
    area: float,
    acceptor: float,
    donor: float,
    vbi: float,
    *,
    bias: float = 0.0,
    eps_r: float = EPS_R_SI,
) -> float:
    """突变结势垒电容 ``C = eps*A/W``（F）。"""
    if area <= 0:
        raise ValueError("面积必须为正")
    width = depletion_width(acceptor, donor, vbi, bias=bias, eps_r=eps_r)
    eps = eps_r * EPS0
    area_m2 = area * 1e-4
    return eps * area_m2 / (width * 1e-2)


def ideal_diode_current(
    voltage: float,
    saturation_current: float,
    *,
    ideality: float = 1.0,
    temperature: float = T_REFERENCE,
) -> float:
    """理想二极管 ``I = Is*(exp(V/(n*Vt)) - 1)``（A）。

    超出浮点表示范围时抛 :class:`OverflowError`，**不做静默钳位**——
    钳位会让电流在大正偏下停止增长，看起来像物理饱和，实际是数值假象。
    """
    if ideality <= 0:
        raise ValueError("理想因子必须为正")
    if saturation_current <= 0:
        raise ValueError("饱和电流必须为正")
    vt = thermal_voltage(temperature) * ideality
    exponent = voltage / vt
    limit = math.log(sys.float_info.max / saturation_current)
    if exponent > limit:
        raise OverflowError(
            f"正向偏压 {voltage:g} V 使电流超出浮点范围；"
            "该电压已不适合用理想二极管解析式对照"
        )
    return saturation_current * math.expm1(exponent)


def saturation_current(
    area: float,
    ni: float,
    acceptor: float,
    donor: float,
    *,
    diffusivity_n: float,
    diffusivity_p: float,
    length_n: float,
    length_p: float,
) -> float:
    """长基区扩散饱和电流（A）。

    ``Js = q*ni^2*(Dp/(Nd*Lp) + Dn/(Na*Ln))``，再乘面积。
    扩散系数单位 ``cm^2/s``，扩散长度单位 ``cm``。
    """
    if min(area, ni, acceptor, donor, diffusivity_n, diffusivity_p,
           length_n, length_p) <= 0:
        raise ValueError("饱和电流参数必须为正")
    js = Q_E * ni * ni * (
        diffusivity_p / (donor * length_p) + diffusivity_n / (acceptor * length_n)
    )
    return js * area


def surface_potential(
    gate_voltage: float,
    acceptor: float,
    oxide_capacitance: float,
    *,
    flat_band: float = 0.0,
    eps_r: float = EPS_R_SI,
) -> float:
    """由栅压反解表面势 ``psi_s``（耗尽近似，``cm`` / ``F/cm^2`` 制）。

    解 ``Vg - Vfb = psi_s + sqrt(2*eps*q*Na*psi_s)/Cox``。
    用二分法，单点调用开销可忽略。

    注意：本式不限制 ``psi_s <= 2*phi_F``，强反型后结果不再有物理意义。
    """
    if acceptor <= 0 or oxide_capacitance <= 0:
        raise ValueError("掺杂浓度与氧化层电容必须为正")
    target = gate_voltage - flat_band
    if target <= 0:
        return 0.0

    eps = eps_r * EPS0_CM  # F/cm（1 F/m = 0.01 F/cm）
    na = acceptor
    q = Q_E

    def residual(psi_s: float) -> float:
        return psi_s + math.sqrt(2.0 * eps * q * na * psi_s) / oxide_capacitance - target

    low, high = 0.0, max(target, 1e-6)
    for _ in range(100):
        middle = 0.5 * (low + high)
        if residual(middle) > 0:
            high = middle
        else:
            low = middle
    return 0.5 * (low + high)


def mos_capacitance(
    gate_voltage: float,
    acceptor: float,
    oxide_thickness: float,
    *,
    area: float = 1.0,
    flat_band: float = 0.0,
    eps_r_si: float = EPS_R_SI,
    eps_r_ox: float = EPS_R_SIO2,
) -> float:
    """MOS 结构耗尽近似下的总电容（F）。

    ``C = (1/Cox + 1/Cdep)^-1``，``Cdep = eps_si*W^-1``。
    只在耗尽区有效：不包含反型层电荷，强反型后本式会低估电容。
    """
    if oxide_thickness <= 0:
        raise ValueError("氧化层厚度必须为正（单位 cm）")
    cox = eps_r_ox * EPS0_CM / oxide_thickness  # F/cm^2
    psi_s = surface_potential(
        gate_voltage, acceptor, cox, flat_band=flat_band, eps_r=eps_r_si,
    )
    eps_si = eps_r_si * EPS0_CM  # F/cm
    if psi_s <= 0:
        cdep = math.inf
    else:
        width = math.sqrt(2.0 * eps_si * psi_s / (Q_E * acceptor))
        cdep = eps_si / width
    total = 1.0 / (1.0 / cox + 1.0 / cdep)
    return total * area
