from __future__ import annotations

import json
from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.pipeline import build_plan, evaluate_split, write_plan_files

from helpers import write_sample

MOS1_LIKE = """\
go athena
line y loc=0 spac=0.1
init orient=100
structure outfile=mos1ex01_0.str

go atlas
models cvt srh print
method newton
solve init
log outf=mos1ex01_1.log
solve vgate=0 vstep=0.25 vfinal=3.0 name=gate
quit
"""


def test_split_two_sections() -> None:
    sections, issues, limitations = evaluate_split(MOS1_LIKE)
    assert not issues
    assert [s.simulator for s in sections] == ["athena", "atlas"]
    assert limitations == []            # 该 deck 无 extract


def test_rejects_unsupported_first_section() -> None:
    text = "go devedit\nmesh\ngo atlas\nsolve init\n"
    _, issues, _ = evaluate_split(text)
    assert any("devedit" in item for item in issues)


def test_rejects_wrong_order() -> None:
    text = "go atlas\nsolve init\ngo athena\nline y loc=0\n"
    _, issues, _ = evaluate_split(text)
    assert any("白名单组合" in item for item in issues)


def test_rejects_cross_section_variables() -> None:
    text = 'go athena\nset x=1\ngo atlas\nsolve vgate=$"x"\n'
    _, issues, _ = evaluate_split(text)
    assert any("变量" in item for item in issues)


def test_rejects_loop_in_section() -> None:
    text = "go athena\nloop steps=2\nl.end\ngo atlas\nsolve init\n"
    _, issues, _ = evaluate_split(text)
    assert any("loop" in item for item in issues)


def test_extract_reported_as_limitation() -> None:
    text = "go athena\nstructure outfile=a.str\ngo atlas\nextract name=\"x\" 1\n"
    _, issues, limitations = evaluate_split(text)
    assert not issues
    assert any("extract" in item for item in limitations)


def test_build_plan_explicit_handoff_keeps_deck() -> None:
    """atlas 段自带 mesh infile → 沿用原文，不注入。"""
    text = MOS1_LIKE.replace(
        "go atlas\nmodels cvt srh print",
        "go atlas\nmesh infile=mos1ex01_0.str\nmodels cvt srh print",
    )
    plan = build_plan(text, case="demo")
    assert plan.handoff == "explicit"
    assert plan.handoff_file == "mos1ex01_0.str"
    assert all(not s.transformations for s in plan.sections)


def test_build_plan_injects_for_auto_interface() -> None:
    """官方 mos1ex01 形态：atlas 段无加载语句 → 注入 mesh infile。"""
    plan = build_plan(MOS1_LIKE, case="demo")
    assert plan.handoff == "injected"
    assert plan.handoff_file == "mos1ex01_0.str"   # athena 段尾已有落盘

    kinds = [t.kind for s in plan.sections for t in s.transformations]
    assert kinds == ["inject-mesh-infile"]         # athena 已有落盘，无需补

    atlas = plan.sections[1]
    assert "mesh infile=mos1ex01_0.str" in atlas.text
    # 注入位置：go atlas 之后第一条语句
    lines = atlas.text.splitlines()
    assert lines[1] == "mesh infile=mos1ex01_0.str"


def test_build_plan_injects_structure_outfile_when_missing() -> None:
    """athena 段尾没有落盘语句 → 补写 structure outfile。"""
    text = MOS1_LIKE.replace("structure outfile=mos1ex01_0.str\n\n", "")
    plan = build_plan(text, case="demo")
    assert plan.handoff == "injected"
    kinds = [t.kind for s in plan.sections for t in s.transformations]
    assert kinds == ["inject-structure-outfile", "inject-mesh-infile"]
    assert f"structure outfile={plan.handoff_file}" in plan.sections[0].text


def test_build_plan_rejects_risky(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="白名单组合"):
        build_plan("go atlas\nsolve init\ngo athena\nline y loc=0\n", case="d")
    with pytest.raises(ValueError, match="变量"):
        build_plan('go athena\nset x=1\ngo atlas\nsolve vgate=$"x"\n', case="d")


def test_write_plan_files(tmp_path: Path) -> None:
    settings = Settings(install_root=None, workspace_root=tmp_path / "cases")
    plan = build_plan(MOS1_LIKE, case="demo")
    case_dir = write_plan_files(plan, settings)
    assert (case_dir / "plan.json").is_file()
    assert (case_dir / "stages" / "01-athena" / "deck.in").is_file()
    assert (case_dir / "stages" / "02-atlas" / "deck.in").is_file()
    data = json.loads((case_dir / "plan.json").read_text(encoding="utf-8"))
    assert data["handoff"] == "injected"
    assert len(data["sections"]) == 2
    atlas_deck = (case_dir / "stages" / "02-atlas" / "deck.in").read_text(encoding="latin-1")
    assert "mesh infile=mos1ex01_0.str" in atlas_deck
