"""把 :class:`CurveSet` 渲染成 PNG。

完整数据留在模型里；渲染时才会抽稀，避免 agent 拿到几万个点。

版式复刻 TonyPlot（取向 A，基准 `tonyplot-idvg-mos1ex01.png`）：同一张
800×600 画布、红色实线 + 每点 ``x`` 标记、无网格、图例右上带框、
两行标题（工具名 + 出处）。
"""

from __future__ import annotations

import math

import numpy as np

from ..models import CurveSet, Signal
from .style import (
    TONYPLOT_DPI,
    TONYPLOT_COLORS,
    new_tonyplot_axes,
    plot_title,
    to_png,
    tonyplot_style,
)

#: TonyPlot 曲线默认配色（首条为红色）；多曲线时依次取用
_COLORS = ("#ff0000", "#00a000", "#0000ff", "#ff8000", "#800080", "#008080",
           "#c000c0", "#606060")


def _tonyplot_label(label: str | None) -> str:
    """``gate voltage (V)`` → ``Gate Voltage (V)``：TonyPlot 把标题首字母大写。"""
    if not label:
        return ""
    head, sep, tail = label.partition("(")
    head = head.strip()
    if head:
        head = " ".join(word[:1].upper() + word[1:] for word in head.split())
    return f"{head} {sep}{tail}".strip() if sep else head


def _sci_tick(value, _position=None) -> str:
    """TonyPlot 的刻度写法：``4x10^-05``（量级过小/过大时）。"""
    if value == 0:
        return "0"
    magnitude = abs(value)
    if 1e-2 <= magnitude < 1e4:
        return f"{value:g}"
    exponent = int(math.floor(math.log10(magnitude)))
    mantissa = value / 10 ** exponent
    return f"${mantissa:.0f}\\mathrm{{x}}10^{{{exponent:+03d}}}$"


def render_curves(
    curve_set: CurveSet,
    x_code: int,
    y_codes: tuple[int, ...] | list[int] | None = None,
    *,
    log_x: bool = False,
    log_y: bool = False,
    title: str | None = None,
    dpi: int = TONYPLOT_DPI,
    max_points: int = 4000,
    grid: bool = False,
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

    with tonyplot_style():
        figure, axes, _ = new_tonyplot_axes(dpi=dpi)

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
                marker="x",
                markersize=4,
                markeredgewidth=0.8,
                label=_tonyplot_label(signal.label),
                linewidth=0.8,
            )
            plotted += 1

        if plotted == 0:
            raise ValueError("所选横纵轴在该标度下没有有效数据（检查非正值与 NaN）")

        axes.set_xscale("log" if log_x else "linear")
        axes.set_yscale("log" if log_y else "linear")
        # set_*scale 会把主刻度格式重置回默认（0.0 而非 0），这里补回来
        from matplotlib.ticker import FormatStrFormatter

        if not log_x:
            axes.xaxis.set_major_formatter(FormatStrFormatter("%g"))
        axes.set_xlabel(_tonyplot_label(x_signal.label))
        axes.set_ylabel(
            _tonyplot_label(signals[0].label) if len(signals) == 1 else "Value"
        )
        if not log_y:
            axes.yaxis.set_major_formatter(_sci_tick)
        if grid:
            axes.grid(True, color="#d9d9d9", linewidth=0.45)
            axes.set_axisbelow(True)
        axes.legend(
            loc="upper right", bbox_to_anchor=(0.984, 1.0),
            frameon=True, fancybox=False, edgecolor="black",
            framealpha=1.0, fontsize=9, handlelength=3.6,
            borderpad=0.9, handletextpad=0.8, labelspacing=0.3,
            borderaxespad=0.75,
        )
        plot_title(
            figure,
            title or curve_set.meta.tool,
            curve_set.source.name if curve_set.source else None,
        )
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
