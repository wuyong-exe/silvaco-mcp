from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.errors import FormatError
from silvaco_mcp.ssf import (
    build_meta,
    first_line,
    iter_records,
    parse_counted_codes,
    parse_f_line,
    parse_o_label,
    parse_quoted_label,
)


def test_iter_records_skips_blank_lines(fixtures: Path) -> None:
    records = list(iter_records(fixtures / "minimal_log.ssf"))
    assert records[0].kind == "v"
    assert records[0].tokens == ("ATLAS",)
    assert [r.kind for r in records][:7] == ["v", "#", "#", "#", "#", "#", "y"]
    assert all(r.raw for r in records)


def test_iter_records_tolerates_double_spaces(fixtures: Path) -> None:
    path = fixtures / "minimal_str.ssf"
    codes = [r for r in iter_records(path) if r.kind == "s"]
    assert len(codes) == 1
    assert parse_counted_codes(codes[0]) == (513, 115, 71, 72)


def test_parse_counted_codes_rejects_mismatch(fixtures: Path) -> None:
    record = next(r for r in iter_records(fixtures / "minimal_log.ssf") if r.kind == "p")
    broken = type(record)(kind=record.kind, tokens=("6", "2", "601"), line_no=1, raw="p 6 2 601")
    with pytest.raises(FormatError, match="声明 6 个字段"):
        parse_counted_codes(broken)


def test_parse_f_line_quoted_and_bare(tmp_path: Path) -> None:
    quoted = tmp_path / "quoted.ssf"
    quoted.write_text('f 2 "anode" "cathode"\n', encoding="latin-1")
    bare = tmp_path / "bare.ssf"
    bare.write_text("f 5 source gate drain input output\n", encoding="latin-1")

    assert parse_f_line(next(iter_records(quoted))) == ("anode", "cathode")
    assert parse_f_line(next(iter_records(bare))) == (
        "source", "gate", "drain", "input", "output",
    )


def test_quoted_and_o_labels(fixtures: Path) -> None:
    records = list(iter_records(fixtures / "o_labels.ssf"))
    q_line = next(r for r in records if r.kind == "p")
    assert parse_counted_codes(q_line) == (2, 20, 3000)

    o_line = next(r for r in records if r.kind == "o")
    assert parse_o_label(o_line) == (1, "temperature(K)")


def test_parse_quoted_label(fixtures: Path) -> None:
    record = next(r for r in iter_records(fixtures / "minimal_log.ssf") if r.kind == "Q")
    assert parse_quoted_label(record) == "Int. Voltage #01"


def test_build_meta(fixtures: Path) -> None:
    comments = [r.raw for r in iter_records(fixtures / "minimal_log.ssf") if r.kind == "#"]
    meta = build_meta("ATLAS", comments)
    assert meta.tool == "ATLAS"
    assert meta.version == "5.30.0.R"
    assert meta.created_at.startswith("Fri Nov 13")
    assert meta.format_version == "2.0"


def test_first_line(fixtures: Path) -> None:
    assert first_line(fixtures / "console.log") == "ATHENA version 5.30.0.R"
