"""瞬态端到端：optoex03（官方示例，4.4 s）与同目录官方 log 对照。

锚：示例目录自带 ``optoex03.log``（ATLAS 5.28.1.R / 5.22.1.R 系列的发行版）；
本机 5.30.0.R。实测 18 码 × 14 点最大相对差 4e-11，测试容差 1e-5。
同版本重跑：数值逐点相同，文件只有创建时间戳行不同。

备选的 ganfetex09 也实测跑通（451 s，198 点 / 10 码），但测试时长过高；
这里用 optoex03 作为主锚，ganfetex09 的实测数字记在 FORMAT §2.8。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_deck
from silvaco_mcp.exec.results import default_xy
from silvaco_mcp.log import read_curves

pytestmark = pytest.mark.silvaco

EXAMPLES = Path(r"C:\sedatools\examples\deckbuild\4.2.0.R")
DECK = EXAMPLES / "optoelectronics" / "optoex03" / "optoex03.in"
OFFICIAL = DECK.with_name("optoex03.log")

MOS2_TR = EXAMPLES / "mos2" / "mos2ex01" / "mos2ex01_t_tr.log"
MOS2_DC = EXAMPLES / "mos2" / "mos2ex02" / "mos2ex02_0_01s.log"
MOS2_DECK = EXAMPLES / "mos2" / "mos2ex02" / "mos2ex02.in"
BJT_TR = EXAMPLES / "bjt" / "bjtex09" / "bjtex09_tr.log"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        install_root=Path(r"C:\sedatools"),
        workspace_root=tmp_path / "cases",
        job_timeout_s=900.0,
    )


def _run(settings: Settings, deck: Path, case: str) -> Path:
    if not deck.is_file():
        pytest.skip(f"本机没有官方示例 {deck}")
    submitted = run_deck(
        deck_path=str(deck), case=case, settings=settings,
        wait=True, wait_timeout_s=900.0,
    )
    if not submitted.get("ok") and "启动器" in (submitted.get("error") or ""):
        pytest.skip("本机无法运行 Silvaco")
    assert submitted["ok"], submitted
    job = submitted.get("wait") or submitted["job"]
    assert job["state"] == "done", job
    return settings.case_dir(case)


def test_optoex03_transient_end_to_end(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    case_dir = _run(settings, DECK, "tr-opto")

    curves = read_curves(
        case_dir / "optoex03.log", deck_text=DECK.read_text(encoding="latin-1")
    )
    assert curves.analysis == "transient"
    assert curves.points == 14
    assert curves.codes[0] == 61
    assert curves.skipped_rows == 0

    # 跨版本逐点对照（同码表、同点数）
    reference = read_curves(OFFICIAL)
    assert reference.codes == curves.codes
    for code in curves.codes:
        expected = reference.signal(code).values
        scale = max(float(np.max(np.abs(expected))), 1e-300)
        deviation = float(np.max(np.abs(curves.signal(code).values - expected))) / scale
        assert deviation < 1e-5, f"码 {code} 跨版本相对差 {deviation:.2e}"

    # 稳态末值（瞬态跨版本可比的锚）
    assert curves.signal(20).values[-1] == pytest.approx(
        reference.signal(20).values[-1], rel=1e-8
    )

    # 默认出图：时间轴 61 + 电流
    assert default_xy(curves) == (61, (20, 21))
    read = read_results(case="tr-opto", settings=settings)
    assert read["ok"], read
    assert read["curves"]["analysis"] == "transient"
    png = next(item for item in read["pngs"] if item["kind"] == "curves")
    assert png["x_code"] == 61
    assert png["y_codes"] == [20, 21]


def test_optoex03_rerun_numerically_identical(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    first = _run(settings, DECK, "tr-run1")
    second = _run(settings, DECK, "tr-run2")

    a = read_curves(first / "optoex03.log")
    b = read_curves(second / "optoex03.log")
    assert a.codes == b.codes
    for code in a.codes:
        np.testing.assert_array_equal(a.signal(code).values, b.signal(code).values)

    lines_a = (first / "optoex03.log").read_text(encoding="latin-1").splitlines()
    lines_b = (second / "optoex03.log").read_text(encoding="latin-1").splitlines()
    differing = [
        (left, right)
        for left, right in zip(lines_a, lines_b)
        if left != right
    ]
    assert len(differing) == 1
    assert differing[0][0].startswith("# This file was created by ATLAS version")


def test_shipped_transient_and_dc_logs() -> None:
    """官方自带日志：瞬态有 61；同目录无 61 的是 DC 段。"""
    for path, points, codes in (
        (MOS2_TR, 235, 15),
        (BJT_TR, 124, 27),
    ):
        if not path.is_file():
            pytest.skip(f"本机没有官方日志 {path}")
        curve_set = read_curves(path)
        assert curve_set.analysis == "transient", path.name
        assert curve_set.points == points, path.name
        assert len(curve_set.codes) == codes, path.name

    if not MOS2_DC.is_file():
        pytest.skip(f"本机没有官方日志 {MOS2_DC}")
    dc = read_curves(
        MOS2_DC, deck_text=MOS2_DECK.read_text(encoding="latin-1")
    )
    assert dc.analysis == "dc"
    assert dc.suspected_transient
    assert 61 not in dc.codes
    assert any("没有码 61" in note for note in dc.diagnostics)
