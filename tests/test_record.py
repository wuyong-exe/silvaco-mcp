from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.errors import ContractError
from silvaco_mcp.exec.record import (
    ExperimentRecord,
    InputRef,
    RecordStore,
    ValueEnvelope,
    build_agent_value,
    refresh_artifacts,
    sha256_of,
)

from helpers import write_sample


def _settings(tmp_path: Path) -> Settings:
    return Settings(install_root=None, workspace_root=tmp_path / "cases")


def _record(tmp_path: Path) -> tuple[ExperimentRecord, RecordStore, Path]:
    settings = _settings(tmp_path)
    deck = write_sample(tmp_path, "deck.in", "go atlas\nsolve init\nquit\n")
    store = RecordStore(settings.workspace_root)
    record = store.create(
        case="demo", job_id="job123", deck_path=deck, simulator_app="atlas"
    )
    return record, store, deck


def test_record_roundtrip(tmp_path: Path) -> None:
    record, store, deck = _record(tmp_path)
    assert record.deck.sha256 == sha256_of(deck)
    loaded = store.get(record.case, record.record_id)
    assert loaded is not None
    assert loaded.deck.sha256 == record.deck.sha256
    assert loaded.job_id == "job123"


def test_record_ensure_for_job_idempotent(tmp_path: Path) -> None:
    record, store, deck = _record(tmp_path)
    again = store.ensure_for_job(
        case=record.case, job_id=record.job_id,
        deck_path=deck, simulator_app="atlas",
    )
    assert again.record_id == record.record_id


def test_probe_of_roundtrip_two_forms(tmp_path: Path) -> None:
    """探针关联全量：全量 job_id 或（全量未跑时）全量 deck sha256。"""
    settings = _settings(tmp_path)
    deck = write_sample(tmp_path, "full.in", "go atlas\nsolve init\nquit\n")
    store = RecordStore(settings.workspace_root)
    full = store.create(
        case="demo", job_id="full-job-1", deck_path=deck, simulator_app="atlas"
    )
    by_job = store.create(
        case="demo", job_id="probe-job-1", deck_path=deck, simulator_app="atlas",
        probe_of=full.job_id,
    )
    by_sha = store.create(
        case="demo", job_id="probe-job-2", deck_path=deck, simulator_app="atlas",
        probe_of=sha256_of(deck),
    )
    assert by_job.as_dict()["probe_of"] == "full-job-1"
    loaded_job = store.get("demo", by_job.record_id)
    loaded_sha = store.get("demo", by_sha.record_id)
    assert loaded_job is not None and loaded_job.probe_of == "full-job-1"
    assert loaded_sha is not None and loaded_sha.probe_of == sha256_of(deck)


def test_ensure_for_job_passes_probe_of(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    deck = write_sample(tmp_path, "probe.in", "go atlas\nsolve init\nquit\n")
    store = RecordStore(settings.workspace_root)
    created = store.ensure_for_job(
        case="demo", job_id="probe-job", deck_path=deck,
        simulator_app="atlas", probe_of="full-job-9",
    )
    assert created.probe_of == "full-job-9"
    # 已有记录再次 ensure 不带 probe_of：保留原值
    again = store.ensure_for_job(
        case="demo", job_id="probe-job", deck_path=deck, simulator_app="atlas",
    )
    assert again.probe_of == "full-job-9"
    # 显式传入新值：更新并落盘
    updated = store.ensure_for_job(
        case="demo", job_id="probe-job", deck_path=deck, simulator_app="atlas",
        probe_of="full-job-10",
    )
    assert updated.probe_of == "full-job-10"
    loaded = store.get("demo", created.record_id)
    assert loaded is not None and loaded.probe_of == "full-job-10"


def test_legacy_record_without_probe_of_loads(tmp_path: Path) -> None:
    """向后兼容：旧 record-*.json 没有 probe_of 字段时按 None 加载。"""
    record, store, _ = _record(tmp_path)
    data = record.as_dict()
    data.pop("probe_of")
    legacy = ExperimentRecord.from_dict(data)
    assert legacy.probe_of is None

    path = store.path_for(record.case, record.record_id)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.pop("probe_of")
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    from_disk = store.get(record.case, record.record_id)
    assert from_disk is not None and from_disk.probe_of is None


def test_upsert_replaces_same_name(tmp_path: Path) -> None:
    record, _, _ = _record(tmp_path)
    envelope = ValueEnvelope(name="x", value=1.0, source="statistic")
    record.upsert_value(envelope)
    envelope2 = ValueEnvelope(name="x", value=2.0, source="statistic")
    record.upsert_value(envelope2)
    assert len(record.values) == 1
    assert record.values[0].value == 2.0


def test_envelope_contract_violations() -> None:
    with pytest.raises(Exception, match="source"):
        ValueEnvelope(name="a", value=1.0, source="magic").validate()
    with pytest.raises(Exception, match="recipe"):
        ValueEnvelope(name="a", value=1.0, source="derived").validate()
    with pytest.raises(Exception, match="inputs"):
        ValueEnvelope(name="a", value=1.0, source="derived",
                      recipe="x@1", verification="analytic-pass").validate()
    # 合法情形
    ValueEnvelope(
        name="a", value=1.0, source="derived", recipe="x@1",
        inputs=[InputRef(file="f", sha256="ab")],
        verification="analytic-pass",
    ).validate()


def test_revalidate_detects_tampering(tmp_path: Path) -> None:
    record, store, deck = _record(tmp_path)
    data_file = write_sample(tmp_path, "data.log", "v ATLAS\np 2 2 20\n")
    envelope = ValueEnvelope(
        name="n", value=1.02, source="derived", recipe="diode.ideality@1",
        inputs=[InputRef(file=str(data_file), sha256=sha256_of(data_file))],
        verification="analytic-pass",
    )
    record.upsert_value(envelope)
    store.save(record)

    # 未篡改：复验通过
    assert store.revalidate(record, tmp_path) == []

    # 篡改一个字节 → 信封必须失效
    data_file.write_text("v ATLAS\np 2 2 21\n", encoding="latin-1")
    invalidated = store.revalidate(record, tmp_path)
    assert invalidated == ["n"]
    assert record.values[0].verification == "failed"
    assert "不一致" in (record.values[0].note or "")

    saved = store.get(record.case, record.record_id)
    assert saved is not None
    assert saved.values[0].verification == "failed"


def test_refresh_artifacts_skips_logs_and_results(tmp_path: Path) -> None:
    record, store, _ = _record(tmp_path)
    case_dir = tmp_path / "cases" / "demo"
    (case_dir / "logs").mkdir(parents=True)
    (case_dir / "results").mkdir()
    (case_dir / "out.str").write_text("data", encoding="latin-1")
    (case_dir / "logs" / "job.out").write_text("log", encoding="latin-1")
    (case_dir / "results" / "m.png").write_bytes(b"\x89PNG")
    refresh_artifacts(record, case_dir)
    names = [a.path for a in record.artifacts]
    assert names == ["out.str"]
    assert record.artifacts[0].sha256 == sha256_of(case_dir / "out.str")


def test_record_json_is_contract_pure(tmp_path: Path) -> None:
    record, store, _ = _record(tmp_path)
    envelope = ValueEnvelope(
        name="n", value=1.0, source="derived", recipe="diode.ideality@1",
        inputs=[InputRef(file="f", sha256="ab", signal=2)],
        verification="unverified", residuals={"r2": 0.998},
    )
    record.upsert_value(envelope)
    store.save(record)
    raw = json.loads((store.path_for("demo", record.record_id)).read_text(encoding="utf-8"))
    assert raw["values"][0]["inputs"][0]["signal"] == 2
    assert raw["values"][0]["verification"] == "unverified"


def test_nan_value_is_null_on_disk_and_nan_in_memory(tmp_path: Path) -> None:
    """NaN 不是合法 JSON：落盘取 null，语义由 verification 承载。

    配方不适用时（如刻蚀 deck 跑氧化配方）数值无意义，但 Python 的
    ``json`` 默认会写出 ``NaN``，让 JS / jq 等严格解析器直接报错。
    """
    record, store, _ = _record(tmp_path)
    record.upsert_value(ValueEnvelope(
        name="field_oxide_expected", value=float("nan"), source="derived",
        recipe="proc.deal-grove@1", verification="failed",
        residuals={"r2": float("nan")},
    ))
    store.save(record)

    text = store.path_for("demo", record.record_id).read_text(encoding="utf-8")
    assert "NaN" not in text and "Infinity" not in text

    def _reject(token: str) -> None:   # 严格解析器的行为（JS JSON.parse / jq）
        raise ValueError(f"非法 JSON 常量: {token}")

    raw = json.loads(text, parse_constant=_reject)
    assert raw["values"][0]["value"] is None
    assert raw["values"][0]["residuals"]["r2"] is None
    assert raw["values"][0]["verification"] == "failed"

    loaded = store.get("demo", record.record_id)
    assert loaded is not None
    assert math.isnan(loaded.values[0].value)
    assert math.isnan(loaded.values[0].residuals["r2"])


def test_create_records_simulator_version(tmp_path: Path) -> None:
    """可复现性判定需要版本：同 deck + 同版本才期望同产物 hash。"""
    settings = _settings(tmp_path)
    deck = write_sample(tmp_path, "deck.in", "go athena\nquit\n")
    store = RecordStore(settings.workspace_root)
    record = store.create(
        case="demo", job_id="jobV", deck_path=deck,
        simulator_app="athena", simulator_version="5.21.2.R",
    )
    loaded = store.get("demo", record.record_id)
    assert loaded is not None
    assert loaded.simulator.app == "athena"
    assert loaded.simulator.version == "5.21.2.R"


def test_agent_value_pins_input_hashes(tmp_path: Path) -> None:
    """自算值的出处由我们钉住：没给 hash 就补算，给了就必须对。"""
    artifact = write_sample(tmp_path, "post.str", "geometry")
    envelope = build_agent_value(tmp_path, {
        "name": "H_field", "value": 0.5044, "unit": "um",
        "source": "derived", "recipe": "cmp.field-height@1",
        "inputs": ["post.str"], "params": {"samples": 1201},
    })
    assert envelope.verification == "unverified"
    assert envelope.inputs[0].sha256 == sha256_of(artifact)
    assert envelope.inputs[0].file == "post.str", "应存相对案例目录的路径"


def test_agent_value_rejects_claimed_pass(tmp_path: Path) -> None:
    """契约不能自证：agent 不许给自己声明"通过"。"""
    with pytest.raises(ContractError, match="unverified"):
        build_agent_value(tmp_path, {
            "name": "x", "value": 1.0, "source": "statistic",
            "verification": "self-consistency-pass",
        })


def test_agent_value_rejects_bad_numbers_and_hashes(tmp_path: Path) -> None:
    write_sample(tmp_path, "post.str", "geometry")
    with pytest.raises(ContractError, match="有限数"):
        build_agent_value(tmp_path, {"name": "x", "value": float("nan"),
                                     "source": "statistic"})
    with pytest.raises(ContractError, match="sha256"):
        build_agent_value(tmp_path, {
            "name": "x", "value": 1.0, "source": "statistic",
            "inputs": [{"file": "post.str", "sha256": "0" * 64}],
        })
    with pytest.raises(ContractError, match="不存在"):
        build_agent_value(tmp_path, {
            "name": "x", "value": 1.0, "source": "statistic",
            "inputs": ["nope.str"],
        })


def test_agent_value_requires_recipe_for_derived(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="recipe"):
        build_agent_value(tmp_path, {"name": "x", "value": 1.0})


def test_agent_value_input_path_survives_workspace_move(tmp_path: Path) -> None:
    """信封存相对路径：整个案例目录搬走后复验仍应通过（盲测核查发现）。"""
    old = tmp_path / "case_old"
    old.mkdir()
    (old / "post.str").write_text("geometry", encoding="latin-1")
    envelope = build_agent_value(old, {
        "name": "x", "value": 1.0, "source": "statistic",
        "inputs": ["post.str"],
    })

    moved = tmp_path / "case_new"
    old.rename(moved)

    store = RecordStore(tmp_path / "workspace")
    deck = write_sample(tmp_path, "deck.in", "go athena\nquit\n")
    record = store.create(case="c", job_id="j", deck_path=deck, simulator_app="athena")
    record.upsert_value(envelope)

    assert store.revalidate(record, moved) == []
    assert envelope.verification == "unverified"


def test_revalidate_legacy_absolute_path_falls_back(tmp_path: Path) -> None:
    """旧记录是绝对路径：工作区搬移后按 case_dir/<文件名> 兜底，hash 仍校验。"""
    old = tmp_path / "case_old"
    old.mkdir()
    artifact = old / "post.str"
    artifact.write_text("geometry", encoding="latin-1")
    envelope = ValueEnvelope(
        name="x", value=1.0, source="statistic",
        inputs=[InputRef(file=str(artifact), sha256=sha256_of(artifact))],
    )

    moved = tmp_path / "case_new"
    old.rename(moved)

    store = RecordStore(tmp_path / "workspace")
    deck = write_sample(tmp_path, "deck.in", "go athena\nquit\n")
    record = store.create(case="c", job_id="j", deck_path=deck, simulator_app="athena")
    record.upsert_value(envelope)

    assert store.revalidate(record, moved) == []
    assert envelope.verification == "unverified"
