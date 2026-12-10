from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec import api
from silvaco_mcp.exec.api import plan_sweep, record_values, run_sweep, sweep_results
from silvaco_mcp.exec.jobs import JobRegistry
from silvaco_mcp.exec.record import RecordStore, sha256_of

DECK = """\
go athena

line x loc=0.0 spac=0.1
line x loc=3.0 spac=0.1
line y loc=0.0 spac=0.02
line y loc=1.0 spac=0.1
init silicon

deposit polysilicon thick=0.5 divis=10
structure outf=pre.str

rate.polish polysilicon machine=cmp u.m soft=0.1 height.fac=0.001 length.fac=0.025 kinetic.fac=10
polish machine=cmp time=4.5 min
structure outf=post.str
quit
"""


def _settings(tmp_path: Path) -> Settings:
    return Settings(install_root=None, workspace_root=tmp_path / "cases")


def _plan(tmp_path: Path, points: list[dict], **kwargs):
    settings = _settings(tmp_path)
    deck = tmp_path / "base.in"
    deck.write_text(DECK, encoding="latin-1")
    plan = plan_sweep(deck_path=str(deck), points=points, case="demo",
                      settings=settings, **kwargs)
    return settings, plan


def _install_fakes(monkeypatch, tmp_path: Path) -> None:
    """把 detect 与 runner 换成假件：不启动任何进程。"""
    install = types.SimpleNamespace(
        launcher=tmp_path / "fake-silvaco.exe",
        resources=object(),
        issues=(),
    )
    monkeypatch.setattr(
        api, "detect_silvaco",
        lambda settings, probe_banner=False: install,
    )

    class FakeRunner:
        def __init__(self, settings: Settings) -> None:
            self.max_concurrency = 2
            self.registry = JobRegistry(settings)

        def submit(self, record, command) -> None:
            if "bad" in record.case:
                record.state = "failed"
                record.diagnosis = ["fake solver failure"]
            else:
                record.state = "done"
                record.diagnosis = []
            self.registry.save(record)

    monkeypatch.setattr(
        api, "_runner",
        lambda settings, resources=None: (FakeRunner(settings), "test"),
    )


# ---------------------------------------------------------------- plan


def test_plan_rewrites_only_named_params(tmp_path: Path) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "fast", "params": {"time": 1.0}},
        {"name": "slow", "params": {"time": 4.5}},
    ])
    assert plan["ok"], plan

    sweep_dir = settings.sweep_dir(plan["sweep_id"])
    texts = {}
    for point in plan["points"]:
        path = sweep_dir / point["deck"]
        texts[point["name"]] = path.read_text(encoding="latin-1")
        assert point["deck_sha256"] == sha256_of(path)

    def normalize(text: str) -> list[str]:
        return [
            line for line in text.splitlines()
            if "time=" not in line and "structure outf=" not in line
        ]

    assert normalize(texts["fast"]) == normalize(texts["slow"])
    assert "time=1 " in texts["fast"]
    assert "time=4.5 " in texts["slow"]


def test_plan_outputs_are_unique_pure_filenames(tmp_path: Path) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "b", "params": {"time": 2.0}},
    ])
    assert plan["ok"], plan
    sweep_dir = settings.sweep_dir(plan["sweep_id"])

    names = []
    for point in plan["points"]:
        text = (sweep_dir / point["deck"]).read_text(encoding="latin-1")
        for line in text.splitlines():
            if "structure outf=" not in line:
                continue
            value = line.split("outf=", 1)[1].strip()
            assert "/" not in value and "\\" not in value, value
            assert point["name"] in value
            names.append(value)
    assert len(names) == 4
    assert len(set(names)) == 4


def test_plan_records_transformations(tmp_path: Path) -> None:
    _, plan = _plan(tmp_path, [{"name": "a", "params": {"time": 1.0}}])
    kinds = {item["kind"] for item in plan["points"][0]["transformations"]}
    assert kinds == {"param", "output-name"}
    for item in plan["points"][0]["transformations"]:
        assert item["reason"]
        assert item["injected"]


def test_plan_unknown_param_is_an_error(tmp_path: Path) -> None:
    settings, plan = _plan(tmp_path, [{"name": "a", "params": {"nope": 1}}])
    assert not plan["ok"]
    assert "未在 deck 中找到" in plan["error"]
    assert "time" in plan["error"], "错误里应列出 deck 中实际存在的键"


def test_plan_requires_explicit_points(tmp_path: Path) -> None:
    _, plan = _plan(tmp_path, [])
    assert not plan["ok"]
    assert "points" in plan["error"]


def test_plan_rejects_multi_simulator(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    deck = tmp_path / "multi.in"
    deck.write_text("go athena\ninitial\ngo atlas\nquit\n", encoding="latin-1")
    plan = plan_sweep(deck_path=str(deck), points=[{"name": "a", "params": {"x": 1}}],
                      settings=settings)
    assert not plan["ok"]
    assert "多" in plan["error"] or "multiple" in plan["error"]


def test_plan_points_are_not_cartesian(tmp_path: Path) -> None:
    points = [
        {"name": f"p{index}", "params": {"time": index + 1.0}}
        for index in range(12)
    ]
    _, plan = _plan(tmp_path, points)
    assert plan["ok"], plan
    assert len(plan["points"]) == 12


# ---------------------------------------------------------------- run


def _two_point_plan(tmp_path: Path):
    return _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "b", "params": {"time": 2.0}},
    ])


def test_run_sweep_assigns_sweep_id(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _two_point_plan(tmp_path)
    _install_fakes(monkeypatch, tmp_path)

    out = run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)
    assert out["ok"], out
    store = RecordStore(settings.workspace_root)
    for point in out["points"]:
        assert point["state"] == "done"
        record = store.get(point["case"], point["record_id"])
        assert record is not None
        assert record.sweep_id == plan["sweep_id"]


def test_run_sweep_continue_on_failure(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "bad", "params": {"time": 2.0}},
        {"name": "c", "params": {"time": 3.0}},
    ])
    _install_fakes(monkeypatch, tmp_path)

    out = run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)
    states = [point["state"] for point in out["points"]]
    assert states == ["done", "failed", "done"]
    assert out["points"][1]["diagnosis"]
    assert not out["ok"]


def test_run_sweep_abort_blocks_remaining(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "bad", "params": {"time": 2.0}},
        {"name": "c", "params": {"time": 3.0}},
    ], on_point_failure="abort")
    _install_fakes(monkeypatch, tmp_path)

    out = run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)
    states = [point["state"] for point in out["points"]]
    assert states == ["done", "failed", "blocked"]
    assert "abort" in out["points"][2]["diagnosis"][0]


def test_run_sweep_budget_stops_submission(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "b", "params": {"time": 2.0}},
        {"name": "c", "params": {"time": 3.0}},
    ], total_budget_s=1.0)
    _install_fakes(monkeypatch, tmp_path)

    ticks = [0.0, 0.0] + [100.0] * 50

    def fake_time():
        return ticks.pop(0) if ticks else 100.0

    monkeypatch.setattr(api.time, "time", fake_time)

    out = run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)
    states = [point["state"] for point in out["points"]]
    assert states[0] == "done"
    assert states[1:] == ["skipped_budget", "skipped_budget"]


def test_run_sweep_rejects_tampered_plan(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _two_point_plan(tmp_path)
    _install_fakes(monkeypatch, tmp_path)
    deck = settings.sweep_dir(plan["sweep_id"]) / plan["points"][0]["deck"]
    with deck.open("a", encoding="latin-1") as handle:
        handle.write("# tampered\n")

    out = run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)
    assert not out["ok"]
    assert "不一致" in out["error"]


# ---------------------------------------------------------------- results


def test_sweep_results_matrix_and_revalidation(tmp_path: Path, monkeypatch) -> None:
    settings, plan = _plan(tmp_path, [
        {"name": "a", "params": {"time": 1.0}},
        {"name": "bad", "params": {"time": 2.0}},
    ])
    _install_fakes(monkeypatch, tmp_path)
    run_sweep(sweep_id=plan["sweep_id"], wait=True, settings=settings)

    case_a = plan["points"][0]["case_name"]
    recorded = record_values(
        case=case_a,
        values=[{
            "name": "thickness", "value": 0.5, "unit": "um",
            "source": "statistic", "inputs": ["base.in"],
        }],
        settings=settings,
    )
    assert recorded["ok"], recorded

    out = sweep_results(sweep_id=plan["sweep_id"], settings=settings)
    assert out["ok"], out
    rows = {row["point"]: row for row in out["rows"]}
    assert rows["a"]["values"]["thickness"]["verification"] == "unverified"
    assert rows["bad"]["state"] == "failed"
    assert rows["bad"]["values"] == {}
    assert Path(out["matrix"]).is_file()
    header = Path(out["matrix"]).read_text(encoding="utf-8").splitlines()[0]
    assert "thickness" in header and "thickness.verification" in header

    # 篡改输入 → 复验降级
    (settings.case_dir(case_a) / "base.in").write_text(
        "tampered", encoding="latin-1"
    )
    again = sweep_results(sweep_id=plan["sweep_id"], settings=settings)
    rows = {row["point"]: row for row in again["rows"]}
    assert rows["a"]["values"]["thickness"]["verification"] == "failed"


def test_cli_points_argument_accepts_file_and_inline(tmp_path: Path) -> None:
    """--points 既接受 JSON 文件，也接受内联 JSON（盲测反馈的可用性修正）。"""
    from silvaco_mcp.cli import _load_points_argument

    inline = '[{"name": "a", "params": {"time": 1}}]'
    assert _load_points_argument(inline) == [{"name": "a", "params": {"time": 1}}]

    path = tmp_path / "points.json"
    path.write_text('{"points": [{"name": "b", "params": {"time": 2}}]}',
                    encoding="utf-8")
    assert _load_points_argument(str(path)) == [{"name": "b", "params": {"time": 2}}]
