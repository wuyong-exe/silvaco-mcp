"""渲染层：纯函数，输入数据模型，输出 PNG 字节。"""

from __future__ import annotations

from .contours import boundary_segments, render_field, render_materials
from .curves import render_curves
from .profile1d import render_profile_1d
from .style import BASE_RC, TONYPLOT_COLORS, colormap

__all__ = [
    "BASE_RC",
    "TONYPLOT_COLORS",
    "boundary_segments",
    "colormap",
    "render_curves",
    "render_field",
    "render_materials",
    "render_profile_1d",
]
