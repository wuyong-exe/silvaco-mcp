from __future__ import annotations

from pathlib import Path

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import (
    _stage_inputs,
    cancel_job,
    get_job_status,
    read_results,
    record_values,
    run_deck,
)
from silvaco_mcp.exec.jobs import JobRegistry
from silvaco_mcp.exec.record import sha256_of
from silvaco_mcp.exec.results import collect_results, compute_values, summarize
from silvaco_mcp.structure import read_structure

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        install_root=None,
        workspace_root=tmp_path / "cases",
        max_concurrency=1,
        job_timeout_s=5.0,
        max_retries=0,
    )


def test_run_deck_requires_exactly_one_source(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert not run_deck(settings=settings)["ok"]
    assert not run_deck(deck_text="go atlas\n", deck_path="x.in",
                        settings=settings)["ok"]


def test_run_deck_rejects_unsupported_simulator(tmp_path: Path) -> None:
    payload = run_deck(deck_text="go victorydevice\nsolve init\n",
                       settings=_settings(tmp_path))
    assert not payload["ok"]
    assert "不支持" in payload["error"]


def test_run_deck_rejects_multi_simulator(tmp_path: Path) -> None:
    text = "go athena\ninitial\ngo atlas\nsolve init\n"
    payload = run_deck(deck_text=text, settings=_settings(tmp_path))
    assert not payload["ok"]
    assert "多个求解器" in payload["error"]
    assert payload["simulators"] == ["athena", "atlas"]


def test_run_deck_without_launcher(tmp_path: Path) -> None:
    payload = run_deck(deck_text="go atlas\nsolve init\nquit\n",
                       settings=_settings(tmp_path))
    assert not payload["ok"]
    assert "启动器" in payload["error"]


def test_run_deck_rejects_bad_mode(tmp_path: Path) -> None:
    payload = run_deck(deck_text="go atlas\n", mode="turbo",
                       settings=_settings(tmp_path))
    assert not payload["ok"]
    assert "mode" in payload["error"]


def test_status_unknown_job(tmp_path: Path) -> None:
    payload = get_job_status(job_id="doesnotexist", settings=_settings(tmp_path))
    assert not payload["ok"]


def test_status_lists_jobs(tmp_path: Path) -> None:
    payload = get_job_status(settings=_settings(tmp_path))
    assert payload["ok"]
    assert payload["jobs"] == []


def test_cancel_unknown_job(tmp_path: Path) -> None:
    payload = cancel_job(job_id="doesnotexist", settings=_settings(tmp_path))
    assert not payload["ok"]


def test_read_results_requires_identifier(tmp_path: Path) -> None:
    payload = read_results(settings=_settings(tmp_path))
    assert not payload["ok"]


def test_read_results_missing_case(tmp_path: Path) -> None:
    payload = read_results(case="nope", settings=_settings(tmp_path))
    assert not payload["ok"]
    assert "nope" in payload["error"]


def test_single_material_structure_still_renders_materials(tmp_path: Path) -> None:
    """单材料结构（刻蚀/剥离终态）也要出材料图：形貌本身就是结果。"""
    case = tmp_path / "cases" / "single"
    case.mkdir(parents=True)
    (case / "out.str").write_bytes((FIXTURES / "minimal_str.ssf").read_bytes())

    collected = collect_results(case)

    kinds = {png["kind"] for png in collected.pngs}
    assert "materials" in kinds, collected.notes
    assert any("单材料结构" in note for note in collected.notes), collected.notes
    # 产物名带结构名：同一案例读两个结构不会互相覆盖（D10）
    assert (case / "results" / "materials-out.png").is_file()


def test_structure_selection_by_name(tmp_path: Path) -> None:
    """一个 deck 写多个 .str 时按名字取样，不默默只读最新那个。"""
    case = tmp_path / "cases" / "multi"
    case.mkdir(parents=True)
    source = (FIXTURES / "minimal_str.ssf").read_bytes()
    for name in ("marker_a.str", "marker_b.str"):
        (case / name).write_bytes(source)

    picked = collect_results(case, structure_name="marker_a.str", render=False)
    assert picked.structure is not None
    assert picked.structure.source.name == "marker_a.str"

    missing = collect_results(case, structure_name="absent.str", render=False)
    assert missing.structure is None
    assert any("absent.str" in note for note in missing.notes), missing.notes

    summary = summarize(picked, case)
    assert summary["available"][".str"] == ["marker_a.str", "marker_b.str"]


def test_oxidation_recipes_skipped_for_etch_deck() -> None:
    """刻蚀 deck 不注册氧化类配方：不适用不该伪装成 failed。"""
    structure = read_structure(FIXTURES / "minimal_str.ssf")
    notes: list[str] = []
    envelopes = compute_values(
        None, structure,
        deck_text="go athena\nrate.etch machine=wet silicon wet.etch isotropic=0.3 u.m\n"
                  "etch machine=wet time=1 minutes\n",
        notes=notes,
    )
    assert envelopes == []
    assert any("氧化类配方跳过" in note for note in notes), notes


def test_oxidation_recipes_registered_for_oxidation_deck() -> None:
    structure = read_structure(FIXTURES / "minimal_str.ssf")
    envelopes = compute_values(
        None, structure, deck_text="go athena\noxidize time=30 temp=1000\n"
    )
    assert any(e.name == "si_consumption_ratio" for e in envelopes), [e.name for e in envelopes]


def test_stage_inputs_copies_referenced_files(tmp_path: Path) -> None:
    """deck 引用的同目录输入文件随 deck 进案例工作区（不改 deck）。"""
    source_dir = tmp_path / "src"
    target_dir = tmp_path / "case"
    source_dir.mkdir()
    target_dir.mkdir()
    deck = source_dir / "d.in"
    text = "go athena\ninit infile=mask.str\nquit\n"
    deck.write_text(text, encoding="latin-1")
    (source_dir / "mask.str").write_text("structure", encoding="latin-1")

    staged = _stage_inputs(deck, target_dir, text)

    assert staged == ["mask.str"]
    assert (target_dir / "mask.str").read_text(encoding="latin-1") == "structure"
    assert _stage_inputs(deck, target_dir, text) == [], "已存在不覆盖、不重复"


def test_default_field_rule_for_process_structures() -> None:
    """无电极的多区域结构默认画区域索引，有电极的器件结构仍掺杂优先（D11）。"""
    from dataclasses import replace

    from silvaco_mcp.exec.results import default_field

    structure = read_structure(FIXTURES / "minimal_str.ssf")
    assert default_field(structure) == 115, "单区域结构没有形貌可看，掺杂优先"

    multi = replace(structure, region_materials={1: 3, 2: 1}, electrodes={})
    assert default_field(multi) == 513

    device = replace(structure, region_materials={1: 3, 2: 1})
    assert default_field(device) == 115


def test_geometry_only_structure_renders_materials(tmp_path: Path) -> None:
    """纯几何结构（CMP/刻蚀终态）没有场量，材料图仍要出、并说明原因。"""
    case = tmp_path / "cases" / "geo"
    case.mkdir(parents=True)
    (case / "pre.str").write_bytes((FIXTURES / "geometry_only.ssf").read_bytes())

    collected = collect_results(case)

    assert "materials" in {png["kind"] for png in collected.pngs}, collected.notes
    assert any("没有任何场量" in note for note in collected.notes), collected.notes


def test_record_values_persists_and_revalidates(tmp_path: Path) -> None:
    """agent 自算值能进记录、带出处；输入被改后自动降级 failed。"""
    settings = _settings(tmp_path)
    case_dir = settings.case_dir("cmp")
    case_dir.mkdir(parents=True)
    deck = case_dir / "d.in"
    deck.write_text("go athena\nquit\n", encoding="latin-1")
    artifact = case_dir / "post.str"
    artifact.write_text("geometry", encoding="latin-1")

    registry = JobRegistry(settings)
    registry.create(case="cmp", simulator="athena", deck=deck, mode="run",
                    timeout_s=60.0, cwd=case_dir)

    payload = record_values(case="cmp", settings=settings, values=[{
        "name": "H_field", "value": 0.5044, "unit": "um",
        "source": "derived", "recipe": "cmp.field-height@1",
        "inputs": ["post.str"], "params": {"samples": 1201},
        "assumptions": ["表面高度取竖直线与三角边交点的最小 y"],
    }])
    assert payload["ok"], payload
    stored = {value["name"]: value for value in payload["values"]}
    assert stored["H_field"]["verification"] == "unverified"
    assert stored["H_field"]["inputs"][0]["sha256"] == sha256_of(artifact)

    artifact.write_text("tampered", encoding="latin-1")
    again = record_values(case="cmp", settings=settings, values=[{
        "name": "note_value", "value": 1.0, "source": "statistic"}])
    assert again["ok"], again
    assert "H_field" in again["invalidated"]
    stored = {value["name"]: value for value in again["values"]}
    assert stored["H_field"]["verification"] == "failed"
