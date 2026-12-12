"""1D 深度剖面：数学原语（不是物理指标）。

对应 Athena 的 `Coord1D` 结构（implant/diffusion 的自然产物）：节点只有深度，
没有三角网格。这里只做"按字段码取剖面 + 峰/剂量/结深"的数学计算；
物理意义与适用性由调用方声明，结果一律 `unverified`。
"""

from __future__ import annotations

import numpy as np

from ..models import Structure


def _require_1d(structure: Structure) -> np.ndarray:
    if structure.dimension != 1 or structure.depth is None:
        raise ValueError(
            "不是 1D 结构（dimension != 1）：深度剖面只适用于 Coord1D"
        )
    return structure.depth


def depth_profile(
    structure: Structure, code: int
) -> tuple[np.ndarray, np.ndarray]:
    """返回 ``(depth, values)``，按深度升序（0 在表面，向下增大）。"""
    depth = _require_1d(structure)
    values = structure.field(code)
    order = np.argsort(depth)
    return depth[order], values[order]


def peak(structure: Structure, code: int) -> dict:
    """剖面峰值及其深度。"""
    depth, values = depth_profile(structure, code)
    finite = np.isfinite(values)
    if not np.any(finite):
        raise ValueError(f"字段 {code} 全部为非有限值")
    masked = np.where(finite, values, -np.inf)
    index = int(np.argmax(masked))
    return {"code": code, "depth": float(depth[index]),
            "value": float(values[index])}


def surface_concentration(structure: Structure, code: int) -> float:
    """深度最小处的值（约定为表面 z=0）。"""
    depth, values = depth_profile(structure, code)
    return float(values[int(np.argmin(depth))])


def dose_integral(structure: Structure, code: int) -> dict:
    """``∫ N(z) dz``，浓度 cm^-3 × 深度 µm → cm^-2（×1e-4）。"""
    depth, values = depth_profile(structure, code)
    trapz = getattr(np, "trapezoid", None) or np.trapz
    integral = float(trapz(values, depth) * 1e-4)
    return {"code": code, "dose_cm2": integral, "unit": "cm^-2",
            "note": "∫ N dz，dz 以 µm 计，乘以 1e-4 换成 cm^-2"}


def net_doping(structure: Structure) -> tuple[np.ndarray, np.ndarray] | None:
    """``Nd - Na``（71/72）；只有一个时按有符号浓度处理。"""
    depth = _require_1d(structure)
    order = np.argsort(depth)
    if structure.has(71) and structure.has(72):
        net = structure.field(71) - structure.field(72)
    elif structure.has(71):
        net = structure.field(71).copy()
    elif structure.has(72):
        net = -structure.field(72)
    else:
        return None
    return depth[order], net[order]


def junction_depth(structure: Structure) -> dict:
    """结深：``Nd - Na`` 从表面向下第一次变号（含零）的深度。

    定义写进返回值；两种常见定义（过零点 / 1/e）结果不同，不要混用。
    """
    result = net_doping(structure)
    if result is None:
        return {"depth": None, "definition": "net-doping zero crossing",
                "reason": "结构里没有 71/72 掺杂场量"}
    depth, net = result
    for index in range(1, net.size):
        previous, current = float(net[index - 1]), float(net[index])
        if previous == 0.0:
            return {"depth": float(depth[index - 1]),
                    "definition": "net-doping zero crossing"}
        if (previous > 0) != (current > 0):
            # 线性插值到零点
            fraction = previous / (previous - current)
            crossing = depth[index - 1] + fraction * (depth[index] - depth[index - 1])
            return {"depth": float(crossing),
                    "definition": "net-doping zero crossing"}
    return {"depth": None, "definition": "net-doping zero crossing",
            "reason": "剖面内 Nd-Na 没有变号"}
