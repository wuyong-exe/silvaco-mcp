"""渲染公共设施。

刻意**不使用 ``pyplot``**：它维护全局图形状态与全局 rcParams，
在服务端并发调用时会互相污染。这里只用 ``Figure`` + ``FigureCanvasAgg``，
样式通过 ``matplotlib.rc_context`` 局部生效。
"""

from __future__ import annotations

import io
from contextlib import contextmanager
from typing import Iterator

import matplotlib as mpl
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure

# 出版排版风格：细轴线、向内刻度、小字号（与 TonyPlotPy 的取向一致）
BASE_RC: dict[str, object] = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans", "sans-serif"],
    "font.size": 8,
    "axes.labelsize": 9,
    "axes.titlesize": 9,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 7.5,
    "axes.linewidth": 0.8,
    "xtick.direction": "in",
    "ytick.direction": "in",
    "xtick.major.size": 4,
    "ytick.major.size": 4,
    "xtick.minor.size": 2,
    "ytick.minor.size": 2,
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "xtick.minor.width": 0.6,
    "ytick.minor.width": 0.6,
    "lines.linewidth": 1.2,
    "figure.facecolor": "white",
    "savefig.facecolor": "white",
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
}

# TonyPlot 常用的连续色表（由低到高），近似还原
TONYPLOT_COLORS = (
    "#ff00ff", "#e500ff", "#c700ff", "#ac00ff", "#9500ff", "#7500ff",
    "#6200ff", "#0000ff", "#0064ff", "#0076ff", "#0097ff", "#00afff",
    "#00c7ff", "#00e4ff", "#00ffff", "#00ffe4", "#00ffc7", "#00ffb1",
    "#00ff92", "#00ff76", "#2bff00", "#75ff00", "#b0ff00", "#c8ff00",
    "#e4ff00", "#ffff00", "#ffe500", "#ffca00", "#ffac00", "#ff9500",
    "#ff7500", "#ff6100", "#ff2300", "#ff0000",
)

_CMAPS: dict[str, object] = {}


@contextmanager
def style() -> Iterator[None]:
    """在局部上下文中应用排版风格，退出即恢复。"""
    with mpl.rc_context(BASE_RC):
        yield


def colormap(name: str = "tonyplot"):
    """取色表；``tonyplot`` 为内置近似色表，其余透传给 matplotlib。"""
    if name == "tonyplot":
        key = "tonyplot"
        if key not in _CMAPS:
            _CMAPS[key] = LinearSegmentedColormap.from_list(
                "tonyplot_approx", TONYPLOT_COLORS, N=256
            )
        return _CMAPS[key]
    return mpl.colormaps[name]


def new_figure(width_in: float, height_in: float, dpi: int) -> Figure:
    figure = Figure(figsize=(width_in, height_in), dpi=dpi)
    figure.patch.set_facecolor("white")
    return figure


def to_png(figure: Figure, dpi: int) -> bytes:
    """把 Figure 渲染为 PNG 字节。

    不使用 ``pyplot.savefig``，避免依赖全局 figure 管理器。
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    FigureCanvasAgg(figure)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=dpi, facecolor="white")
    return buffer.getvalue()
