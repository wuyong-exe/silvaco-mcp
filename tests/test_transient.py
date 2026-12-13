"""瞬态：analysis 判定、默认时间轴拒绝策略、数学原语。

判定以**日志自身证据**为准（实测依据见 docs/FORMAT.md §2.8）：

- S/Y 码 → ac
- 码 61（Time）→ transient（实测瞬态日志 12/12 都含 61）
- 只有码 40 → unknown
- deck 含时间步进语句但本日志无 61 → 仍按 dc，并记诊断
  （瞬态目录里无 61 的日志是同 deck 的 DC 段，如 mos2ex02_0_01s.log）
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import FormatError
from silvaco_mcp.exec.results import collect_results, default_xy
from silvaco_mcp.log import read_curves
from silvaco_mcp.metrics import transient

FIXTURE = "transient_minimal.log"


def _read(fixtures: Path, deck_text: str | None = None):
    return read_curves(fixtures / FIXTURE, deck_text=deck_text)


def _write_no_time_log(path: Path) -> Path:
    path.write_text(
        "v ATLAS\n"
        "f 2 \"anode\" \"cathode\"\n"
        "p 4 2 20 3 21\n"
        "d 0.0 1.0e-3 1.0 1.0e-3\n"
        "d 0.1 2.0e-3 1.0 2.0e-3\n",
        encoding="latin-1",
    )
    return path


# ---------------------------------------------------------------- 判定


def test_time_code_marks_transient(fixtures: Path) -> None:
    curve_set = _read(
        fixtures, deck_text="go atlas\nsolve vdrain=1 tfinal=1e-6 dt=1e-9\n"
    )
    assert curve_set.analysis == "transient"
    assert any("码 61" in note for note in curve_set.diagnostics)


def test_transient_without_deck_still_detected(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    assert curve_set.analysis == "transient"


def test_deck_time_statements_reported_but_not_guessed(tmp_path: Path) -> None:
    """无 61 时不能凭 deck 把日志标成瞬态，且默认出图必须拒绝猜横轴。"""
    path = _write_no_time_log(tmp_path / "no_time.log")
    for statement in (
        "solve vcgate=3.3 ramptime=1e-9 dt=1e-11 tstop=1e-9",
        "solve b1=100 ramp.lit ramptime=0.1 tstep=1e-3 tstop=5",
        "transient tstep=1e-12 tstop=10e-9",
        "solve vdrain=1 tfinal=1e-6",
    ):
        curve_set = read_curves(path, deck_text=f"go atlas\n{statement}\n")
        assert curve_set.analysis == "dc", statement
        assert curve_set.suspected_transient, statement
        assert any("请显式指定" in note for note in curve_set.diagnostics), statement
        with pytest.raises(ValueError, match="码 61"):
            default_xy(curve_set)


def test_comment_keyword_is_not_suspected(tmp_path: Path) -> None:
    path = _write_no_time_log(tmp_path / "comment.log")
    curve_set = read_curves(
        path,
        deck_text="go atlas\n# solve tfinal=1e-6 (comment only)\nsolve vdrain=1\n",
    )
    assert curve_set.analysis == "dc"
    assert not curve_set.suspected_transient
    assert default_xy(curve_set) == (2, (20, 21))


def test_ac_codes_win_over_time_code(fixtures: Path) -> None:
    """S/Y 码是硬证据，优先于码 61。"""
    curve_set = read_curves(
        fixtures / "ac_minimal.log", deck_text="solve tfinal=1e-6\n"
    )
    assert curve_set.analysis == "ac"


def test_dc_log_still_dc(fixtures: Path) -> None:
    curve_set = read_curves(fixtures / "minimal_log.ssf")
    assert curve_set.analysis == "dc"


def test_unknown_codes_are_not_named(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    assert 82 in curve_set.unknown_codes
    assert 1301 in curve_set.unknown_codes
    assert curve_set.signal(82).name == "code:82"
    assert curve_set.signal(1301).name == "code:1301"


# ---------------------------------------------------------------- 默认横轴


def test_default_xy_uses_time_axis(fixtures: Path) -> None:
    curve_set = _read(fixtures)
    x_code, y_codes = default_xy(curve_set)
    assert x_code == 61
    assert y_codes == (20,)


def test_default_xy_rejects_missing_time_axis(tmp_path: Path) -> None:
    """deck 有时间语句但日志无 61：suspected_transient 让默认出图报错。"""
    path = _write_no_time_log(tmp_path / "forced.log")
    curve_set = read_curves(path, deck_text="go atlas\nsolve tfinal=1e-6\n")
    assert curve_set.analysis == "dc"
    assert curve_set.suspected_transient
    with pytest.raises(ValueError, match="码 61"):
        default_xy(curve_set)


def test_explicit_x_renders_suspected_transient(tmp_path: Path) -> None:
    """调用方显式给横轴时仍可出图（纵轴退回电流码）。"""
    case = tmp_path / "cases" / "tr"
    case.mkdir(parents=True)
    (case / "tr.in").write_text(
        "go atlas\nsolve vdrain=1 tfinal=1e-6 dt=1e-9\n", encoding="latin-1"
    )
    _write_no_time_log(case / "tr.log")

    collected = collect_results(
        case, deck_path=case / "tr.in", x_code=2
    )

    assert collected.curves is not None
    assert collected.curves.suspected_transient
    png = next(item for item in collected.pngs if item["kind"] == "curves")
    assert png["x_code"] == 2
    assert png["y_codes"] == [20, 21]
    # 显式横轴出图成功时，note 不能再说"跳过"
    assert any("已按显式 x_code=2 出图" in note for note in collected.notes)
    assert not any("曲线出图跳过" in note for note in collected.notes)


def test_collect_results_refuses_default_axis_for_suspected_transient(
    tmp_path: Path,
) -> None:
    """同 deck 可能有 DC 段，但无 61 时无法区分 → 默认出图拒绝，不猜横轴。"""
    case = tmp_path / "cases" / "tr3"
    case.mkdir(parents=True)
    (case / "tr.in").write_text(
        "go atlas\nsolve vdrain=1 tfinal=1e-6 dt=1e-9\n"
        "log outf=dc.log\nsolve vgate=0.5 vstep=0.25 vfinal=6\n",
        encoding="latin-1",
    )
    _write_no_time_log(case / "dc.log")

    collected = collect_results(case, deck_path=case / "tr.in")

    assert collected.curves is not None
    assert collected.curves.suspected_transient
    assert collected.pngs == []
    assert any("请用 x_code/--x" in note for note in collected.notes), collected.notes


def test_collect_results_renders_with_time_axis(tmp_path: Path, fixtures: Path) -> None:
    case = tmp_path / "cases" / "tr2"
    case.mkdir(parents=True)
    (case / "tr.in").write_text(
        "go atlas\nsolve vdrain=1 tfinal=1e-6 dt=1e-9\n", encoding="latin-1"
    )
    (case / "tr.log").write_bytes((fixtures / FIXTURE).read_bytes())

    collected = collect_results(case, deck_path=case / "tr.in")

    assert collected.curves is not None
    png = next(item for item in collected.pngs if item["kind"] == "curves")
    assert png["x_code"] == 61
    assert png["y_codes"] == [20]
    assert Path(png["path"]).is_file()


def test_multi_p_still_rejected(tmp_path: Path) -> None:
    path = tmp_path / "multi.log"
    path.write_text(
        "v ATLAS\n"
        "p 2 61 20\n"
        "d 0.0 1.0\n"
        "p 2 61 21\n"
        "d 1.0 2.0\n",
        encoding="latin-1",
    )
    with pytest.raises(FormatError, match="多条 p"):
        read_curves(path)


# ---------------------------------------------------------------- 数学原语


def test_rc_step_hand_values() -> None:
    """RC 阶跃 1-exp(-t/τ)，τ=1：10→90% = ln9，2% 调节 = ln50。"""
    time = np.linspace(0.0, 10.0, 10001)
    values = 1.0 - np.exp(-time)

    steady = transient.steady_value(time, values)
    assert steady["value"] == pytest.approx(1.0, abs=1e-3)
    assert "最后 10%" in steady["definition"]

    rise = transient.rise_time(time, values)
    assert rise["value"] == pytest.approx(np.log(9.0), abs=1e-3)
    assert "10%→90%" in rise["definition"]

    settle = transient.settling_time(time, values, tolerance=0.02, steady=1.0)
    assert settle["value"] == pytest.approx(np.log(50.0), abs=2e-3)

    assert transient.overshoot(time, values)["value"] == pytest.approx(0.0, abs=1e-3)


def test_rc_decay_fall_time() -> None:
    time = np.linspace(0.0, 10.0, 10001)
    values = np.exp(-time)
    fall = transient.fall_time(time, values)
    assert fall["value"] == pytest.approx(np.log(9.0), abs=1e-3)
    assert "90%→10%" in fall["definition"]


def test_overshoot_and_settling_on_synthetic_samples() -> None:
    time = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    values = np.array([0.0, 1.2, 1.0, 1.0, 1.0])
    over = transient.overshoot(time, values, steady=1.0)
    assert over["value"] == pytest.approx(0.2)

    ring = np.array([0.0, 1.1, 1.01, 1.0, 1.0])
    settle = transient.settling_time(time, ring, tolerance=0.02, steady=1.0)
    # 1.1 越界一次；1.01 在 ±0.02 内 → 从 t=2 起保持在带内
    assert settle["value"] == pytest.approx(2.0)


def test_metrics_require_two_points() -> None:
    with pytest.raises(ValueError, match="2 个点"):
        transient.steady_value([0.0], [1.0])
