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


def top_surface_profile(
    xy: np.ndarray,
    triangles: np.ndarray,
    xs,
) -> np.ndarray:
    """沿竖直直线取样，返回每个 x 处材料**最上表面**的高度 ``h = -min(y)``。

    ``y`` 是深度轴（表面在 y≈0，沉积在负 y），所以"最上表面"是交点里
    最小的 y；没有材料覆盖的 x 返回 NaN。

    实现按三角单元的**边与竖直线求交**，不是"按节点列取最小 y"——后者在
    侧壁拐角会读到下层材料的节点，把台阶高度高估几倍（CMP/刻蚀量测的经典
    坑，且这个错误在多数指标上不暴露）。近垂直的退化边不参与插值（会插出
    伪值），改为把落在取样线上的端点计入候选；端点恰好落在线上时同样计入。
    """
    xy = np.asarray(xy, dtype=float)
    triangles = np.asarray(triangles, dtype=np.int32)
    xs = np.asarray(xs, dtype=float)
    if triangles.size == 0 or xy.size == 0:
        return np.full(xs.shape, np.nan, dtype=float)

    edges = np.vstack(
        (triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]])
    )
    x1 = xy[edges[:, 0], 0]
    y1 = xy[edges[:, 0], 1]
    x2 = xy[edges[:, 1], 0]
    y2 = xy[edges[:, 1], 1]
    low = np.minimum(x1, x2)
    high = np.maximum(x1, x2)
    x_span = float(xy[:, 0].max() - xy[:, 0].min()) or 1.0
    eps = 1e-9 * max(1.0, x_span)

    result = np.full(xs.shape, np.nan, dtype=float)
    for index, x0 in enumerate(xs):
        inside = (low - eps <= x0) & (x0 <= high + eps)
        if not np.any(inside):
            continue
        ex1, ey1 = x1[inside], y1[inside]
        ex2, ey2 = x2[inside], y2[inside]
        dx = ex2 - ex1
        vertical = np.abs(dx) <= eps

        candidates: list[np.ndarray] = []
        sloped = ~vertical
        if np.any(sloped):
            t = (x0 - ex1[sloped]) / dx[sloped]
            hit = (t >= -1e-9) & (t <= 1.0 + 1e-9)
            if np.any(hit):
                candidates.append(
                    ey1[sloped][hit] + t[hit] * (ey2[sloped][hit] - ey1[sloped][hit])
                )
        if np.any(vertical):
            on_line = np.abs(ex1[vertical] - x0) <= eps
            if np.any(on_line):
                candidates.append(ey1[vertical][on_line])
                candidates.append(ey2[vertical][on_line])

        if candidates:
            result[index] = -float(np.min(np.concatenate(candidates)))
    return result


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
