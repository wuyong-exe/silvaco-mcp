"""把 :class:`Structure` 的节点场量渲染成二维云图。"""

from __future__ import annotations

import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.colors import LogNorm, Normalize, SymLogNorm
from matplotlib.patches import Patch
from matplotlib.tri import Triangulation

from ..fields import describe_structure_code
from ..models import Structure
from .style import colormap, new_figure, style, to_png

#: Atlas 材料号中电极材料的约定值（实测 r 记录：r 2 91 / r 3 91）
ELECTRODE_MATERIAL = 91

#: SSF 区域材料标识 → 名称/配色。编号沿用 TonyPlotPy 的
#: material_renderer（MIT，见 NOTICE）；Atlas 侧 3=Silicon、91=Electrode
#: 已在本机 .str 上验证。1/2/3 的配色对齐官方 TonyPlot 的工艺剖面配色，
#: 便于与 TonyPlot 截图直接对照。
MATERIAL_TABLE: dict[int, tuple[str, str]] = {
    0: ("Gas", "#e2e8f0"),
    1: ("SiO2", "#1e96d2"),
    2: ("Nitride", "#35e0dc"),
    3: ("Silicon", "#e8a33d"),
    4: ("Polysilicon", "#ffff00"),
    5: ("Oxynitride", "#b6c9ef"),
    6: ("Aluminum", "#e5b7b7"),
    8: ("GaAs", "#d6c5a4"),
    91: ("Electrode", "#f0af65"),
}


def render_field(
    structure: Structure,
    code: int,
    *,
    scale: str | None = None,
    cmap: str = "tonyplot",
    levels: int = 64,
    percentiles: tuple[float, float] = (0.5, 99.5),
    width_in: float = 6.2,
    height_in: float = 4.4,
    dpi: int = 150,
    show_outline: bool = True,
    show_electrodes: bool = True,
) -> bytes:
    """渲染单个字段，返回 PNG 字节。

    ``scale`` 为 ``None`` 时自动选择：有负值用 ``symlog``（净掺杂的
    N/P 双极性需要），否则用 ``linear``。
    """
    values = structure.field(code)
    spec = describe_structure_code(code)

    finite = np.isfinite(values)
    if not np.any(finite):
        raise ValueError(f"字段 {code} 全部为非有限值，无法出图")

    finite_values = values[finite]
    if scale is None:
        scale = "symlog" if float(finite_values.min()) < 0 else "linear"

    norm, vmin, vmax = _build_norm(finite_values, scale, percentiles)

    xy = structure.xy
    triangulation = Triangulation(xy[:, 0], xy[:, 1], structure.triangles)

    with style():
        figure = new_figure(width_in, height_in, dpi)
        axes = figure.add_subplot(1, 1, 1)
        contour = axes.tricontourf(
            triangulation,
            np.where(finite, values, 0.0),
            levels=_levels(vmin, vmax, levels, scale),
            cmap=colormap(cmap),
            norm=norm,
        )
        if show_outline:
            segments = boundary_segments(structure.triangles)
            if segments.size:
                axes.add_collection(
                    LineCollection(xy[segments], colors="#303030", linewidths=0.6)
                )
        if show_electrodes:
            _annotate_electrodes(axes, structure)

        axes.set_aspect("equal")
        axes.set_xlabel("X (um)")
        axes.set_ylabel("Y (um)")
        axes.set_title(spec.label)
        # 与 TonyPlot 一致：y 按深度向下绘制（见 render_materials 中的说明）
        axes.invert_yaxis()
        bar = figure.colorbar(contour, ax=axes, fraction=0.046, pad=0.03)
        if spec.unit:
            bar.set_label(spec.unit)
        figure.tight_layout(pad=0.5)
        return to_png(figure, dpi)


def _build_norm(
    values: np.ndarray,
    scale: str,
    percentiles: tuple[float, float],
) -> tuple[Normalize, float | None, float | None]:
    low, high = np.nanpercentile(values, percentiles)
    if scale == "log":
        positive = values[values > 0]
        if positive.size == 0:
            raise ValueError("字段没有正值，无法使用对数色标")
        low = max(float(np.nanpercentile(positive, percentiles[0])), 1e-30)
        high = float(np.nanpercentile(positive, percentiles[1]))
        if high <= low:
            high = low * 10.0
        return LogNorm(vmin=low, vmax=high), low, high

    if scale == "symlog":
        magnitude = np.abs(values)
        linthresh = float(np.nanpercentile(magnitude[magnitude > 0], 5)) if np.any(magnitude > 0) else 1.0
        linthresh = max(linthresh, 1e-30)
        limit = float(np.nanmax(magnitude))
        return SymLogNorm(linthresh=linthresh, vmin=-limit, vmax=limit, base=10), -limit, limit

    if high <= low:
        high = low + 1.0
    return Normalize(vmin=float(low), vmax=float(high)), float(low), float(high)


def _levels(
    vmin: float | None,
    vmax: float | None,
    count: int,
    scale: str,
) -> int | np.ndarray:
    """显式给出等值线层级，保证色标覆盖完整范围。

    对数标度必须用几何间隔，否则低量级会被挤成一条带。
    """
    if vmin is None or vmax is None or not np.isfinite([vmin, vmax]).all():
        return count
    if not (vmax > vmin):
        return count
    if scale == "log":
        return np.geomspace(max(vmin, 1e-30), vmax, count)
    return np.linspace(vmin, vmax, count)


def render_materials(
    structure: Structure,
    *,
    width_in: float = 6.2,
    height_in: float = 4.4,
    dpi: int = 150,
) -> bytes:
    """按 SSF 材料标识填充三角网格，画出工艺结构图（如鸟嘴剖面）。

    颜色来自 ``MATERIAL_TABLE``；未收录的材料以 ``Material <n>`` 命名。
    材料交界处（相邻三角形区域不同）画细线轮廓。
    """
    xy = structure.xy
    triangles = structure.triangles
    if triangles.size == 0:
        raise ValueError("网格为空，无法绘制材料图")

    region_of = structure.triangle_regions
    material_of_region = structure.region_materials
    triangle_material = np.array(
        [material_of_region.get(int(r), -1) for r in region_of], dtype=int
    )

    with style():
        figure = new_figure(width_in, height_in, dpi)
        axes = figure.add_subplot(1, 1, 1)
        legend_items: list[Patch] = []
        for material in sorted(set(triangle_material.tolist())):
            mask = triangle_material == material
            if not np.any(mask):
                continue
            name, color = MATERIAL_TABLE.get(
                material, (f"Material {material}", "#cbd5e1")
            )
            axes.add_collection(
                PolyCollection(
                    xy[triangles[mask]],
                    facecolor=color,
                    edgecolor="none",
                    linewidth=0,
                    antialiased=False,
                    zorder=2,
                )
            )
            legend_items.append(Patch(facecolor=color, label=name))

        interface = _region_interface_segments(triangles, region_of)
        if interface.size:
            axes.add_collection(
                LineCollection(xy[interface], colors="#303030", linewidths=0.6, zorder=3)
            )
        boundary = boundary_segments(triangles)
        if boundary.size:
            axes.add_collection(
                LineCollection(xy[boundary], colors="#303030", linewidths=0.8, zorder=3)
            )

        axes.set_aspect("equal")
        axes.set_xlabel("X (um)")
        axes.set_ylabel("Y (um)")
        axes.set_title("Materials")
        # TonyPlot 约定：.str 的 y 是"深度"，向下增长（表面在上方）。
        # matplotlib 默认 y 向上，必须反转，否则结构上下颠倒。
        axes.invert_yaxis()
        if legend_items:
            axes.legend(handles=legend_items, frameon=False, loc="best")
        figure.tight_layout(pad=0.5)
        return to_png(figure, dpi)


def _region_interface_segments(
    triangles: np.ndarray, regions: np.ndarray
) -> np.ndarray:
    """相邻三角形属于不同区域（即材料交界）的边。"""
    if triangles.size == 0:
        return np.empty((0, 2), dtype=int)
    edge_pairs = np.vstack(
        (triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]])
    )
    region_pairs = np.concatenate((regions, regions, regions))
    edges = np.sort(edge_pairs, axis=1)
    order = np.lexsort((edges[:, 1], edges[:, 0]))
    edges = edges[order]
    region_pairs = region_pairs[order]
    unique, first = np.unique(edges, axis=0, return_index=True)
    counts = np.diff(np.append(first, edges.shape[0]))
    region_sets = [region_pairs[start:start + n] for start, n in zip(first, counts)]
    interface = [
        index for index, values in enumerate(region_sets)
        if len(np.unique(values)) > 1
    ]
    return unique[interface] if interface else np.empty((0, 2), dtype=int)


def boundary_segments(triangles: np.ndarray) -> np.ndarray:
    """三角网格的外边界边（只被一个三角形使用的边）。"""
    if triangles.size == 0:
        return np.empty((0, 2), dtype=int)
    edges = np.vstack(
        (triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]])
    )
    edges = np.sort(edges, axis=1)
    unique, counts = np.unique(edges, axis=0, return_counts=True)
    return unique[counts == 1]


def _annotate_electrodes(axes, structure: Structure) -> None:
    for name, region in structure.electrodes.items():
        mask = structure.triangle_regions == region
        if not np.any(mask):
            continue
        node_index = np.unique(structure.triangles[mask])
        if node_index.size == 0:
            continue
        centre = structure.xy[node_index].mean(axis=0)
        axes.annotate(
            name,
            xy=(centre[0], centre[1]),
            ha="center",
            va="center",
            fontsize=7,
            color="black",
            bbox={"boxstyle": "round,pad=0.15", "facecolor": "white",
                  "edgecolor": "none", "alpha": 0.75},
        )


def field_label(structure: Structure, code: int) -> str:
    return describe_structure_code(code).label
