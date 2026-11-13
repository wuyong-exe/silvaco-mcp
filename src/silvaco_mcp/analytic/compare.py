"""仿真结果与解析解的偏差量化。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np

from ..models import CurveSet

Reference = Callable[[np.ndarray], np.ndarray] | Sequence[float] | np.ndarray


@dataclass(frozen=True)
class Deviation:
    """一次对照的结果。"""

    points: int
    max_abs: float
    max_rel: float
    rms: float

    def as_dict(self) -> dict[str, float | int]:
        return {
            "points": self.points,
            "max_abs": self.max_abs,
            "max_rel": self.max_rel,
            "rms": self.rms,
        }


def compare(
    x: np.ndarray,
    simulated: np.ndarray,
    reference: Reference,
    *,
    rel_floor: float = 0.0,
) -> Deviation:
    """比较仿真值与解析解。

    ``rel_floor`` 给相对误差设下限，避免参考值接近 0 时相对误差爆炸；
    设为 0 时只统计参考值非零的点。
    """
    x = np.asarray(x, dtype=float)
    simulated = np.asarray(simulated, dtype=float)
    if callable(reference):
        expected = np.asarray(reference(x), dtype=float)
    else:
        expected = np.asarray(reference, dtype=float)
        if expected.shape != simulated.shape:
            raise ValueError(
                f"参考值与仿真形状不一致: {expected.shape} vs {simulated.shape}"
            )

    mask = np.isfinite(x) & np.isfinite(simulated) & np.isfinite(expected)
    if not np.any(mask):
        raise ValueError("没有可比对的有限值点")

    difference = simulated[mask] - expected[mask]
    magnitude = np.abs(expected[mask])
    scale = np.maximum(magnitude, rel_floor)
    relative = np.abs(difference) / np.where(scale > 0, scale, np.nan)

    return Deviation(
        points=int(mask.sum()),
        max_abs=float(np.max(np.abs(difference))),
        max_rel=float(np.nanmax(relative)) if np.any(np.isfinite(relative)) else float("inf"),
        rms=float(np.sqrt(np.mean(difference * difference))),
    )


def compare_curve(
    curve_set: CurveSet,
    x_code: int,
    y_code: int,
    reference: Reference,
    *,
    rel_floor: float = 0.0,
) -> Deviation:
    """按码从 :class:`CurveSet` 取两列后比较。"""
    return compare(
        curve_set.signal(x_code).values,
        curve_set.signal(y_code).values,
        reference,
        rel_floor=rel_floor,
    )
