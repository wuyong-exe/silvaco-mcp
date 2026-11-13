from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import EmptyDataError, FieldNotFound, FormatError, NotCurveFile
from silvaco_mcp.log import read_curves

from helpers import write_sample


def test_read_minimal_curve_set(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")

    assert curve_set.codes == (2, 601, 20, 3, 602, 21)
    assert curve_set.points == 5
    assert curve_set.skipped_rows == 1          # 末尾 5 个字段的坏行
    assert curve_set.electrodes == ("anode", "cathode")
    assert curve_set.unknown_codes == ()
    assert curve_set.meta.version == "5.30.0.R"


def test_names_resolved_from_q_and_builtin(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")

    internal = curve_set.signal(601)
    assert internal.name == "Int. Voltage #01"
    assert internal.name_source == "Q"

    current = curve_set.signal(20)
    assert current.name == "Current #01"
    assert current.unit == "A/um"

    applied = curve_set.signal(2)
    assert applied.name == "anode voltage"
    assert applied.name_source == "builtin"
    assert applied.confidence == "inferred"

    assert curve_set.signal(3).name == "cathode voltage"


def test_values_are_aligned_by_code(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    np.testing.assert_allclose(
        curve_set.signal(2).values,
        [0.05, 0.1, 0.2, 0.5, 1.0],
    )
    np.testing.assert_allclose(
        curve_set.signal(21).values,
        [-2.395160691e-13, -1.885968586e-12, -9.060845963e-11,
         -6.203418761e-06, -4.829797719e-04],
    )


def test_o_record_offset_mapping(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "o_labels.ssf")
    signal = curve_set.signal(3000)
    assert signal.name == "temperature(K)"
    assert signal.name_source == "o"


def test_console_log_is_not_a_curve_file(fixtures: Path) -> None:
    with pytest.raises(NotCurveFile) as info:
        read_curves(fixtures / "console.log")
    assert info.value.first_line == "ATHENA version 5.30.0.R"
    assert "首行" in str(info.value)


def test_declaration_without_rows_raises(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "empty.log", "v ATLAS\n#SSF 2.0 generic\np 2 2 20\n")
    with pytest.raises(EmptyDataError):
        read_curves(path)


def test_conflicting_second_p_declaration(tmp_path: Path) -> None:
    text = (
        "v ATLAS\np 2 2 20\nd 0.0 1.0\np 2 2 21\nd 0.0 2.0\n"
    )
    path = write_sample(tmp_path, "two_p.log", text)
    with pytest.raises(FormatError, match="多条 p 记录"):
        read_curves(path)


def test_declaration_count_mismatch_is_recorded(tmp_path: Path) -> None:
    """声明列数写错、但数据行与码列一致的旧文件：以实际为准并留诊断。"""
    text = "v ATLAS\n#SSF 2.0 generic\np 2 2 20 61\nd 0.0 1.0e-9 300.0\n"
    path = write_sample(tmp_path, "stale_count.log", text)
    curve_set = read_curves(path)
    assert curve_set.codes == (2, 20, 61)
    assert curve_set.diagnostics
    assert "声明 2 列" in curve_set.diagnostics[0]


def test_signal_lookup_errors(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    with pytest.raises(FieldNotFound) as info:
        curve_set.signal(999)
    assert "999" in str(info.value)
    assert curve_set.by_name("Int. Voltage #01").code == 601
