"""解析结果的数据模型。

这里的对象都是**纯数据**：解析层产出，渲染层读取。
不放任何物理判断，也不缓存渲染状态。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import numpy as np

from .errors import FieldNotFound


@dataclass(frozen=True)
class SsfMeta:
    """文件头信息。"""

    tool: str | None = None
    version: str | None = None
    created_at: str | None = None
    header: Mapping[str, str] = field(default_factory=dict)

    @property
    def format_version(self) -> str | None:
        return self.header.get("SSF")


@dataclass(frozen=True)
class Signal:
    """`.log` 中的一路信号。

    ``code`` 是 SSF 的整数码；``name`` 可能来自文件内的 Q/o 记录、
    内置码表，或根本不存在（此时由调用方显示为 ``code:<n>``）。
    """

    code: int
    values: np.ndarray
    name: str | None = None
    unit: str | None = None
    name_source: str | None = None  # "Q" | "o" | "builtin"
    confidence: str | None = None   # "verified" | "inferred" | "reported"

    @property
    def label(self) -> str:
        if self.name and self.unit:
            return f"{self.name} ({self.unit})"
        if self.name:
            return self.name
        return f"code:{self.code}"


@dataclass(frozen=True)
class CurveSet:
    """一个 `.log` 文件的全部曲线。"""

    meta: SsfMeta
    source: Path
    codes: tuple[int, ...]
    signals: tuple[Signal, ...]
    electrodes: tuple[str, ...] = ()
    unknown_codes: tuple[int, ...] = ()
    skipped_rows: int = 0
    diagnostics: tuple[str, ...] = ()
    # 分析类型：文件码族（ac）> 码 61（transient）> dc
    analysis: str = "dc"                # "dc" | "ac" | "transient" | "unknown"
    frequency_code: int | None = None   # 频点所在码（实测 40）
    # deck 有时间步进语句、但本日志无码 61：可能是瞬态，也可能是同 deck 的 DC 段。
    # 为真时 default_xy 拒绝猜横轴（Q2 的实现派收口）。
    suspected_transient: bool = False

    @property
    def points(self) -> int:
        return int(self.signals[0].values.size) if self.signals else 0

    def __len__(self) -> int:
        return self.points

    def signal(self, code: int) -> Signal:
        for item in self.signals:
            if item.code == code:
                return item
        raise FieldNotFound(code, self.codes)

    def by_name(self, name: str) -> Signal:
        wanted = name.strip().lower()
        for item in self.signals:
            if item.name and item.name.strip().lower() == wanted:
                return item
        raise FieldNotFound(-1, self.codes)

    def code_map(self) -> dict[int, Signal]:
        return {item.code: item for item in self.signals}


@dataclass(frozen=True)
class Structure:
    """一个 ASCII `.str` 文件的网格与节点场量。"""

    meta: SsfMeta
    source: Path
    node_ids: np.ndarray      # c 记录的 1-based id，按文件顺序
    xy: np.ndarray            # (N, 2)
    triangles: np.ndarray     # (M, 3)，0-based 索引
    triangle_regions: np.ndarray  # (M,)
    region_materials: Mapping[int, int]
    electrodes: Mapping[str, int]  # 电极名 → 区域号
    field_codes: tuple[int, ...]
    fields: Mapping[int, np.ndarray]  # 码 → (N,)
    node_materials: np.ndarray
    diagnostics: tuple[str, ...] = ()
    # 1D（Athena Coord1D）：无三角网格，depth 是深度轴（µm，0 在表面向下）
    dimension: int = 2
    depth: np.ndarray | None = None
    # 3D（Atlas mesh three.d）：节点按 z 层展开；xy 保持 (N, 2)，全坐标在 xyz (N, 3)
    xyz: np.ndarray | None = None
    prisms: int = 0
    # .str 自带 Q 记录的码→名称（文件自述，不是我们的码表）
    code_labels: Mapping[int, str] = field(default_factory=dict)

    @property
    def node_count(self) -> int:
        return int(self.xy.shape[0])

    @property
    def triangle_count(self) -> int:
        return int(self.triangles.shape[0])

    @property
    def regions(self) -> tuple[int, ...]:
        return tuple(sorted(self.region_materials))

    def has(self, code: int) -> bool:
        return code in self.fields

    def field(self, code: int) -> np.ndarray:
        try:
            return self.fields[code]
        except KeyError:
            raise FieldNotFound(code, self.field_codes) from None

    def bounds(self) -> tuple[float, float, float, float]:
        if self.xy.size == 0:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            float(self.xy[:, 0].min()),
            float(self.xy[:, 0].max()),
            float(self.xy[:, 1].min()),
            float(self.xy[:, 1].max()),
        )

    def bounds3d(self) -> tuple[float, float, float, float, float, float]:
        """三维包围盒 ``(x0, x1, y0, y1, z0, z1)``。

        2D / 1D 也返回 6 元组（z 为 0..0），以便调用方统一处理。
        """
        if self.xyz is not None and self.xyz.size:
            x, y, z = self.xyz[:, 0], self.xyz[:, 1], self.xyz[:, 2]
            return (
                float(x.min()), float(x.max()),
                float(y.min()), float(y.max()),
                float(z.min()), float(z.max()),
            )
        x0, x1, y0, y1 = self.bounds()
        return (x0, x1, y0, y1, 0.0, 0.0)
