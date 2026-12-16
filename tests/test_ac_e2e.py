"""AC 小信号端到端：mesfetex02（官方示例）的 S 参数与跨版本对照。

锚：示例目录自带同名 ``.log``（ATLAS 5.28.1.R）；本机 5.30.0.R。
实测全部 33 码 × 21 频点最大相对差 1e-8，测试容差取 1e-5。
同版本重跑：数值逐点相同（0 差），文件只有创建时间戳行不同。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_deck
from silvaco_mcp.log import read_curves
from silvaco_mcp.metrics import ac

from helpers import require_example

pytestmark = pytest.mark.silvaco


def _settings(tmp_path: Path, install_root: Path) -> Settings:
    return Settings(
        install_root=install_root,
        workspace_root=tmp_path / "cases",
        job_timeout_s=1800.0,
    )


def _deck(examples_root: Path) -> Path:
    return require_example(
        examples_root, "4.2.0.R", "mesfet/mesfetex02/mesfetex02.in"
    )


def _run(settings: Settings, deck: Path, case: str) -> Path:
    if not deck.is_file():
        pytest.skip(f"本机没有官方示例 {deck}")
    submitted = run_deck(
        deck_path=str(deck), case=case, settings=settings,
        wait=True, wait_timeout_s=1800.0,
    )
    if not submitted.get("ok") and "启动器" in (submitted.get("error") or ""):
        pytest.skip("本机无法运行 Silvaco")
    assert submitted["ok"], submitted
    job = submitted.get("wait") or submitted["job"]
    assert job["state"] == "done", job
    return settings.case_dir(case)


def test_mesfetex02_ac_end_to_end(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    deck = _deck(examples_root)
    official = deck.with_name("mesfetex02_ac.log")
    if not official.is_file():
        pytest.skip(f"示例目录缺少官方对照 log: {official}")
    settings = _settings(tmp_path, install_root)
    case_dir = _run(settings, deck, "ac-mesfet")

    curves = read_curves(case_dir / "mesfetex02_ac.log")
    assert curves.analysis == "ac"
    assert curves.frequency_code == 40
    assert curves.points == 21
    assert curves.skipped_rows == 0
    assert curves.unknown_codes == ()
    np.testing.assert_allclose(
        curves.signal(40).values, np.arange(1, 22) * 2e9 - 1e9, rtol=1e-12
    )

    # 跨版本逐点对照：官方 5.28.1.R vs 本机 5.30.0.R
    reference = read_curves(official)
    assert reference.codes == curves.codes
    for code in curves.codes:
        expected = reference.signal(code).values
        scale = max(float(np.max(np.abs(expected))), 1e-300)
        deviation = float(np.max(np.abs(curves.signal(code).values - expected))) / scale
        assert deviation < 1e-5, f"码 {code} 跨版本相对差 {deviation:.2e}"

    # Y→S 自洽：日志的 9 对 Y 参数按宽度/端口组装，应复现 S 码
    y = ac.y_parameters(curves, width_um=100.0)
    two_port = ac.select_ports(y, (2, 1))   # f 记录：source/drain/gate
    calculated = ac.y_to_s(two_port)
    logged = ac.s_parameters(curves)
    order = {"S11": (0, 0), "S12": (0, 1), "S21": (1, 0), "S22": (1, 1)}
    for name, (row, column) in order.items():
        np.testing.assert_allclose(
            calculated[:, row, column], logged[name], rtol=1e-8, atol=1e-10
        )

    # 结果出口：默认频点横轴 + S11/S21 实虚部，横轴对数
    read = read_results(case="ac-mesfet", settings=settings)
    assert read["ok"], read
    assert read["curves"]["analysis"] == "ac"
    curve_png = next(png for png in read["pngs"] if png["kind"] == "curves")
    assert curve_png["x_code"] == 40
    assert set(curve_png["y_codes"]) == {811, 911, 821, 921}
    assert Path(curve_png["path"]).is_file()


def test_mesfetex02_ac_rerun_numerically_identical(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    deck = _deck(examples_root)
    settings = _settings(tmp_path, install_root)
    first = _run(settings, deck, "ac-run1")
    second = _run(settings, deck, "ac-run2")

    a = read_curves(first / "mesfetex02_ac.log")
    b = read_curves(second / "mesfetex02_ac.log")
    assert a.codes == b.codes
    for code in a.codes:
        np.testing.assert_array_equal(a.signal(code).values, b.signal(code).values)

    # 文件不是逐字节相同：只有创建时间戳行不同（实测）
    lines_a = (first / "mesfetex02_ac.log").read_text(encoding="latin-1").splitlines()
    lines_b = (second / "mesfetex02_ac.log").read_text(encoding="latin-1").splitlines()
    differing = [
        (left, right)
        for left, right in zip(lines_a, lines_b)
        if left != right
    ]
    assert len(differing) == 1
    assert differing[0][0].startswith("# This file was created by ATLAS version")
    assert differing[0][1].startswith("# This file was created by ATLAS version")
