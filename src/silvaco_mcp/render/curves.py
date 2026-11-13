"""把 :class:`CurveSet` 渲染成 PNG。

完整数据留在模型里；渲染时才会抽稀，避免 agent 拿到几万个点。
"""

from __future__ import annotations

import numpy as np

from ..models import CurveSet, Signal
from .style import TONYPLOT_COLORS, new_figure, style, to_png

_COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b",
           "#e377c2", "#7f7f7f", "#bcbd22", "#17becf")


def render_curves(
    curve_set: CurveSet,
    x_code: int,
    y_codes: tuple[int, ...] | list[int] | None = None,
    *,
    log_x: bool = False,
    log_y: bool = False,
    title: str | None = None,
    width_in: float = 6.4,
    height_in: float = 4.2,
    dpi: int = 150,
    max_points: int = 4000,
    grid: bool = True,
) -> bytes:
    """渲染曲线，返回 PNG 字节。

    ``y_codes`` 省略时绘制除 ``x_code`` 之外的全部信号。
    点数超过 ``max_points`` 时按等间隔抽稀（保留首尾点）。
    """
    x_signal = curve_set.signal(x_code)
    if y_codes is None:
        codes = tuple(code for code in curve_set.codes if code != x_code)
    else:
        codes = tuple(y_codes)
    if not codes:
        raise ValueError("没有可绘制的纵轴信号")

    signals: list[Signal] = [curve_set.signal(code) for code in codes]
    x_all = x_signal.values

    with style():
        figure = new_figure(width_in, height_in, dpi)
        axes = figure.add_subplot(1, 1, 1)

        plotted = 0
        for index, signal in enumerate(signals):
            y_all = signal.values
            length = min(x_all.size, y_all.size)
            mask = np.isfinite(x_all[:length]) & np.isfinite(y_all[:length])
            if log_x:
                mask &= x_all[:length] > 0
            if log_y:
                mask &= y_all[:length] > 0
            if not np.any(mask):
                continue
            x = x_all[:length][mask]
            y = y_all[:length][mask]
            x, y = _decimate(x, y, max_points)
            axes.plot(
                x, y,
                color=_COLORS[index % len(_COLORS)],
                label=signal.label,
                linewidth=1.2,
            )
            plotted += 1

        if plotted == 0:
            raise ValueError("所选横纵轴在该标度下没有有效数据（检查非正值与 NaN）")

        axes.set_xscale("log" if log_x else "linear")
        axes.set_yscale("log" if log_y else "linear")
        axes.set_xlabel(x_signal.label)
        if len(signals) == 1:
            axes.set_ylabel(signals[0].label)
        else:
            axes.set_ylabel("Value")
        if title:
            axes.set_title(title)
        if grid:
            axes.grid(True, color="#d9d9d9", linewidth=0.45)
            axes.set_axisbelow(True)
        axes.legend(frameon=False, labelspacing=0.3)
        for spine in axes.spines.values():
            spine.set_linewidth(0.8)
        figure.tight_layout(pad=0.5)
        return to_png(figure, dpi)


def _decimate(x: np.ndarray, y: np.ndarray, max_points: int) -> tuple[np.ndarray, np.ndarray]:
    if max_points <= 0 or x.size <= max_points:
        return x, y
    index = np.linspace(0, x.size - 1, max_points).astype(int)
    index = np.unique(index)
    return x[index], y[index]


def signal_colors(count: int) -> tuple[str, ...]:
    """供上层统一配色（曲线与图例）。"""
    if count <= len(_COLORS):
        return _COLORS[:count]
    return tuple(TONYPLOT_COLORS[i % len(TONYPLOT_COLORS)] for i in range(count))
