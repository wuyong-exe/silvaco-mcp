"""3D 结构（mesh three.d）：解析、维度判定、出口与拒绝行为。

合成夹具 ``structure3d.ssf``：4 个截面节点 × 2 个 z 层（Z 记录）、
2 个截面三角形、2 个三棱柱（P 记录）；字段含 513/600/115 与未知码 613。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp import cli
from silvaco_mcp.errors import NotStructureFile
from silvaco_mcp.exec.api import surface_profile
from silvaco_mcp.exec.results import collect_results, summarize
from silvaco_mcp.fields import STRUCTURE_FIELDS, describe_structure_code
from silvaco_mcp.structure import read_structure, slice_layer

FIXTURE = "structure3d.ssf"


def _read(fixtures: Path):
    return read_structure(fixtures / FIXTURE)


# ---------------------------------------------------------------- 解析


def test_layered_3d_parse(fixtures: Path) -> None:
    structure = _read(fixtures)

    assert structure.dimension == 3
    assert structure.node_count == 8          # 4 截面节点 × 2 层
    assert structure.prisms == 2
    assert structure.triangle_count == 2
    assert structure.xy.shape == (8, 2)
    assert structure.xyz is not None and structure.xyz.shape == (8, 3)

    # 层优先（layer-major）：前 4 个是层 1，后 4 个是层 2
    np.testing.assert_allclose(structure.xyz[:, 2], [0, 0, 0, 0, 1, 1, 1, 1])
    np.testing.assert_allclose(
        structure.xy[:, 0], [0, 1, 0, 1, 0, 1, 0, 1]
    )
    assert structure.bounds() == (0.0, 1.0, 0.0, 1.0)
    assert structure.bounds3d() == (0.0, 1.0, 0.0, 1.0, 0.0, 1.0)

    np.testing.assert_allclose(structure.field(600), [1, 1, 1, 1, 2, 2, 2, 2])
    np.testing.assert_allclose(
        structure.field(115),
        [1e13, 3e13, 1e13, 2e13] + [1e12, 2e12, 3e12, 1e12],
    )
    np.testing.assert_allclose(structure.field(613), [0.0] * 4 + [0.5] * 4)
    assert set(structure.node_materials.tolist()) == {3}
    assert structure.electrodes == {"anode": 1}
    assert any("3D 结构" in note for note in structure.diagnostics)
    assert any("码 600" in note for note in structure.diagnostics)


def test_c_z_coordinate_is_kept(tmp_path: Path) -> None:
    """c 的第 4 个数值（z）不再丢弃：无 Z/P 时按 c 的 z 识别为 3D。"""
    path = tmp_path / "direct3d.ssf"
    path.write_text(
        "v ATLAS\n"
        "c 1 0 0 0\n"
        "c 2 1 0 0\n"
        "c 3 0 1 0.5\n"
        "t 1 1 1 2 3 -1024 -1024 -1024\n"
        "s 2 513 115\n"
        "n 0 3 1 1e15\n"
        "n 1 3 1 1e15\n"
        "n 2 3 1 2e15\n",
        encoding="latin-1",
    )
    structure = read_structure(path)

    assert structure.dimension == 3
    assert structure.xyz is not None
    np.testing.assert_allclose(structure.xyz[:, 2], [0.0, 0.0, 0.5])
    assert structure.bounds3d() == (0.0, 1.0, 0.0, 1.0, 0.0, 0.5)


def test_2d_and_1d_unchanged(fixtures: Path) -> None:
    two_d = read_structure(fixtures / "minimal_str.ssf")
    assert two_d.dimension == 2
    assert two_d.xyz is None
    assert two_d.prisms == 0
    assert two_d.bounds() == (0.0, 1.0, 0.0, 1.0)

    geometry = read_structure(fixtures / "geometry_only.ssf")
    assert geometry.dimension == 2
    assert geometry.xyz is None

    one_d = read_structure(fixtures / "profile1d.ssf")
    assert one_d.dimension == 1
    assert one_d.xyz is None


def test_truncated_3d_still_errors(tmp_path: Path, fixtures: Path) -> None:
    lines = [
        line for line in (fixtures / FIXTURE).read_text(encoding="latin-1").splitlines()
        if not line.startswith("n ")
    ]
    path = tmp_path / "trunc.ssf"
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    with pytest.raises(NotStructureFile, match="缺少 n"):
        read_structure(path)


def test_unknown_3d_codes_are_not_named(fixtures: Path) -> None:
    structure = _read(fixtures)
    assert 613 in structure.field_codes
    assert 613 not in STRUCTURE_FIELDS
    spec = describe_structure_code(613)
    assert spec.confidence is None
    assert spec.name == "code:613"


# ---------------------------------------------------------------- 出口


def test_surface_profile_rejects_3d(fixtures: Path) -> None:
    out = surface_profile(path=str(fixtures / FIXTURE), x_range=[0, 1, 5],
                          write_csv=False)
    assert not out["ok"]
    assert "3D" in out["error"]


def test_collect_results_3d_skips_render(tmp_path: Path, fixtures: Path) -> None:
    case = tmp_path / "cases" / "d3"
    case.mkdir(parents=True)
    (case / "s.str").write_bytes((fixtures / FIXTURE).read_bytes())

    collected = collect_results(case)

    assert collected.structure is not None
    assert collected.pngs == []
    assert any("默认不出图" in note for note in collected.notes)
    assert any("--z-layer" in note for note in collected.notes)

    payload = summarize(collected, case)
    structure = payload["structure"]
    assert structure["dimension"] == 3
    assert structure["prisms"] == 2
    assert structure["z_levels"] == [0.0, 1.0]
    assert structure["bounds3d"] == [0.0, 1.0, 0.0, 1.0, 0.0, 1.0]
    assert len(structure["layer_materials"]) == 2
    assert structure["layer_materials"][0]["nodes"] == 4
    assert structure["layer_materials"][0]["materials"] == {"3": 4}


def test_cli_inspect_json_3d(fixtures: Path, capsys) -> None:
    code = cli.main(["inspect", str(fixtures / FIXTURE), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dimension"] == 3
    assert payload["prisms"] == 2
    assert payload["z_levels"] == [0.0, 1.0]


def test_cli_inspect_png_3d_errors(fixtures: Path, tmp_path: Path, capsys) -> None:
    target = tmp_path / "out.png"
    code = cli.main(["inspect", str(fixtures / FIXTURE), "--png", str(target)])
    assert code == 5
    assert not target.exists()
    err = capsys.readouterr().err
    assert "3D" in err and "--z-layer" in err
