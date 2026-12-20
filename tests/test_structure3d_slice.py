"""3D 结构按 z 层切片：slice_layer、CLI 入口、PNG 与边界。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp import cli
from silvaco_mcp.structure import _LAYER_CODE, read_structure, slice_layer

FIXTURE = "structure3d.ssf"


def _read(fixtures: Path):
    return read_structure(fixtures / FIXTURE)


# ---------------------------------------------------------------- slice_layer


def test_slice_layer_returns_2d_view(fixtures: Path) -> None:
    structure = _read(fixtures)
    first = slice_layer(structure, 0)
    second = slice_layer(structure, 1)

    assert first.dimension == 2
    assert second.dimension == 2
    assert first.node_count == 4
    assert second.node_count == 4
    assert first.triangle_count == 2
    assert first.prisms == 0
    assert first.xyz is None
    assert first.depth is None
    assert first.xy.shape == (4, 2)
    np.testing.assert_array_equal(first.triangles, structure.triangles)
    np.testing.assert_array_equal(
        first.triangle_regions, structure.triangle_regions
    )
    assert first.region_materials == structure.region_materials
    assert first.electrodes == structure.electrodes
    assert first.meta == structure.meta
    assert first.source == structure.source
    assert first.field_codes == structure.field_codes
    assert any("第 1/2 层" in note and "z=0" in note
               for note in first.diagnostics)
    assert any("第 2/2 层" in note and "z=1" in note
               for note in second.diagnostics)

    np.testing.assert_allclose(first.field(115), [1e13, 3e13, 1e13, 2e13])
    np.testing.assert_allclose(second.field(115), [1e12, 2e12, 3e12, 1e12])
    np.testing.assert_allclose(first.field(613), [0.0] * 4)
    np.testing.assert_allclose(second.field(613), [0.5] * 4)
    np.testing.assert_allclose(first.field(600), [1] * 4)
    np.testing.assert_allclose(second.field(600), [2] * 4)
    # 原 3D 对象不被就地修改
    assert structure.dimension == 3
    assert structure.node_count == 8


def test_slice_layer_rejects_bad_inputs(fixtures: Path) -> None:
    structure = _read(fixtures)
    with pytest.raises(ValueError, match="层号"):
        slice_layer(structure, -1)
    with pytest.raises(ValueError, match="层号"):
        slice_layer(structure, 2)
    with pytest.raises(ValueError, match="层号"):
        slice_layer(structure, "0")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="dimension"):
        slice_layer(read_structure(fixtures / "minimal_str.ssf"), 0)
    with pytest.raises(ValueError, match="dimension"):
        slice_layer(read_structure(fixtures / "profile1d.ssf"), 0)


def test_slice_layer_rejects_non_layered_3d(tmp_path: Path) -> None:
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
    with pytest.raises(ValueError, match="层"):
        slice_layer(structure, 0)


# ---------------------------------------------------------------- 渲染与 CLI


def test_sliced_views_render_and_field_differs_by_layer(fixtures: Path) -> None:
    from silvaco_mcp.render import render_field, render_materials

    structure = _read(fixtures)
    first = slice_layer(structure, 0)
    second = slice_layer(structure, 1)

    mat1 = render_materials(first)
    mat2 = render_materials(second)
    fld1 = render_field(first, 115)
    fld2 = render_field(second, 115)
    assert mat1.startswith(b"\x89PNG") and len(mat1) > 0
    assert mat2.startswith(b"\x89PNG") and len(mat2) > 0
    # 场量按层重取：两层 115 不同 → PNG 字节不同
    assert fld1.startswith(b"\x89PNG") and fld2.startswith(b"\x89PNG")
    assert fld1 != fld2


def test_cli_slice_writes_materials_and_field(
    fixtures: Path, tmp_path: Path, capsys
) -> None:
    target = tmp_path / "out.png"
    code = cli.main([
        "inspect", str(fixtures / FIXTURE),
        "--png", str(target), "--z-layer", "1", "--field", "115",
    ])
    assert code == 0
    out = capsys.readouterr()
    mat = tmp_path / "slice-materials-z1.png"
    fld = tmp_path / "slice-field-z1.png"
    assert mat.is_file() and mat.stat().st_size > 0
    assert fld.is_file() and fld.stat().st_size > 0
    assert not target.exists(), "3D 切片使用规范命名，不写到 --png 的文件名"
    assert "第 1/2 层" in out.out
    assert "z=0" in out.out

    # 第 2 层场量不同（夹具 115：层1=1e13量级、层2=1e12量级且层内不同）
    code2 = cli.main([
        "inspect", str(fixtures / FIXTURE),
        "--png", str(tmp_path / "second.png"),
        "--z-layer", "2", "--field", "115",
    ])
    assert code2 == 0
    capsys.readouterr()
    fld2 = tmp_path / "slice-field-z2.png"
    assert fld2.is_file() and fld2.stat().st_size > 0
    assert fld.read_bytes() != fld2.read_bytes()


def test_cli_slice_directory_target(fixtures: Path, tmp_path: Path, capsys) -> None:
    out_dir = tmp_path / "slices"
    code = cli.main([
        "inspect", str(fixtures / FIXTURE),
        "--png", str(out_dir), "--z-layer", "2",
    ])
    assert code == 0
    capsys.readouterr()
    assert (out_dir / "slice-materials-z2.png").is_file()
    assert (out_dir / "slice-field-z2.png").is_file()


def test_cli_slice_default_field_excludes_600(
    fixtures: Path, tmp_path: Path, capsys
) -> None:
    code = cli.main([
        "inspect", str(fixtures / FIXTURE),
        "--png", str(tmp_path / "out.png"), "--z-layer", "1",
    ])
    assert code == 0
    out = capsys.readouterr().out
    assert "slice-field-z1.png" in out
    # 默认字段是 115 而非层号 600
    from silvaco_mcp.structure import read_structure

    view = slice_layer(read_structure(fixtures / FIXTURE), 0)
    assert view.has(_LAYER_CODE)
    # 默认选 115（可画），不是 600；摘要里仍会列出 600 的字段名（未命名 code:600）
    assert "slice-field-z1.png" in out

    # 显式请求 600 必须拒绝，且不写任何切片文件
    rogue_dir = tmp_path / "rogue"
    code2 = cli.main([
        "inspect", str(fixtures / FIXTURE),
        "--png", str(rogue_dir / "out.png"), "--z-layer", "1",
        "--field", "600",
    ])
    err = capsys.readouterr().err
    assert code2 == 5
    assert "600" in err and "层号" in err
    assert not (rogue_dir / "slice-materials-z1.png").exists()
    assert not (rogue_dir / "slice-field-z1.png").exists()


def test_cli_slice_rejects_missing_or_bad_layer(
    fixtures: Path, tmp_path: Path, capsys
) -> None:
    out_dir = tmp_path / "out"
    code = cli.main([
        "inspect", str(fixtures / FIXTURE), "--png", str(out_dir / "x.png"),
    ])
    assert code == 5
    assert "--z-layer" in capsys.readouterr().err
    assert not (out_dir / "slice-materials-z1.png").exists()

    for bad in ("0", "3"):
        code = cli.main([
            "inspect", str(fixtures / FIXTURE),
            "--png", str(out_dir / "x.png"), "--z-layer", bad,
        ])
        assert code == 5
        assert "层号" in capsys.readouterr().err
    assert not out_dir.exists()

    # --z-layer 仅适用于 3D
    two_d = fixtures / "minimal_str.ssf"
    code = cli.main([
        "inspect", str(two_d), "--png", str(tmp_path / "two.png"),
        "--z-layer", "1",
    ])
    assert code == 5
    assert "3D" in capsys.readouterr().err
