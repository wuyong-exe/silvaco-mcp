"""3D 结构端到端：diodeex06（官方示例，mesh three.d + z.mesh）。

锚：同目录自带 ``diodeex06.log``（ATLAS 5.22.1.R）；本机 5.30.0.R。
实测 20 点 / 6 码，最大相对差 8.6e-10，测试容差取 1e-5。
3D `.str` 实测：336 截面节点 × 16 层 = 5376 节点，600 截面三角形，
9000 三棱柱（600 × 15 层间隔）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_deck
from silvaco_mcp.exec.extract import read_dat_curve, read_extract
from silvaco_mcp.fields import STRUCTURE_FIELDS, describe_structure_code
from silvaco_mcp.log import read_curves
from silvaco_mcp.structure import read_structure

from helpers import require_example

pytestmark = pytest.mark.silvaco

VERSION = "4.2.0.R"


def _settings(tmp_path: Path, install_root: Path) -> Settings:
    return Settings(
        install_root=install_root,
        workspace_root=tmp_path / "cases",
        job_timeout_s=1800.0,
    )


def _deck(examples_root: Path) -> Path:
    return require_example(examples_root, VERSION, "diode/diodeex06/diodeex06.in")


def _run(settings: Settings, deck: Path, case: str) -> Path:
    if not deck.is_file():
        pytest.skip(f"本机没有官方示例 {deck}")
    submitted = run_deck(
        deck_path=str(deck), case=case, settings=settings,
        wait=True, wait_timeout_s=1800.0,
    )
    if not submitted.get("ok") and "启动器" in (submitted.get("error") or ""):
        pytest.skip("本机无法运行 Silvaco")
    assert submitted["ok"], submitted
    job = submitted.get("wait") or submitted["job"]
    assert job["state"] == "done", job
    return settings.case_dir(case)


def test_diodeex06_3d_end_to_end(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    deck = _deck(examples_root)
    official_log = deck.with_name("diodeex06.log")
    if not official_log.is_file():
        pytest.skip(f"示例目录缺少官方对照 log: {official_log}")
    settings = _settings(tmp_path, install_root)
    case_dir = _run(settings, deck, "d3-diode")

    structure = read_structure(case_dir / "diodeex06.str")
    assert structure.dimension == 3
    assert structure.node_count == 5376
    assert structure.triangle_count == 600
    assert structure.prisms == 9000
    assert structure.xyz is not None and structure.xyz.shape == (5376, 3)
    assert structure.xy.shape == (5376, 2)
    np.testing.assert_allclose(structure.bounds3d(), [0.0, 1.5, 0.0, 1.0, 0.0, 1.5],
                               atol=1e-9)
    z_levels = np.unique(np.round(structure.xyz[:, 2], 9))
    assert z_levels.size == 16
    assert z_levels[0] == pytest.approx(0.0)
    assert z_levels[-1] == pytest.approx(1.5)
    assert len(structure.fields) == 33
    assert structure.prisms == 9000
    assert set(structure.node_materials.tolist()) == {3}
    assert any("3D 结构" in note for note in structure.diagnostics)

    # 未知码不命名
    assert 613 in structure.field_codes
    assert 613 not in STRUCTURE_FIELDS
    assert describe_structure_code(613).confidence is None

    # 跨版本 log 对照（官方 5.22.1.R vs 本机 5.30.0.R）
    ours = read_curves(case_dir / "diodeex06.log")
    reference = read_curves(official_log)
    assert ours.points == 20
    assert ours.codes == reference.codes
    for code in ours.codes:
        expected = reference.signal(code).values
        scale = max(float(np.max(np.abs(expected))), 1e-300)
        deviation = float(np.max(np.abs(ours.signal(code).values - expected))) / scale
        assert deviation < 1e-5, f"码 {code} 跨版本相对差 {deviation:.2e}"

    # 结果出口：3D 不出图，只给摘要与材料分层统计
    read = read_results(case="d3-diode", settings=settings)
    assert read["ok"], read
    assert read["structure"]["dimension"] == 3
    assert read["structure"]["prisms"] == 9000
    assert len(read["structure"]["z_levels"]) == 16
    assert len(read["structure"]["layer_materials"]) == 16
    assert read["structure"]["layer_materials"][0]["nodes"] == 336
    assert read["structure"]["layer_materials"][0]["materials"] == {"3": 336}
    kinds = {png["kind"] for png in read["pngs"]}
    assert not (kinds & {"materials", "field"}), read["pngs"]


def test_exp_examples_parse(tmp_path: Path, examples_root: Path) -> None:
    base = examples_root / "deckbuild" / VERSION
    anii_exp = base / "athena_implant" / "aniiex04" / "aniiex04_1.exp"
    sic_exp = base / "sic" / "sicex04" / "sicex04_0.exp"
    if not (anii_exp.is_file() and sic_exp.is_file()):
        pytest.skip(f"示例库缺少 .exp 示例（{anii_exp.name} / {sic_exp.name}）")
    case = tmp_path / "case"
    case.mkdir()
    (case / "aniiex04_1.exp").write_bytes(anii_exp.read_bytes())
    (case / "sicex04_0.exp").write_bytes(sic_exp.read_bytes())

    result = read_extract(case)
    by_source = {curve.source: curve for curve in result.curves}
    anii = by_source["aniiex04_1.exp"]
    sic = by_source["sicex04_0.exp"]
    assert anii.x.size == 72
    assert anii.name == "Boron vs Depth"
    assert sic.x.size == 39
    assert sic.name == "Aluminum vs Depth"

    direct, notes = read_dat_curve(anii_exp)
    assert direct is not None and direct.x.size == 72 and not notes
