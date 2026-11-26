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

#: 净掺杂色表（TonyPlot 实测 17 档：p 型品红 → 结深蓝 → n 型青）
NET_DOPING_COLORS = (
    "#ff00ff", "#e500ff", "#cb00ff", "#b200ff", "#9800ff", "#7f00ff",
    "#6600ff", "#0000ff", "#0065ff", "#007fff", "#0099ff", "#00b2ff",
    "#00cbff", "#00e5ff", "#00ffff", "#00ffe5", "#00ffcb",
)

#: 净掺杂色表图例的刻度值（|log10(N)| 每 2 个数量级一档）
NET_DOPING_STEPS = (14, 12, 10, 8, 6, 4, 2, 0, 2, 4, 6, 8, 10, 12, 14)

_CMAPS: dict[str, object] = {}


#: TonyPlot 画布实测参数（07keshi 手动截图，800×600 px）
#: - 画布 8×6 in @ 100 dpi，外围灰底 #D8D8D8，绘图区白底黑框
#: - 绘图区 bbox (128,60)-(719,527) → 绝对位置直给，不用 tight_layout
#: - 刻度朝外，主/次刻度约 5/3 px；字号 8/7 pt 量级
TONYPLOT_FIGSIZE = (8.0, 6.0)
TONYPLOT_DPI = 100
TONYPLOT_BACKGROUND = "#d8d8d8"
TONYPLOT_AXES_RECT = (0.160, 0.1217, 0.7388, 0.7783)
TONYPLOT_AXES_RECT_CBAR = (0.160, 0.1217, 0.6550, 0.7783)
TONYPLOT_CBAR_RECT = (0.8450, 0.1217, 0.0200, 0.7783)
TONYPLOT_RC: dict[str, object] = {
    "font.size": 7.5,
    "axes.labelsize": 8,
    "axes.titlesize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "legend.title_fontsize": 7.5,
    "axes.linewidth": 0.8,
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.major.size": 5,
    "ytick.major.size": 5,
    "xtick.minor.size": 3,
    "ytick.minor.size": 3,
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "xtick.minor.width": 0.6,
    "ytick.minor.width": 0.6,
}


@contextmanager
def style() -> Iterator[None]:
    """在局部上下文中应用排版风格，退出即恢复。"""
    with mpl.rc_context(BASE_RC):
        yield


@contextmanager
def tonyplot_style() -> Iterator[None]:
    """TonyPlot 复刻风格的 rc 上下文（字号/刻度方向按 800×600@100dpi 反推）。"""
    with mpl.rc_context({**BASE_RC, **TONYPLOT_RC}):
        yield


def new_tonyplot_axes(*, colorbar: bool = False, dpi: int = TONYPLOT_DPI):
    """建一张 TonyPlot 版式的画布，返回 ``(figure, axes, cbar_axes|None)``。

    绘图区用绝对位置而不是 ``tight_layout``：参考图的留白比例是固定的，
    让布局算法重新分配就复刻不出来。
    """
    figure = Figure(figsize=TONYPLOT_FIGSIZE, dpi=dpi)
    figure.patch.set_facecolor(TONYPLOT_BACKGROUND)
    rect = TONYPLOT_AXES_RECT_CBAR if colorbar else TONYPLOT_AXES_RECT
    axes = figure.add_axes(rect, facecolor="white")
    cbar_axes = figure.add_axes(TONYPLOT_CBAR_RECT) if colorbar else None
    from matplotlib.ticker import AutoMinorLocator, FormatStrFormatter, MaxNLocator

    # 参考图实测：x 主刻度 0.2（2 µm 量程 10 格）、y 主刻度 1.0（4.3 µm 量程 4 格）
    axes.xaxis.set_major_locator(MaxNLocator(nbins=10, steps=[1, 2, 2.5, 5, 10]))
    axes.yaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
    for axis in (axes.xaxis, axes.yaxis):
        axis.set_minor_locator(AutoMinorLocator(4))
        axis.set_major_formatter(FormatStrFormatter("%g"))
    return figure, axes, cbar_axes


def plot_title(figure, tool: str | None, source_name: str | None) -> None:
    """两行标题：工具名 + ``Data from <文件>``（与 TonyPlot 一致，出处可追溯）。

    行位置实测自参考图：首行文字中心 y≈20 px、次行 y≈47 px（600 px 高）。
    """
    if tool:
        figure.text(0.5, 0.966, tool, ha="center", va="center", fontsize=8)
    if source_name:
        figure.text(
            0.5, 0.9217, f"Data from {source_name}", ha="center", va="center",
            fontsize=7.5,
        )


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


def net_doping_colormap():
    """净掺杂专用色表：p 型（品红）→ 结（深蓝）→ n 型（青）。"""
    key = "net_doping"
    if key not in _CMAPS:
        _CMAPS[key] = LinearSegmentedColormap.from_list(
            "net_doping", NET_DOPING_COLORS, N=256
        )
    return _CMAPS[key]


def new_figure(width_in: float, height_in: float, dpi: int) -> Figure:
    figure = Figure(figsize=(width_in, height_in), dpi=dpi)
    figure.patch.set_facecolor("white")
    return figure


def to_png(figure: Figure, dpi: int, *, facecolor=None) -> bytes:
    """把 Figure 渲染为 PNG 字节。

    不使用 ``pyplot.savefig``，避免依赖全局 figure 管理器。
    背景色默认取 figure 自身的（TonyPlot 版式是灰底，不能写死白色）。
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    FigureCanvasAgg(figure)
    buffer = io.BytesIO()
    figure.savefig(
        buffer, format="png", dpi=dpi,
        facecolor=facecolor or figure.get_facecolor(),
    )
    return buffer.getvalue()
