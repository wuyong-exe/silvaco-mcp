from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import (
    FieldConsistencyError,
    FieldNotFound,
    FormatError,
    NotStructureFile,
)
from silvaco_mcp.structure import read_structure

from helpers import write_sample


def test_read_minimal_structure(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")

    assert structure.node_count == 4
    assert structure.triangle_count == 2
    assert structure.region_materials == {1: 3}
    assert structure.electrodes == {"anode": 1}
    assert structure.field_codes == (513, 115, 71, 72)
    np.testing.assert_array_equal(structure.node_ids, [1, 2, 3, 4])
    np.testing.assert_array_equal(structure.triangles, [[0, 1, 2], [1, 3, 2]])
    np.testing.assert_array_equal(structure.triangle_regions, [1, 1])


def test_node_index_offset_between_c_and_n(fixtures: Path) -> None:
    """c 的 id 从 1 开始，n 从 0 开始，差 1。"""
    structure = read_structure(fixtures / "minimal_str.ssf")
    np.testing.assert_allclose(structure.field(115), [-1e17, -1e17, -9e16, -9e16])
    np.testing.assert_allclose(structure.xy, [[0, 0], [1, 0], [0, 1], [1, 1]])
    assert structure.bounds() == (0.0, 1.0, 0.0, 1.0)


def test_field_lookup(fixtures: Path) -> None:
    structure = read_structure(fixtures / "minimal_str.ssf")
    assert structure.has(115)
    with pytest.raises(FieldNotFound, match="115|211"):
        structure.field(211)


def test_console_log_is_not_a_structure(fixtures: Path) -> None:
    with pytest.raises(NotStructureFile):
        read_structure(fixtures / "console.log")


def _structure_text(values: str) -> str:
    return (
        "v ATLAS\n"
        "#SSF 2.0 generic\n"
        "c 1 0 0 0\n"
        "c 2 1 0 0\n"
        "c 3 0 1 0\n"
        "t 1 1 1 2 3 -1024 -1024 -1024\n"
        "s 3 211 220 224\n"
        f"n 0 3 {values}\n"
        "n 1 3 5.0 3.0 4.0\n"
        "n 2 3 0.0 0.0 0.0\n"
    )


def test_magnitude_consistency_passes(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "ok.str", _structure_text("5.0 3.0 4.0"))
    structure = read_structure(path)
    np.testing.assert_allclose(structure.field(211), [5.0, 5.0, 0.0])


def test_magnitude_consistency_detects_wrong_mapping(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "bad.str", _structure_text("6.0 3.0 4.0"))
    with pytest.raises(FieldConsistencyError, match="不符"):
        read_structure(path)


def test_inconsistent_node_counts(tmp_path: Path) -> None:
    text = _structure_text("5.0 3.0 4.0").replace("n 1 3 5.0 3.0 4.0\n", "")
    path = write_sample(tmp_path, "missing_node.str", text)
    with pytest.raises(FormatError, match="节点数不一致"):
        read_structure(path)


def test_geometry_only_structure_is_accepted(fixtures: Path) -> None:
    """纯几何 .str（CMP/刻蚀终态）没有 s/n 记录，仍应可解析、可出材料图。"""
    structure = read_structure(fixtures / "geometry_only.ssf")

    assert structure.node_count == 3
    assert structure.triangle_count == 1
    assert structure.field_codes == ()
    assert structure.fields == {}
    assert structure.region_materials == {1: 3}
    assert any("纯几何" in note for note in structure.diagnostics)


def test_structure_version_parsed_from_header(fixtures: Path) -> None:
    """``#ATHENA version 5.21.2 (aka 5.22.3.R)`` 要能读出版本，供证据链使用。"""
    structure = read_structure(fixtures / "geometry_only.ssf")
    assert structure.meta.tool == "ATHENA"
    assert structure.meta.version == "5.21.2"


def test_declared_but_missing_node_records_is_still_an_error(tmp_path: Path) -> None:
    """有 s 声明、n 全缺 = 截断文件，不能当纯几何放过。"""
    text = _structure_text("5.0 3.0 4.0")
    lines = [line for line in text.splitlines() if not line.startswith("n ")]
    path = write_sample(tmp_path, "truncated.str", "\n".join(lines) + "\n")
    with pytest.raises(NotStructureFile, match="缺少 n 记录"):
        read_structure(path)
