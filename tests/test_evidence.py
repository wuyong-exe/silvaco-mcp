"""端到端证据链验证：真实 Silvaco 运行 → ExperimentRecord → 配方信封。"""

from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.api import read_results, run_deck
from silvaco_mcp.exec.record import RecordStore, sha256_of

from helpers import require_example

pytestmark = pytest.mark.silvaco


def _settings(tmp_path: Path, install_root: Path) -> Settings:
    return Settings(
        install_root=install_root,
        workspace_root=tmp_path / "cases",
        job_timeout_s=300.0,
    )


def test_diode_end_to_end_evidence_chain(
    tmp_path: Path, examples_root: Path, install_root: Path
) -> None:
    diode = require_example(
        examples_root, "4.2.5.R", "diode/diodeex01/diodeex01.in"
    )
    settings = _settings(tmp_path, install_root)
    submitted = run_deck(deck_path=str(diode), case="e2e-diode",
                         wait=True, settings=settings)
    if not submitted.get("ok"):
        pytest.skip(f"本机无法运行 Silvaco: {submitted.get('error')}")

    assert submitted["job"]["state"] == "done"
    assert submitted["record"]["deck"]["sha256"] == sha256_of(diode)

    read = read_results(case="e2e-diode", settings=settings)
    assert read["ok"]

    names = [v["name"] for v in read["values"]]
    assert "n_ideality" in names, f"缺少理想因子信封: {names}"

    envelope = next(v for v in read["values"] if v["name"] == "n_ideality")
    assert envelope["source"] == "derived"
    assert envelope["recipe"] == "diode.ideality@1"
    assert envelope["verification"] == "analytic-pass"
    # 物理合理区间：低注入扩散二极管的 n 接近 1
    assert 0.8 <= envelope["value"] <= 2.2
    for ref in envelope["inputs"]:
        assert ref["sha256"] and len(ref["sha256"]) == 64

    # 可复现：记录落盘完整，且复验无失效
    store = RecordStore(settings.workspace_root)
    record = store.get_by_job(submitted["job"]["job_id"])
    assert record is not None
    assert record.deck.sha256
    assert record.artifacts
    assert store.revalidate(record, Path(settings.workspace_root) / "e2e-diode") == []


def test_birdbeak_record_with_benchmark(tmp_path: Path, install_root: Path) -> None:
    """鸟嘴案例：如本地已有跑过的 .str，验证记录与基准挂接可用。"""
    repo = Path(__file__).resolve().parents[1]
    if not (repo / "cases" / "birdbeak" / "anoxex01m.str").is_file():
        pytest.skip("本地无鸟嘴 .str")
    settings = Settings(install_root=install_root,
                        workspace_root=repo / "cases")
    read = read_results(case="birdbeak", settings=settings)
    assert read["ok"]
    names = [v["name"] for v in read["values"]]
    assert "si_consumption_ratio" in names
    assert "field_oxide_expected" in names
    ratio = next(v for v in read["values"] if v["name"] == "si_consumption_ratio")
    assert ratio["verification"] == "self-consistency-pass"
