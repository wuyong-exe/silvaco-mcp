"""鸟嘴基准对照：用户手动 TonyPlot 结果 ↔ 我们的解析与配方。

基准夹具只含数值表与出处 hash（Silvaco 生成文件不入库）；
本地存在对应 `.str` 时执行完整对照，否则 skip。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp import read_structure
from silvaco_mcp.exec.record import InputRef, sha256_of
from silvaco_mcp.metrics import primitives as prim
from silvaco_mcp.metrics.recipes import run_si_consumption
from silvaco_mcp.render.contours import MATERIAL_TABLE

REPO = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "data" / "birdbeak_benchmark.json"


@pytest.fixture(scope="module")
def benchmark() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _intervals_at(structure, x: float):
    mat_of_tri = np.array(
        [structure.region_materials.get(int(r), -1) for r in structure.triangle_regions],
        dtype=int,
    )
    return prim.column_intervals(structure.xy, structure.triangles, mat_of_tri, x)


def _material_name(material_id: int) -> str:
    return MATERIAL_TABLE.get(material_id, (f"mat{material_id}",))[0]


def test_reference_deck_provenance(benchmark: dict) -> None:
    """基准出处检查：本地 aa.in 的 hash 必须与夹具登记一致。

    这是鸟嘴案例的实证教训——拿不同 deck 的结果当基准会让整个对照失效。
    """
    deck = REPO / "aa.in"
    if not deck.is_file():
        pytest.skip("本地无 aa.in")
    assert sha256_of(deck) == benchmark["reference"]["reference_deck_sha256"]


def test_boundaries_match_manual_tonyplot(benchmark: dict) -> None:
    structure_path = REPO / "cases" / "birdbeak" / "anoxex01m.str"
    if not structure_path.is_file():
        pytest.skip("本地无鸟嘴 .str（cases/birdbeak）")

    structure = read_structure(structure_path)
    tolerance = benchmark["tolerance_um"]
    checked = 0
    for x_text, expected in benchmark["boundaries"].items():
        intervals = _intervals_at(structure, float(x_text))
        by_material = {}
        for item in intervals:
            by_material.setdefault(_material_name(item["material"]), item)
        for key, value in expected.items():
            if key == "SiO2_top":
                actual = by_material["SiO2"]["y_top"]
            elif key == "Nitride_top":
                actual = by_material["Nitride"]["y_top"]
            elif key == "Nitride_bottom":
                actual = by_material["Nitride"]["y_bottom"]
            elif key == "Si_SiO2_interface":
                actual = by_material["Silicon"]["y_top"]
            else:
                raise AssertionError(f"未知基准键 {key}")
            assert abs(actual - value) <= tolerance, (
                f"x={x_text} {key}: 实测 {actual:.3f} vs 基准 {value:.3f}"
            )
            checked += 1
    assert checked >= 8


def test_derived_checks(benchmark: dict) -> None:
    structure_path = REPO / "cases" / "birdbeak" / "anoxex01m.str"
    if not structure_path.is_file():
        pytest.skip("本地无鸟嘴 .str（cases/birdbeak）")

    structure = read_structure(structure_path)
    checks = benchmark["derived_checks"]

    envelope = run_si_consumption(structure, [InputRef(file=str(structure.source),
                                                      sha256=sha256_of(structure.source))])
    assert envelope.verification == "self-consistency-pass"
    assert abs(envelope.value - checks["expected_ratio"]) <= 0.05
