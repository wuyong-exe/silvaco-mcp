"""把 :class:`Structure` 的节点场量渲染成二维云图。"""

from __future__ import annotations

import matplotlib as mpl
import numpy as np
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.colors import (
    BoundaryNorm,
    ListedColormap,
    LogNorm,
    Normalize,
    SymLogNorm,
)
from matplotlib.patches import Patch
from matplotlib.tri import Triangulation

from ..fields import describe_structure_code
from ..models import Structure
from .style import (
    NET_DOPING_STEPS,
    TONYPLOT_DPI,
    colormap,
    net_doping_colormap,
    new_tonyplot_axes,
    plot_title,
    to_png,
    tonyplot_style,
)

#: Atlas 材料号中电极材料的约定值（实测 r 记录：r 2 91 / r 3 91）
ELECTRODE_MATERIAL = 91

#: 分类字段：值是编号而非物理量，连续色标会插值出无意义的渐变
CATEGORICAL_CODES = frozenset({513})

#: 净掺杂：有符号量，TonyPlot 用 p→结→n 的发散色表 + 分档图例
NET_DOPING_CODES = frozenset({115})

#: SSF 区域材料标识 → 名称/配色。编号沿用 TonyPlotPy 的
#: material_renderer（MIT，见 NOTICE）；Atlas 侧 3=Silicon、91=Electrode
#: 已在本机 .str 上验证。配色与名称按 TonyPlot 手动截图取色（取向 A：
#: 与手动结果并排时"像同一个工具出的"），07keshi 实测：
#: Si (255,178,0)、SiO2 (0,178,255)、Si3N4 (0,255,255)。
MATERIAL_TABLE: dict[int, tuple[str, str]] = {
    0: ("Gas", "#e2e8f0"),
    1: ("SiO2", "#00b2ff"),
    2: ("Si3N4", "#00ffff"),
    3: ("Silicon", "#ffb200"),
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
    dpi: int = TONYPLOT_DPI,
    show_outline: bool = True,
    show_electrodes: bool = True,
    categorical: bool | None = None,
) -> bytes:
    """渲染单个字段，返回 PNG 字节。

    ``scale`` 为 ``None`` 时自动选择：有负值用 ``symlog``（净掺杂的
    N/P 双极性需要），否则用 ``linear``。

    ``categorical``（默认按码判断，513 区域索引为真）走离散色标：
    区域编号是分类量，连续色标会把 1..5 插值成渐变，还会把无区域节点的
    哨兵值（实测 −1022）带进色标刻度。
    """
    values = structure.field(code) if structure.has(code) else None
    if values is None:
        values = _net_doping_field(structure) if code in NET_DOPING_CODES else None
    if values is None:
        # 保持解析层的报错语义：缺失的码就是缺失
        values = structure.field(code)
    spec = describe_structure_code(code)

    finite = np.isfinite(values)
    if not np.any(finite):
        raise ValueError(f"字段 {code} 全部为非有限值，无法出图")

    finite_values = values[finite]
    net_doping = code in NET_DOPING_CODES or "net doping" in spec.label.lower()
    if categorical is None:
        categorical = code in CATEGORICAL_CODES

    ticks: list[int] | None = None
    tick_labels: list[str] | None = None
    if net_doping:
        # 有符号对数标度：t = sign(N)·log10|N|，±14 为色表两端
        normalized = _net_doping_values(np.where(finite, values, 0.0))
        norm = Normalize(-14.0, 14.0)
        cmap_obj = net_doping_colormap()
        level_values = np.linspace(-14.0, 14.0, 57)
    elif categorical:
        # 只统计真正参与三角网的节点：无区域哨兵常伴随"无三角形"的空洞，
        # 它们不会被画出来，就不该占一个色标条目
        used_nodes = np.unique(structure.triangles)
        usable = finite.copy()
        usable[~np.isin(np.arange(values.size), used_nodes)] = False
        boundaries, fill, cmap_obj, norm, ticks, tick_labels = _categorical_scale(
            structure, values[usable]
        )
        level_values: int | np.ndarray = boundaries
        normalized = np.where(finite, values, fill)
    else:
        if scale is None:
            scale = "symlog" if float(finite_values.min()) < 0 else "linear"
        norm, vmin, vmax = _build_norm(finite_values, scale, percentiles)
        level_values = _levels(vmin, vmax, levels, scale)
        cmap_obj = colormap(cmap)
        normalized = np.where(finite, values, 0.0)

    xy = structure.xy
    triangulation = Triangulation(xy[:, 0], xy[:, 1], structure.triangles)
    xmin, xmax, ymin, ymax = structure.bounds()

    with tonyplot_style():
        # 分类字段/净掺杂用图例而不是右侧色条：TonyPlot 把标尺画在绘图区内
        figure, axes, cbar_axes = new_tonyplot_axes(
            colorbar=(ticks is None and not net_doping), dpi=dpi
        )
        contour = axes.tricontourf(
            triangulation,
            normalized,
            levels=level_values,
            cmap=cmap_obj,
            norm=norm,
        )
        if show_outline:
            segments = boundary_segments(structure.triangles)
            if segments.size:
                axes.add_collection(
                    LineCollection(xy[segments], colors="black", linewidths=0.7)
                )
        if show_electrodes:
            _annotate_electrodes(axes, structure)

        pad = 0.04 * (ymax - ymin)
        axes.set_xlim(xmin, xmax)
        axes.set_ylim(ymax, ymin - pad)      # y 是深度轴：向下增长
        axes.set_xlabel("Microns")
        axes.set_ylabel("Microns")
        plot_title(figure, structure.meta.tool, structure.source.name)

        if ticks is not None:
            _categorical_legend(axes, tick_labels or [], cmap_obj)
        elif net_doping:
            # TonyPlot：分档标尺在左下（自绘）、材料图例在右下，两者并存
            _net_doping_legend(axes, cmap_obj)
            _materials_legend(axes, _material_patches(structure))
        elif cbar_axes is not None:
            bar = figure.colorbar(contour, cax=cbar_axes)
            bar.outline.set_linewidth(0.8)
            if spec.unit:
                bar.set_label(spec.unit)
        return to_png(figure, dpi)


def _net_doping_values(values: np.ndarray) -> np.ndarray:
    """有符号对数变换：``sign(N)·log10(max(|N|, 1))``，裁到 ±14 个数量级。"""
    magnitude = np.abs(values)
    transformed = np.sign(values) * np.log10(np.maximum(magnitude, 1.0))
    return np.clip(transformed, -14.0, 14.0)


def _net_doping_field(structure: Structure) -> np.ndarray | None:
    """净掺杂 = Nd − Na。

    Atlas 的 .str 直接带 115；Athena 的结构只有 71（施主）/72（受主），
    TonyPlot 也是按这个定义相减后画图（07keshi 基准 `netdoping.set`）。
    这是渲染层的定义式换算，不改变解析层的码表。
    """
    if structure.has(115):
        return structure.field(115)
    if structure.has(71) and structure.has(72):
        return structure.field(71) - structure.field(72)
    return None


def _net_doping_legend(axes, cmap) -> None:
    """TonyPlot 的净掺杂标尺：左下角分档色块，n 型在上、p 型在下。

    不用 ``axes.legend``：参考图里数字是**右对齐**的（"14" 与 "8" 的括号
    对齐），而 legend 只能整体左对齐，且内边距无法单独控制。这里按截图
    量出的像素几何直接在轴坐标里画（框 148×187 px、色块 28×8 px）。
    """
    from matplotlib.patches import Rectangle

    x0, y0 = 0.0305, 0.0385          # 框左下角（轴坐标，实测自基准图）
    width, height = 0.2504, 0.4004   # 148×187 px
    axes.add_patch(Rectangle(
        (x0, y0), width, height, transform=axes.transAxes,
        facecolor="white", edgecolor="black", linewidth=0.8, zorder=5,
    ))
    axes.text(
        x0 + 0.010, y0 + height - 0.0345, "Net Doping (/cm3)",
        transform=axes.transAxes, ha="left", va="center", fontsize=8, zorder=6,
    )

    swatch_x = x0 + 0.010
    swatch_w = 0.0474                # 28 px
    swatch_h = 0.0171                # 8 px
    number_x = x0 + 0.0847           # 数字右对齐边
    suffix_x = number_x + 0.0068
    row_step = 0.0200                # 9.3 px
    first_center = y0 + height - 0.0987

    for index, value in enumerate(NET_DOPING_STEPS):
        if index < 7:
            position, suffix = float(value), "(n-type)"
        elif index == 7:
            position, suffix = 0.0, "(junction)"
        else:
            position, suffix = -float(value), "(p-type)"
        center = first_center - index * row_step
        axes.add_patch(Rectangle(
            (swatch_x, center - swatch_h / 2), swatch_w, swatch_h,
            transform=axes.transAxes,
            facecolor=cmap((position + 14.0) / 28.0), edgecolor="black",
            linewidth=0.4, zorder=6,
        ))
        axes.text(
            number_x, center, f"{value}", transform=axes.transAxes,
            ha="right", va="center", fontsize=7, zorder=6,
        )
        axes.text(
            suffix_x, center, suffix, transform=axes.transAxes,
            ha="left", va="center", fontsize=7, zorder=6,
        )


def _categorical_legend(axes, labels: list[str], cmap: ListedColormap) -> None:
    handles = [
        Patch(facecolor=color, edgecolor="black", linewidth=0.5, label=label)
        for color, label in zip(cmap.colors, labels)
    ]
    axes.legend(
        handles=handles, title="Region", loc="lower right",
        frameon=True, fancybox=False, edgecolor="black", framealpha=1.0,
        handlelength=1.6, handleheight=0.9, labelspacing=0.3, borderpad=0.4,
    )


def _categorical_scale(
    structure: Structure,
    values: np.ndarray,
) -> tuple[np.ndarray, int, ListedColormap, BoundaryNorm, list[int], list[str]]:
    """分类字段的离散色标：真实区域号各一色，非区域哨兵统一浅灰。

    返回 ``(边界, 填充值, 色表, 归一化, 刻度值, 刻度标签)``。
    """
    present = sorted({int(value) for value in np.unique(values) if np.isfinite(value)})
    if not present:
        raise ValueError("字段没有可用取值，无法绘制分类图")

    regions = set(structure.region_materials)
    palette = mpl.colormaps["tab10"]
    colors: list = []
    labels: list[str] = []
    cursor = 0
    for value in present:                 # 边界必须递增，故按数值排序
        if value in regions:
            colors.append(palette(cursor % palette.N))
            cursor += 1
            material = structure.region_materials.get(value, -1)
            name = MATERIAL_TABLE.get(material, (f"Material {material}", "#cbd5e1"))[0]
            labels.append(f"R{value} {name}")
        else:
            colors.append("#d9d9d9")      # 无区域节点（实测哨兵 −1022）
            labels.append(f"no region ({value})")

    middle = [(low + high) / 2.0 for low, high in zip(present, present[1:])]
    boundaries = np.array([present[0] - 0.5, *middle, present[-1] + 0.5], dtype=float)

    return (
        boundaries,
        present[0],
        ListedColormap(colors),
        BoundaryNorm(boundaries, len(colors)),
        present,
        labels,
    )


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
    dpi: int = TONYPLOT_DPI,
) -> bytes:
    """按 SSF 材料标识填充三角网格，画出工艺结构图（如鸟嘴剖面）。

    版式复刻 TonyPlot（取向 A）：800×600 灰底、绘图区固定位置、不保等比例、
    两行标题（工具名 + 出处文件名）、带框 "Materials" 图例（按深度从衬底
    到掩膜排序）。单材料结构也出图——形貌本身就是工艺结果。
    """
    xy = structure.xy
    triangles = structure.triangles
    if triangles.size == 0:
        raise ValueError("网格为空，无法绘制材料图")

    region_of = structure.triangle_regions
    triangle_material = _triangle_materials(structure)
    xmin, xmax, ymin, ymax = structure.bounds()

    with tonyplot_style():
        figure, axes, _ = new_tonyplot_axes(dpi=dpi)
        legend_items: list[Patch] = []
        for material in _materials_by_depth(structure, triangle_material):
            mask = triangle_material == material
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
            legend_items.append(
                Patch(facecolor=color, edgecolor="black", linewidth=0.5, label=name)
            )

        interface = _region_interface_segments(triangles, region_of)
        if interface.size:
            axes.add_collection(
                LineCollection(xy[interface], colors="black", linewidths=0.7, zorder=3)
            )
        boundary = boundary_segments(triangles)
        if boundary.size:
            axes.add_collection(
                LineCollection(xy[boundary], colors="black", linewidths=0.7, zorder=3)
            )

        # 参考图在结构顶面上方留了约 4% 的空白（掩膜不贴边），底部贴合数据底
        pad = 0.04 * (ymax - ymin)
        axes.set_xlim(xmin, xmax)
        axes.set_ylim(ymax, ymin - pad)   # y 是深度轴：向下增长
        axes.set_xlabel("Microns")
        axes.set_ylabel("Microns")
        plot_title(figure, structure.meta.tool, structure.source.name)
        if legend_items:
            _materials_legend(axes, legend_items)
        return to_png(figure, dpi)


def _materials_legend(axes, items) -> None:
    """TonyPlot 的 Materials 图例：带框白底、标题、右下角（实测 ≈134×98 px）。"""
    axes.legend(
        handles=items, title="Materials", loc="lower right",
        frameon=True, fancybox=False, edgecolor="black", framealpha=1.0,
        fontsize=9.5, title_fontsize=9.5,
        handlelength=4.1, handleheight=1.7, labelspacing=0.25,
        borderpad=0.45, handletextpad=1.3, borderaxespad=0.6,
    )


def _triangle_materials(structure: Structure) -> np.ndarray:
    """每个三角形的材料号（区域 → 材料）。"""
    return np.array(
        [
            structure.region_materials.get(int(region), -1)
            for region in structure.triangle_regions
        ],
        dtype=int,
    )


def _materials_by_depth(structure: Structure, triangle_material: np.ndarray) -> list[int]:
    """材料按平均深度从深到浅排序：衬底 → 上层膜（TonyPlot 图例顺序）。"""
    depth: dict[int, float] = {}
    for material in sorted(set(triangle_material.tolist())):
        mask = triangle_material == material
        if not np.any(mask):
            continue
        depth[material] = float(np.nanmean(structure.xy[structure.triangles[mask]][:, :, 1]))
    return sorted(depth, key=lambda material: depth[material], reverse=True)


def _material_patches(structure: Structure) -> list[Patch]:
    triangle_material = _triangle_materials(structure)
    items: list[Patch] = []
    for material in _materials_by_depth(structure, triangle_material):
        name, color = MATERIAL_TABLE.get(material, (f"Material {material}", "#cbd5e1"))
        items.append(
            Patch(facecolor=color, edgecolor="black", linewidth=0.5, label=name)
        )
    return items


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
