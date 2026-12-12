"""1D 深度剖面渲染：折线图，不是三角云图。

`render_field` / `render_materials` 依赖三角网格，1D `Coord1D` 不适用。
这里复用 TonyPlot 版式（灰底、两行标题），把深度放在横轴、浓度放在纵轴；
浓度类默认对数纵轴。
"""

from __future__ import annotations

import numpy as np

from ..models import Structure
from .style import (
    TONYPLOT_DPI,
    new_tonyplot_axes,
    plot_title,
    to_png,
    tonyplot_style,
)


def render_profile_1d(
    structure: Structure,
    code: int,
    *,
    log_y: bool = True,
    dpi: int = TONYPLOT_DPI,
    max_points: int = 4000,
) -> bytes:
    """把 1D 结构的某个字段画成 浓度-深度 曲线，返回 PNG 字节。"""
    if structure.dimension != 1 or structure.depth is None:
        raise ValueError("不是 1D 结构（dimension != 1）")
    depth = np.asarray(structure.depth, dtype=float)
    values = np.asarray(structure.field(code), dtype=float)
    order = np.argsort(depth)
    depth, values = depth[order], values[order]

    mask = np.isfinite(depth) & np.isfinite(values)
    if log_y:
        mask &= values > 0
    if not np.any(mask):
        raise ValueError(f"字段 {code} 没有可绘制的数据（log_y={log_y}）")
    x, y = depth[mask], values[mask]
    if max_points > 0 and x.size > max_points:
        index = np.unique(np.linspace(0, x.size - 1, max_points).astype(int))
        x, y = x[index], y[index]

    label = structure.code_labels.get(code) or f"code:{code}"
    with tonyplot_style():
        figure, axes, _ = new_tonyplot_axes(dpi=dpi)
        axes.plot(x, y, color="#cc0000", linewidth=0.9)
        if log_y:
            axes.set_yscale("log")
        axes.set_xlabel("Depth (um)")
        axes.set_ylabel(label)
        plot_title(figure, structure.meta.tool, structure.source.name)
        return to_png(figure, dpi)
