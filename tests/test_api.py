from __future__ import annotations

from pathlib import Path

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import (
    cancel_job,
    get_job_status,
    read_results,
    run_deck,
)
from silvaco_mcp.exec.results import collect_results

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


def test_single_material_structure_notes_skip(tmp_path: Path) -> None:
    """单材料结构（刻蚀/剥离终态常见）不静默跳过：note 说明原因，字段图照出。"""
    case = tmp_path / "cases" / "single"
    case.mkdir(parents=True)
    (case / "out.str").write_bytes((FIXTURES / "minimal_str.ssf").read_bytes())

    collected = collect_results(case)

    assert any("材料图跳过" in note for note in collected.notes), collected.notes
    assert not (case / "results" / "materials.png").exists()
    assert collected.pngs, "字段图/区域图仍应产出"
