"""瞬态波形：数学原语（不是物理指标）。

只回答"给定时间序列，如何算稳态/上升/下降/过冲/调节时间"。
每个返回都带 ``definition``，因为不同定义给出不同数值：

- ``steady_value``：末段均值，默认最后 10% 点
- ``rise_time``：初值 → 稳态的 10% 与 90% 两个穿越点之间（线性插值）
- ``fall_time``：反向（90% → 10%）
- ``overshoot``：``(max - steady) / |steady|``
- ``settling_time``：最后一次离开 ``steady ± tolerance·|steady|`` 之后的时间

这些值要进证据链时只能走 ``record_values``（强制 ``unverified``）。
"""

from __future__ import annotations

import math

import numpy as np


def _series(time, values) -> tuple[np.ndarray, np.ndarray]:
    t = np.asarray(time, dtype=float)
    v = np.asarray(values, dtype=float)
    if t.ndim != 1 or v.ndim != 1 or t.size != v.size:
        raise ValueError("time 与 values 必须是一维且等长")
    if t.size < 2:
        raise ValueError("至少需要 2 个点")
    order = np.argsort(t)
    return t[order], v[order]


def steady_value(time, values, *, tail_fraction: float = 0.1) -> dict:
    """末段均值（默认最后 10% 的点）。"""
    t, v = _series(time, values)
    if not 0.0 < tail_fraction <= 1.0:
        raise ValueError("tail_fraction 必须在 (0, 1]")
    count = max(1, math.ceil(v.size * tail_fraction))
    value = float(np.mean(v[-count:]))
    return {
        "value": value,
        "definition": f"最后 {tail_fraction:.0%} 点（{count} 点）的算术平均",
        "tail_points": count,
    }


def _crossing(t: np.ndarray, v: np.ndarray, level: float) -> float | None:
    """线性插值求首次穿越 level 的时间。"""
    for index in range(1, v.size):
        previous, current = v[index - 1], v[index]
        if (previous - level) * (current - level) <= 0 and current != previous:
            fraction = (level - previous) / (current - previous)
            return float(t[index - 1] + fraction * (t[index] - t[index - 1]))
    return None


def rise_time(
    time,
    values,
    *,
    low: float = 0.1,
    high: float = 0.9,
    steady: float | None = None,
    initial: float | None = None,
) -> dict:
    """上升时间：初值→稳态的 ``low`` 与 ``high`` 两个分位穿越点之差。

    默认 10%→90%；穿越点用相邻点线性插值。非单调或未穿越返回 ``None``。
    """
    t, v = _series(time, values)
    if not 0.0 <= low < high <= 1.0:
        raise ValueError("需要 0 <= low < high <= 1")
    base = float(v[0]) if initial is None else float(initial)
    target = steady_value(t, v)["value"] if steady is None else float(steady)
    if target == base:
        raise ValueError("初值与稳态相同，无法定义上升时间")
    low_level = base + low * (target - base)
    high_level = base + high * (target - base)
    low_time = _crossing(t, v, low_level)
    high_time = _crossing(t, v, high_level)
    value = None if low_time is None or high_time is None else high_time - low_time
    return {
        "value": value,
        "low_time": low_time,
        "high_time": high_time,
        "definition": (
            f"初值到稳态的 {low:.0%}→{high:.0%} 穿越点之差"
            f"（initial={base:g}, steady={target:g}，线性插值）"
        ),
    }


def fall_time(
    time,
    values,
    *,
    high: float = 0.9,
    low: float = 0.1,
    steady: float | None = None,
    initial: float | None = None,
) -> dict:
    """下降时间：初值→稳态的 ``high`` 与 ``low`` 两个分位穿越点之差。"""
    t, v = _series(time, values)
    if not 0.0 <= low < high <= 1.0:
        raise ValueError("需要 0 <= low < high <= 1")
    base = float(v[0]) if initial is None else float(initial)
    target = steady_value(t, v)["value"] if steady is None else float(steady)
    if target == base:
        raise ValueError("初值与稳态相同，无法定义下降时间")
    high_level = base + high * (target - base)
    low_level = base + low * (target - base)
    high_time = _crossing(t, v, high_level)
    low_time = _crossing(t, v, low_level)
    value = None if low_time is None or high_time is None else abs(low_time - high_time)
    return {
        "value": value,
        "high_time": high_time,
        "low_time": low_time,
        "definition": (
            f"初值到稳态的 {high:.0%}→{low:.0%} 穿越点之差"
            f"（initial={base:g}, steady={target:g}，线性插值）"
        ),
    }


def overshoot(time, values, *, steady: float | None = None) -> dict:
    """过冲：``(max - steady) / |steady|``。"""
    t, v = _series(time, values)
    target = steady_value(t, v)["value"] if steady is None else float(steady)
    if target == 0.0:
        raise ValueError("稳态为 0，过冲无定义")
    peak = float(np.max(v))
    return {
        "value": (peak - target) / abs(target),
        "peak": peak,
        "steady": target,
        "definition": "(max - steady) / |steady|",
    }


def settling_time(
    time,
    values,
    *,
    tolerance: float = 0.02,
    steady: float | None = None,
) -> dict:
    """调节时间：最后一次离开 ``steady ± tolerance·|steady|`` 之后的时间。"""
    t, v = _series(time, values)
    if tolerance <= 0:
        raise ValueError("tolerance 必须为正")
    target = steady_value(t, v)["value"] if steady is None else float(steady)
    band = tolerance * abs(target)
    outside = np.flatnonzero(np.abs(v - target) > band)
    if outside.size == 0:
        value = float(t[0])
    elif outside[-1] + 1 < t.size:
        value = float(t[outside[-1] + 1])
    else:
        value = None
    return {
        "value": value,
        "steady": target,
        "band": band,
        "definition": (
            f"最后一次离开 steady±{tolerance:.1%}·|steady| 之后的时间"
        ),
    }
