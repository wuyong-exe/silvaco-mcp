"""M5 端到端：mos1ex01（官方 athena→atlas 案例）的分段执行与 Vt 对照。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_pipeline
from silvaco_mcp.exec.record import sha256_of

from helpers import require_example

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "data" / "mos1ex01_benchmark.json"

pytestmark = pytest.mark.silvaco


def _settings(tmp_path: Path, install_root: Path) -> Settings:
    return Settings(
        install_root=install_root,
        workspace_root=tmp_path / "cases",
        job_timeout_s=1800.0,
    )


def test_mos1ex01_pipeline_end_to_end(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    official_deck = require_example(
        examples_root, "4.2.0.R", "mos1/mos1ex01/mos1ex01.in"
    )
    settings = _settings(tmp_path, install_root)
    submitted = run_pipeline(deck_path=str(official_deck), case="m5-mos1",
                             settings=settings)
    if not submitted.get("ok") and "启动器" in (submitted.get("error") or ""):
        pytest.skip("本机无法运行 Silvaco")
    assert submitted["ok"], submitted

    states = [s["state"] for s in submitted["stages"]]
    assert states == ["done", "done"], submitted["stages"]
    assert submitted["handoff"] in {"explicit", "injected"}

    read = read_results(case="m5-mos1", settings=settings)
    assert read["ok"]

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    # Id-Vg 对照：取我们的栅压/漏电流（码 2/22，电极三元组规则）
    curves = read.get("curves") or {}
    assert curves.get("points"), "atlas 段没有 Id-Vg 曲线"
    vg_ours = read_curves_signal(read, 2)
    id_ours = read_curves_signal(read, 22)
    ref = {p["vg"]: p["id"] for p in fixture["idvg"]}
    diffs = []
    for vg_ref, id_ref in ref.items():
        if vg_ref <= 0.5:        # 低 Vg 区电流极小，相对偏差无意义
            continue
        nearest = min(vg_ours, key=lambda v: abs(v - vg_ref))
        idx = list(vg_ours).index(nearest)
        if id_ours[idx] > 0 and id_ref > 0:
            diffs.append(abs(id_ours[idx] - id_ref) / id_ref)
    assert diffs, "没有可比对的 Id-Vg 点"
    median_dev = float(np.median(diffs))
    assert median_dev <= 0.30, f"Id-Vg 相对偏差中位数 {median_dev:.1%}"

    # Vt 对照：同一定义（max-slope）分别应用于官方 log 与我们的 log
    vt_ref = fixture["vt_extracted_from_reference"]
    from silvaco_mcp.metrics.recipes import run_mos_vt

    log_path = read["curves"]["source"]
    refs = [
        {"file": log_path, "sha256": sha256_of(Path(log_path)), "signal": 2},
        {"file": log_path, "sha256": sha256_of(Path(log_path)), "signal": 22},
    ]
    envelope = run_mos_vt(
        np.array(vg_ours), np.array(id_ours), refs,
        drain_voltage=fixture["drain_voltage_v"],
    )
    assert abs(envelope.value - vt_ref) <= fixture["vt_tolerance_v"], (
        f"Vt 差 {abs(envelope.value - vt_ref):.3f}V 超过容差"
    )


def read_curves_signal(read: dict, code: int) -> list[float]:
    """从 read_results 的摘要里取指定码的数值序列。

    摘要只有统计量；完整值通过再次解析最新 log 获得——这里直接读文件。
    """
    from silvaco_mcp import read_curves

    log_path = Path(read["curves"]["source"])
    curve_set = read_curves(log_path)
    return list(curve_set.signal(code).values)
