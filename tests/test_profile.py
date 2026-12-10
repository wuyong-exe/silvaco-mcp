from __future__ import annotations

import json
from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import surface_profile
from silvaco_mcp.exec.record import sha256_of

FIXTURE = "step_mesh_nodes.ssf"


def _settings(tmp_path: Path) -> Settings:
    return Settings(install_root=None, workspace_root=tmp_path / "cases")


def _fixture(fixtures: Path) -> str:
    return str(fixtures / FIXTURE)


def test_sampling_spec_is_required(fixtures: Path) -> None:
    out = surface_profile(path=_fixture(fixtures), write_csv=False)
    assert not out["ok"]
    assert "xs / x_range / x_step / mesh_nodes" in out["error"]


def test_two_sampling_specs_are_rejected(fixtures: Path) -> None:
    out = surface_profile(
        path=_fixture(fixtures), x_range=[0, 2, 101], mesh_nodes=True,
        write_csv=False,
    )
    assert not out["ok"]
    assert "只能提供一种" in out["error"]


def test_uniform_profile_and_source_hash(fixtures: Path) -> None:
    out = surface_profile(
        path=_fixture(fixtures), x_range=[0, 2, 1201], write_csv=False
    )
    assert out["ok"], out
    assert out["sampling"] == {"kind": "uniform", "x0": 0.0, "x1": 2.0, "n": 1201}
    assert out["points"] == 1201
    assert out["h"][600] == pytest.approx(1.0, abs=1e-9)      # x = 1.0，竖直壁取最上点
    assert out["h"][901] == pytest.approx(0.0, abs=1e-9)      # x > 1，右侧台面
    assert out["sha256"] == sha256_of(Path(_fixture(fixtures)))


def test_interval_stats(fixtures: Path) -> None:
    out = surface_profile(
        path=_fixture(fixtures), x_range=[0, 2, 1201],
        intervals=[[0, 1], [1, 2], [5, 6]], write_csv=False,
    )
    left, right, outside = out["intervals"]
    assert left["min"] == pytest.approx(1.0)
    assert left["max"] == pytest.approx(1.0)
    assert left["mean"] == pytest.approx(1.0)
    # 闭区间 [1,2] 只有 x=1 这一点是壁顶（h=1），其余全为 0
    assert right["max"] == pytest.approx(1.0)
    assert right["min"] == pytest.approx(0.0)
    assert right["mean"] == pytest.approx(1 / 601, abs=2e-4)
    assert outside["min"] is None
    assert outside["nan_count"] == outside["count"]


def test_mean_depends_on_sampling_but_extremes_do_not(fixtures: Path) -> None:
    """口径敏感度回归（不依赖未入库的 CMP 实数据）。

    夹具在 x=0.8–1.0 侧壁高处加密了节点，所以 mesh_nodes 的均值被抬高。
    """
    mesh = surface_profile(
        path=_fixture(fixtures), mesh_nodes=True,
        intervals=[[0, 2]], write_csv=False,
    )
    uniform = surface_profile(
        path=_fixture(fixtures), x_range=[0, 2, 1201],
        intervals=[[0, 2]], write_csv=False,
    )
    dense = surface_profile(
        path=_fixture(fixtures), x_range=[0, 2, 60001],
        intervals=[[0, 2]], write_csv=False,
    )
    mesh_stats = mesh["intervals"][0]
    uniform_stats = uniform["intervals"][0]
    dense_stats = dense["intervals"][0]

    assert mesh_stats["mean"] == pytest.approx(6 / 7, abs=2e-3)
    assert mesh_stats["mean"] - uniform_stats["mean"] > 0.3
    assert uniform_stats["mean"] == pytest.approx(dense_stats["mean"], abs=2e-3)
    for stats in (mesh_stats, uniform_stats, dense_stats):
        assert stats["min"] == pytest.approx(0.0, abs=1e-9)
        assert stats["max"] == pytest.approx(1.0, abs=1e-9)

    assert any("mean 依赖采样口径" in note for note in mesh["notes"])
    assert not any("mean 依赖采样口径" in note for note in uniform["notes"])


def test_csv_and_sampling_sidecar(tmp_path: Path, fixtures: Path) -> None:
    settings = _settings(tmp_path)
    case_dir = settings.case_dir("geo")
    case_dir.mkdir(parents=True)
    (case_dir / "post.str").write_bytes(
        (fixtures / FIXTURE).read_bytes()
    )

    out = surface_profile(
        case="geo", x_range=[0, 2, 101], intervals=[[0, 1]], settings=settings
    )
    assert out["ok"], out
    assert out["csv"]
    csv_path = Path(out["csv"])
    assert csv_path.name == "profile-post.csv"
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0] == "x,h"
    assert len(lines) == 1 + 101

    sidecar = json.loads(Path(out["sampling_file"]).read_text(encoding="utf-8"))
    assert sidecar["sampling"] == out["sampling"]
    assert sidecar["sha256"] == out["sha256"]
    assert sidecar["intervals"] == out["intervals"]


def test_geometry_only_structure_is_supported(fixtures: Path) -> None:
    """纯几何 .str（无 field_codes）也要能出轮廓。"""
    out = surface_profile(
        path=_fixture(fixtures), mesh_nodes=True, write_csv=False
    )
    assert out["ok"], out
    assert out["points"] == 7


def test_missing_file_returns_error(tmp_path: Path) -> None:
    out = surface_profile(path=str(tmp_path / "nope.str"), write_csv=False)
    assert not out["ok"]
    assert "不存在" in out["error"]


def test_explicit_xs_sampling(fixtures: Path) -> None:
    out = surface_profile(
        path=_fixture(fixtures), xs=[0.0, 0.5, 1.0, 1.5, 2.0], write_csv=False
    )
    assert out["ok"], out
    assert out["sampling"] == {"kind": "explicit", "n": 5}
    assert out["h"] == pytest.approx([1.0, 1.0, 1.0, 0.0, 0.0])
