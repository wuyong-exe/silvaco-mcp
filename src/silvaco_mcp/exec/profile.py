"""表面轮廓出口：几何 → h(x) → 区间统计。

边界（DESIGN §3.5 / 指南 §2）：

- 这里只给**纯数学**结果。"场区高度 / 碟形深度"之类的物理指标属于配方或
  agent 自算值（走 ``record_values``，一律 ``unverified``）。
- **采样口径没有默认值**：实测网格非均匀时，"全部节点 x"口径的均值比均匀
  口径高约 4.6%，且不会报错。口径由调用方必填，并随结果返回。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from ..metrics.primitives import top_surface_profile
from ..models import Structure

#: 四种采样规格，必须且只能给一种
SAMPLING_KINDS = ("xs", "x_range", "x_step", "mesh_nodes")

MEAN_CAVEAT = (
    "mean 依赖采样口径：网格非均匀时不同口径可差数个百分点"
    "（实测 mesh_nodes 比均匀口径高约 4.6%）；min/max 等极值不受影响"
)


def _clean(value: float) -> float:
    """把 -0.0 归一成 0.0，避免 CSV/JSON 里出现 "-0"。"""
    return 0.0 if float(value) == 0 else float(value)


def sample_points(
    structure: Structure,
    *,
    xs: list[float] | None = None,
    x_range: list[float] | None = None,
    x_step: float | None = None,
    mesh_nodes: bool = False,
) -> tuple[np.ndarray, dict, list[str]]:
    """把调用方给的口径解析成采样点，返回 ``(xs, sampling, notes)``。"""
    provided = [
        name for name, value in (
            ("xs", xs), ("x_range", x_range), ("x_step", x_step),
            ("mesh_nodes", mesh_nodes),
        ) if value not in (None, False)
    ]
    if len(provided) != 1:
        raise ValueError(
            "采样规格必须且只能提供一种：xs / x_range / x_step / mesh_nodes；"
            f"当前提供了 {provided or '无'}"
        )

    notes: list[str] = []
    if xs is not None:
        points = np.asarray(xs, dtype=float)
        if points.size < 2:
            raise ValueError("xs 至少需要 2 个点")
        if not np.all(np.isfinite(points)):
            raise ValueError("xs 含非有限值")
        sampling = {"kind": "explicit", "n": int(points.size)}
    elif x_range is not None:
        if len(x_range) != 3:
            raise ValueError("x_range 需要 [x0, x1, n] 三个数")
        x0, x1, n = float(x_range[0]), float(x_range[1]), int(x_range[2])
        if n < 2 or not (x1 > x0):
            raise ValueError("x_range 需要 x1 > x0 且 n ≥ 2")
        points = np.linspace(x0, x1, n)
        sampling = {"kind": "uniform", "x0": x0, "x1": x1, "n": n}
    elif x_step is not None:
        step = float(x_step)
        if not math.isfinite(step) or step <= 0:
            raise ValueError("x_step 必须是正数")
        xmin, xmax, _, _ = structure.bounds()
        points = np.arange(xmin, xmax + step * 0.5, step)
        sampling = {
            "kind": "uniform", "x0": float(xmin), "x1": float(xmax),
            "n": int(points.size), "step": step,
        }
    else:
        points = np.unique(np.asarray(structure.xy[:, 0], dtype=float))
        sampling = {"kind": "mesh_nodes", "n_unique": int(points.size)}
        notes.append(MEAN_CAVEAT)

    if points.size < 2:
        raise ValueError("采样点不足 2 个，无法出轮廓")
    return points, sampling, notes


def interval_stats(
    xs: np.ndarray,
    profile: np.ndarray,
    intervals: list[list[float]] | None,
) -> list[dict]:
    """对每个 ``[a, b]``（闭区间）给 min/max/mean 与极值位置。"""
    results: list[dict] = []
    for interval in intervals or []:
        if len(interval) != 2:
            raise ValueError("interval 需要 [a, b] 两个数")
        low, high = sorted(float(item) for item in interval)
        mask = (xs >= low) & (xs <= high)
        subset_x = xs[mask]
        subset_h = profile[mask]
        finite = np.isfinite(subset_h)
        count = int(subset_x.size)
        nan_count = int(count - int(finite.sum()))
        entry: dict = {
            "interval": [low, high],
            "count": count,
            "nan_count": nan_count,
        }
        if not np.any(finite):
            entry.update({"min": None, "max": None, "mean": None,
                          "argmin_x": None, "argmax_x": None})
        else:
            values = subset_h[finite]
            coords = subset_x[finite]
            entry.update({
                "min": _clean(np.min(values)),
                "max": _clean(np.max(values)),
                "mean": _clean(np.mean(values)),
                "argmin_x": _clean(coords[int(np.argmin(values))]),
                "argmax_x": _clean(coords[int(np.argmax(values))]),
            })
        results.append(entry)
    return results


def write_profile_csv(
    directory: Path,
    stem: str,
    xs: np.ndarray,
    profile: np.ndarray,
    *,
    sampling: dict,
    intervals: list[dict],
    source: Path,
    sha256: str | None,
) -> tuple[Path, Path]:
    """写 ``profile-<stem>.csv`` 与同名 ``.sampling.json``。

    口径单独落一份 sidecar：CSV 脱离口径被单独引用时，均值就不可复算了。
    """
    directory.mkdir(parents=True, exist_ok=True)
    csv_path = directory / f"profile-{stem}.csv"
    lines = ["x,h"]
    for x, h in zip(xs.tolist(), profile.tolist()):
        text = "nan" if not math.isfinite(h) else f"{h:.10g}"
        lines.append(f"{x:.6f},{text}")
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    sidecar = directory / f"profile-{stem}.sampling.json"
    sidecar.write_text(
        json.dumps(
            {
                "source": str(source),
                "sha256": sha256,
                "sampling": sampling,
                "intervals": intervals,
            },
            ensure_ascii=False, indent=2, allow_nan=False,
        ),
        encoding="utf-8",
    )
    return csv_path, sidecar
