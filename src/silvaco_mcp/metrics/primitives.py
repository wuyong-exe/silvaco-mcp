"""数学原语：给物理配方用的纯计算工具。

原则：这一层**只回答数学问题**，不声称算出了某个器件参数。
所有拟合/提取函数返回结果对象并携带残差，让上层配方与信封如实转述。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class LinearFit:
    slope: float
    intercept: float
    r2: float
    points: int

    def value_at(self, x: float) -> float:
        return self.slope * x + self.intercept


def linear_fit(x: np.ndarray, y: np.ndarray) -> LinearFit:
    """最小二乘线性拟合，返回斜率/截距/R²。

    ``r2`` 是拟合优度，配方的适用性检查（如 r²≥0.995）直接用它。
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size != y.size:
        raise ValueError("x 与 y 长度不一致")
    if x.size < 2:
        raise ValueError("线性拟合至少需要 2 个点")
    slope, intercept = np.polyfit(x, y, 1)
    predicted = slope * x + intercept
    ss_res = float(np.sum((y - predicted) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    return LinearFit(slope=float(slope), intercept=float(intercept),
                     r2=r2, points=int(x.size))


def value_at(x_arr: np.ndarray, y_arr: np.ndarray, x: float) -> float:
    """单点插值（线性），越界抛错而不是外推。"""
    x_arr = np.asarray(x_arr, dtype=float)
    y_arr = np.asarray(y_arr, dtype=float)
    if x < x_arr.min() or x > x_arr.max():
        raise ValueError(f"x={x:g} 超出数据范围 [{x_arr.min():g}, {x_arr.max():g}]")
    return float(np.interp(x, x_arr, y_arr))


def extrema(y: np.ndarray) -> dict[str, float | int]:
    """极值及位置。"""
    y = np.asarray(y, dtype=float)
    if y.size == 0:
        raise ValueError("空数组没有极值")
    return {
        "min": float(y.min()), "argmin": int(y.argmin()),
        "max": float(y.max()), "argmax": int(y.argmax()),
    }


def max_slope_point(x: np.ndarray, y: np.ndarray) -> dict[str, float | int]:
    """数值差分找 |dy/dx| 最大的点（阈值电压类配方的底座之一）。"""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size < 2:
        raise ValueError("至少需要 2 个点")
    dx = np.diff(x)
    dy = np.diff(y)
    valid = dx > 0
    if not np.any(valid):
        raise ValueError("x 必须严格递增才能差分")
    slopes = np.where(valid, dy / np.where(dx == 0, 1, dx), 0.0)
    index = int(np.argmax(np.abs(slopes)))
    return {
        "index": index,
        "x": float(x[index]),
        "y": float(y[index]),
        "slope": float(slopes[index]),
    }


def tangent_intercept(x: np.ndarray, y: np.ndarray, index: int) -> float:
    """过第 ``index`` 个数据点的切线与 x 轴的交点（max-slope Vth 配方的核心）。"""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if not 0 <= index < x.size - 1:
        raise ValueError("index 越界")
    dx = x[index + 1] - x[index]
    if dx == 0:
        raise ValueError("该点处 x 无增量，无法求切线")
    slope = (y[index + 1] - y[index]) / dx
    if slope == 0:
        raise ValueError("切线斜率为零，与 x 轴无交点")
    return float(x[index] - y[index] / slope)


def integrate(x: np.ndarray, y: np.ndarray) -> float:
    """梯形积分。"""
    trapz = getattr(np, "trapezoid", None) or np.trapz
    return float(trapz(np.asarray(y, dtype=float), np.asarray(x, dtype=float)))


def column_intervals(
    xy: np.ndarray,
    triangles: np.ndarray,
    triangle_material: np.ndarray,
    x_target: float,
) -> list[dict[str, float | int]]:
    """沿竖直直线 x=x_target 精确提取材料区间（自上而下）。

    使用 matplotlib 的三角查找器在细网格上判定材料归属，边界精度由
    网格步长（跨度/1500，通常 <0.001 µm）决定——质心近似会系统性内缩，
    无法满足基准对照的容差。返回区间为 ``{y_top, y_bottom, material}``。
    """
    from matplotlib.tri import Triangulation

    if triangles.size == 0:
        return []
    y_min, y_max = float(xy[:, 1].min()), float(xy[:, 1].max())
    if y_max <= y_min:
        return []
    triangulation = Triangulation(xy[:, 0], xy[:, 1], triangles)
    finder = triangulation.get_trifinder()
    step = (y_max - y_min) / 1500.0
    ys = np.arange(y_min, y_max + step, step)
    indices = finder(np.full(ys.shape, x_target), ys)

    intervals: list[list[float]] = []
    for y, index in zip(ys.tolist(), indices.tolist()):
        material = int(triangle_material[index]) if index >= 0 else -1
        if intervals and intervals[-1][2] == material:
            intervals[-1][1] = y
        else:
            intervals.append([y, y, material])
    return [
        {"y_top": a, "y_bottom": b, "material": m}
        for a, b, m in intervals
        if m >= 0 and (b - a) > 0
    ]
