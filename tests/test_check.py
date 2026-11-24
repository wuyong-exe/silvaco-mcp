from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.exec.check import check_deck, first_go_target, parse_statements

from helpers import write_sample

MINIMAL_ATLAS = """\
# minimal atlas deck
go atlas
mesh
x.mesh loc=0 spac=0.5
region num=1 silicon
electrode name=anode top
doping n.type conc=1e16 uniform
models srh
solve init
log outf=test.log
solve vanode=0.5
quit
"""


def test_parse_backslash_continuation() -> None:
    text = "material taun0=1e-7 \\\n  taup0=1e-7\nsolve init\n"
    statements, issues = parse_statements(text)
    assert not issues
    assert statements[0].text == "material taun0=1e-7 taup0=1e-7"
    assert statements[1].keyword == "solve"


def test_parse_plus_continuation_and_spice() -> None:
    text = ".MODEL D1 D ( IS=1e-9\n+ N=2 )\ngo atlas\n"
    statements, _ = parse_statements(text)
    assert [s.keyword for s in statements] == ["go"]


def test_parse_comments_and_blank_lines() -> None:
    text = "# comment\n\n   # indented comment\ngo atlas\n"
    statements, _ = parse_statements(text)
    assert len(statements) == 1
    assert statements[0].line == 4


def test_parse_dangling_continuation() -> None:
    _, issues = parse_statements("go atlas\nmaterial x=1 \\\n")
    assert [i.code for i in issues] == ["dangling-continuation"]
    assert issues[0].line == 2


def test_check_minimal_deck_is_ok(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "ok.in", MINIMAL_ATLAS)
    report = check_deck(path)
    assert report.ok
    assert report.simulator == "atlas"
    assert report.statements >= 10


def test_check_unsupported_simulator(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "vd.in", "go victorydevice\nsolve init\n")
    report = check_deck(path)
    assert not report.ok
    assert {i.code for i in report.errors} == {"unsupported-simulator"}


def test_check_missing_go(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "nogo.in", "mesh\nsolve init\n")
    report = check_deck(path)
    assert {i.code for i in report.errors} == {"missing-go"}


def test_check_unbalanced_quotes(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "quote.in", 'go atlas\nmaterial workf="4.9\n')
    report = check_deck(path)
    assert any(i.code == "unbalanced-quotes" for i in report.errors)


def test_check_region_before_mesh(tmp_path: Path) -> None:
    text = "go atlas\nregion num=1 silicon\nmesh\nsolve init\n"
    path = write_sample(tmp_path, "order.in", text)
    report = check_deck(path)
    assert any(i.code == "region-before-mesh" for i in report.warnings)


def test_check_quiet_on_athena_process_only_deck(tmp_path: Path) -> None:
    text = "go athena\nline x loc=0 spac=0.1\ninitial\ndeposit oxide thick=0.1\nquit\n"
    path = write_sample(tmp_path, "athena.in", text)
    report = check_deck(path)
    assert report.ok
    # 工艺 deck 没有 solve 是正常的
    assert not any(i.code in {"no-solve", "no-solve-init"} for i in report.issues)


def test_first_go_target() -> None:
    assert first_go_target("go atlas\nquit\n") == "atlas"
    assert first_go_target("set x=1\ngo Athena\n") == "athena"
    assert first_go_target("mesh\n") is None


def test_missing_input_file_is_warned(tmp_path: Path) -> None:
    """deck 引用的输入文件不在同目录：运行时会变成难回溯的 cannot open file。"""
    text = "go athena\ninit infile=mask.str\nquit\n"
    path = write_sample(tmp_path, "etch.in", text)

    report = check_deck(path)
    missing = [i for i in report.warnings if i.code == "missing-input"]
    assert missing and "mask.str" in missing[0].message
    assert report.ok, "缺失输入文件是 warning，不该升级成 error"

    write_sample(tmp_path, "mask.str", "dummy")
    assert not [
        i for i in check_deck(path).warnings if i.code == "missing-input"
    ]


def test_variable_infile_is_not_guessed(tmp_path: Path) -> None:
    text = 'go athena\ninit infile=$"STRUCT"\nquit\n'
    report = check_deck(write_sample(tmp_path, "var.in", text))
    assert not [i for i in report.warnings if i.code == "missing-input"]


@pytest.mark.corpus
def test_real_example_deck_is_clean() -> None:
    path = Path(r"C:\sedatools\examples\deckbuild\4.2.5.R\diode\diodeex01\diodeex01.in")
    if not path.is_file():
        pytest.skip("未找到本机示例 deck")
    report = check_deck(path)
    assert report.ok
    assert report.simulator == "atlas"
