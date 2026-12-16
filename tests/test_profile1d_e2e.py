"""1D（Coord1D）端到端：implant/diffuse 的真实产物。

对照物全部来自官方示例自带文件：
- ``aniiex04``：40 keV / 1e13 boron 注入，官方 ``aniiex04_1.dat`` 是
  ``extract curve(depth, impurity="Boron")`` 的剖面（101 点）——
  用来验证解析 + 深度轴 + 场量列，也验证剂量守恒（1e13 cm^-2）。
- ``andfex09``：砷注入 + 两步扩散，产物含 71/72/153 等场量，
  用来验证"全零 72 不会让默认剖面画成零线"这一类真实结构。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_deck
from silvaco_mcp.metrics.profile1d import dose_integral, peak, surface_concentration
from silvaco_mcp.structure import read_structure

from helpers import require_example

pytestmark = pytest.mark.silvaco

ANII_DOSE = 1.0e13
ANDF_DOSE = 3.0e15


def _settings(tmp_path: Path, install_root: Path) -> Settings:
    return Settings(
        install_root=install_root,
        workspace_root=tmp_path / "cases",
        job_timeout_s=1800.0,
    )


def _anii_example(examples_root: Path) -> tuple[Path, Path]:
    deck = require_example(
        examples_root, "4.2.0.R", "athena_implant/aniiex04/aniiex04.in"
    )
    dat = deck.with_name("aniiex04_1.dat")
    if not dat.is_file():
        pytest.skip(f"示例目录缺少官方对照 {dat}")
    return deck, dat


def _andf_example(examples_root: Path) -> Path:
    return require_example(
        examples_root, "4.2.2.R", "athena_diffusion/andfex09/andfex09.in"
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


def _read_dat_profile(path: Path) -> np.ndarray:
    """官方 .dat：标题 / 列数行数 / 列名 / 数值行。只取两列数值行。"""
    rows: list[tuple[float, float]] = []
    for line in path.read_text(encoding="latin-1").splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            rows.append((float(parts[0]), float(parts[1])))
        except ValueError:
            continue
    return np.array(rows, dtype=float)


def test_aniiex04_profile_matches_official_dat(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    anii_deck, anii_dat = _anii_example(examples_root)
    settings = _settings(tmp_path, install_root)
    case_dir = _run(settings, anii_deck, "aniiex04")

    structure = read_structure(case_dir / "aniiex04_1.str")
    assert structure.dimension == 1
    assert structure.triangle_count == 0

    reference = _read_dat_profile(anii_dat)
    assert reference.shape == (101, 2), reference.shape
    # 官方 .dat 的 Boron 列 = code 5（Q 记录自述 "Boron"）
    depth, values = structure.depth, structure.field(5)
    ours = np.interp(reference[:, 0], depth, values)
    scale = float(reference[:, 1].max())
    mask = reference[:, 1] > scale * 1e-6
    relative = np.abs(ours[mask] - reference[mask, 1]) / reference[mask, 1]
    assert float(relative.max()) < 1e-2, (
        f"剖面最大相对偏差 {relative.max():.2%}，"
        f"中位数 {np.median(relative):.2%}"
    )

    dose = dose_integral(structure, 5)["dose_cm2"]
    assert dose == pytest.approx(ANII_DOSE, rel=0.05), (
        f"剂量积分 {dose:.3e} vs 声明 {ANII_DOSE:.0e}"
    )
    assert 0.1 <= peak(structure, 5)["depth"] <= 1.0
    assert surface_concentration(structure, 5) > 0

    # 结果出口：1D 结构出深度剖面而不是材料图/云图
    read = read_results(case="aniiex04", structure="aniiex04_1.str",
                        settings=settings)
    assert read["ok"], read
    assert read["structure"]["dimension"] == 1
    assert read["structure"]["depth_range"] == pytest.approx([0.0, 1.0])
    kinds = {png["kind"] for png in read["pngs"]}
    assert kinds == {"profile"}, read["pngs"]
    profile = read["pngs"][0]
    assert Path(profile["path"]).is_file()
    assert profile["code"] in {5, 151, 72}


def test_andfex09_diffusion_profile_smoke(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    andf_deck = _andf_example(examples_root)
    settings = _settings(tmp_path, install_root)
    case_dir = _run(settings, andf_deck, "andfex09")

    structure = read_structure(case_dir / "andfex09_1.str")
    assert structure.dimension == 1
    assert structure.code_labels.get(2) == "Arsenic"
    assert structure.code_labels.get(72) == "Acceptor Conc"
    # 本 deck 的 72 是全零；默认剖面必须避开它（否则对数轴出不了图）
    assert float(np.max(structure.field(72))) == 0.0

    dose = dose_integral(structure, 2)["dose_cm2"]
    assert dose == pytest.approx(ANDF_DOSE, rel=0.10)

    read = read_results(case="andfex09", structure="andfex09_1.str",
                        settings=settings)
    assert read["ok"], read
    assert any(png["kind"] == "profile" for png in read["pngs"]), read["notes"]
    default = [png for png in read["pngs"] if png["kind"] == "profile"][0]
    assert default["code"] != 72
