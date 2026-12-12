"""1D（Coord1D）结构：解析、剖面原语、出图、结果集成。

夹具 ``profile1d.ssf`` 是手算可验的合成样本：
节点深度 0/0.25/0.5/0.75/1.0 µm；∫5 dz = 2.0e13 cm^-2；
峰值 3e17 @ 0.5µm；表面 1e17；Nd-Na 零点 0.275µm。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.exec.api import surface_profile
from silvaco_mcp.exec.results import (
    collect_results,
    compute_values,
    default_profile_code,
    summarize,
)
from silvaco_mcp.metrics.profile1d import (
    depth_profile,
    dose_integral,
    junction_depth,
    net_doping,
    peak,
    surface_concentration,
)
from silvaco_mcp.render import render_profile_1d
from silvaco_mcp.structure import read_structure

FIXTURE = "profile1d.ssf"


def _read(fixtures: Path):
    return read_structure(fixtures / FIXTURE)


# ---------------------------------------------------------------- 解析


def test_read_coord1d(fixtures: Path) -> None:
    structure = _read(fixtures)

    assert structure.dimension == 1
    assert structure.node_count == 5
    assert structure.triangle_count == 0
    assert structure.triangles.shape == (0, 3)
    np.testing.assert_allclose(structure.depth, [0.0, 0.25, 0.5, 0.75, 1.0])
    # 深度放在 xy 的 x 列，y 恒 0 占位；下游靠 dimension 判定
    np.testing.assert_allclose(structure.xy[:, 0], structure.depth)
    np.testing.assert_allclose(structure.xy[:, 1], 0.0)
    assert structure.field_codes == (5, 71, 72, 513)


def test_q_records_give_code_labels(fixtures: Path) -> None:
    structure = _read(fixtures)
    assert structure.code_labels == {
        5: "Boron", 71: "Donor", 72: "Acceptor", 513: "Region",
    }


def test_duplicate_material0_sentinel_is_ignored(fixtures: Path) -> None:
    """气侧哨兵（同 id、material 0、-1022）不能覆盖实体节点。"""
    structure = _read(fixtures)

    assert structure.node_materials[0] == 2
    # 哨兵若生效，节点 0 的 Boron 会变成 -1022
    assert float(structure.field(5)[0]) == pytest.approx(1e17)
    assert any("哨兵" in note for note in structure.diagnostics)
    assert any("Coord1D" in note for note in structure.diagnostics)


# ---------------------------------------------------------------- 原语


def test_depth_profile_sorted_and_peak_surface(fixtures: Path) -> None:
    structure = _read(fixtures)
    depth, values = depth_profile(structure, 5)
    np.testing.assert_allclose(depth, [0.0, 0.25, 0.5, 0.75, 1.0])
    np.testing.assert_allclose(values, [1e17, 2e17, 3e17, 2e17, 1e17])
    out = peak(structure, 5)
    assert out["depth"] == pytest.approx(0.5)
    assert out["value"] == pytest.approx(3e17)
    assert surface_concentration(structure, 5) == pytest.approx(1e17)


def test_dose_integral_unit_conversion(fixtures: Path) -> None:
    """cm^-3 × µm → cm^-2：梯形积分 2.0e17·µm × 1e-4 = 2.0e13 cm^-2。"""
    out = dose_integral(_read(fixtures), 5)
    assert out["unit"] == "cm^-2"
    assert out["dose_cm2"] == pytest.approx(2.0e13, rel=1e-12)


def test_net_doping_and_junction_depth(fixtures: Path) -> None:
    structure = _read(fixtures)
    depth, net = net_doping(structure)
    np.testing.assert_allclose(net, [-1e17, -1e16, 9e16, 1e17, 1e17])

    out = junction_depth(structure)
    # 零点在 0.25 与 0.5 之间：fraction = 1e16/(1e16+9e16) = 0.1
    assert out["depth"] == pytest.approx(0.275)
    assert out["definition"] == "net-doping zero crossing"


def test_peak_requires_1d(tmp_path: Path, fixtures: Path) -> None:
    from silvaco_mcp.structure import read_structure as read2d

    structure = read2d(fixtures / "minimal_str.ssf")
    with pytest.raises(ValueError, match="1D"):
        peak(structure, 115)


# ---------------------------------------------------------------- 出口


def test_surface_profile_rejects_1d(fixtures: Path) -> None:
    out = surface_profile(path=str(fixtures / FIXTURE), write_csv=False)
    assert not out["ok"]
    assert "1D" in out["error"]


def test_render_profile_1d_png(fixtures: Path, tmp_path: Path) -> None:
    structure = _read(fixtures)
    data = render_profile_1d(structure, 5)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) > 1000
    target = tmp_path / "profile.png"
    target.write_bytes(data)
    assert target.stat().st_size == len(data)

    with pytest.raises(ValueError, match="1D"):
        render_profile_1d(read_structure(fixtures / "minimal_str.ssf"), 115)


def test_collect_results_writes_1d_profile(tmp_path: Path, fixtures: Path) -> None:
    case = tmp_path / "cases" / "imp"
    case.mkdir(parents=True)
    (case / "final.str").write_bytes((fixtures / FIXTURE).read_bytes())

    collected = collect_results(case)

    assert collected.structure is not None
    # 默认字段优先受主 72
    assert default_profile_code(collected.structure) == 72
    profile = [png for png in collected.pngs if png["kind"] == "profile"]
    assert profile, collected.notes
    assert profile[0]["code"] == 72
    assert profile[0]["label"] == "Acceptor"
    assert (case / "results" / "profile-72.png").is_file()
    # 1D 不走材料图/云图
    assert {png["kind"] for png in collected.pngs} == {"profile"}

    payload = summarize(collected, case)
    assert payload["structure"]["dimension"] == 1
    assert payload["structure"]["depth_range"] == pytest.approx([0.0, 1.0])


def test_default_code_skips_constant_zero_field(fixtures: Path) -> None:
    """diffus 结构常带全零的 71/72；默认字段不能画成一条零线。"""
    from dataclasses import replace

    structure = _read(fixtures)
    fields = dict(structure.fields)
    fields[71] = np.zeros_like(fields[71])
    fields[72] = np.zeros_like(fields[72])
    assert default_profile_code(replace(structure, fields=fields)) == 5


def test_compute_values_skips_2d_recipes_for_1d(fixtures: Path) -> None:
    notes: list[str] = []
    envelopes = compute_values(
        None, _read(fixtures),
        deck_text="go athena\nimplant boron dose=1e13\n",
        notes=notes,
    )
    assert envelopes == []
    assert any("1D 结构" in note for note in notes)
