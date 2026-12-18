"""ExperimentRecord：统一实验记录。

设计要点（DESIGN.md §9.2 / §3.7）：

- **结果契约**：任何离开结果层的数值都是 :class:`ValueEnvelope`，携带
  来源、配方版本、输入（文件+sha256）、参数、假设与验证状态；
  ``source="derived"`` 而没有 ``recipe`` 属于构造性错误。
- **可复现与反篡改**：信封记录的每个输入都带 sha256；按记录重算必须
  逐位一致，产物被改动则验证状态自动降级 ``failed``。
- **验证章三类**：自洽（物理常数）/ 解析自证（合成数据恢复已知参数）/
  基准（外部结果，必须登记出处 deck hash）。缺失时诚实标 ``unverified``。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..errors import ContractError

RECORD_PREFIX = "record-"

#: 信封允许的来源
SOURCES = frozenset({"silvaco-extract", "derived", "statistic", "analytic"})

#: 信封允许的验证状态
VERIFICATIONS = frozenset(
    {
        "unverified",
        "self-consistency-pass",
        "analytic-pass",
        "benchmark-pass",
        "failed",
    }
)


def sha256_of(path: Path | str) -> str | None:
    """计算文件 sha256；文件不存在返回 None。"""
    path = Path(path)
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_safe(value: Any) -> Any:
    """把 NaN/Inf 换成 ``None``：Python 能读，却不是合法 JSON。

    配方不适用时的数值无意义，语义由 ``verification`` 承载（``failed``），
    所以落盘取 ``null``，读回时还原为 NaN，内存契约不变。
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


@dataclass
class InputRef:
    """信封输入：文件 + 内容 hash + 信号标识。"""

    file: str
    sha256: str
    signal: int | str | None = None
    note: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ValueEnvelope:
    """结果契约：任何离开结果层的数值。

    ``validate`` 在构造时强制契约（DESIGN.md §9.2）：

    - ``source`` 必须在允许集合内
    - ``source="derived"`` 必须给出 ``recipe``
    - ``verification`` 为任何"通过"状态时必须携带 ``inputs``
    """

    name: str
    value: float
    source: str
    unit: str | None = None
    recipe: str | None = None
    inputs: list[InputRef] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    verification: str = "unverified"
    residuals: dict[str, float] = field(default_factory=dict)
    note: str | None = None

    def validate(self) -> None:
        if self.source not in SOURCES:
            raise ContractError(
                f"{self.name}: source {self.source!r} 不在允许集合 {sorted(SOURCES)}"
            )
        if self.source == "derived" and not self.recipe:
            raise ContractError(f"{self.name}: derived 值必须携带 recipe")
        if self.verification not in VERIFICATIONS:
            raise ContractError(
                f"{self.name}: verification {self.verification!r} 不在允许集合"
            )
        if self.verification in {
            "self-consistency-pass", "analytic-pass", "benchmark-pass"
        } and not self.inputs:
            raise ContractError(
                f"{self.name}: 声明 {self.verification} 但没有 inputs 引用，"
                "验证状态不允许自封"
            )

    def as_dict(self) -> dict:
        data = _json_safe(asdict(self))
        data["inputs"] = [item.as_dict() for item in self.inputs]
        return data


@dataclass
class DeckRef:
    file: str
    sha256: str | None = None


@dataclass
class SimulatorRef:
    app: str
    version: str | None = None


@dataclass
class ArtifactRef:
    path: str
    sha256: str | None = None
    size: int | None = None


@dataclass
class ExperimentRecord:
    """一次实验的完整档案（DESIGN.md §9.2）。"""

    record_id: str
    case: str
    job_id: str
    created_at: float
    deck: DeckRef
    simulator: SimulatorRef
    objective: str | None = None
    artifacts: list[ArtifactRef] = field(default_factory=list)
    values: list[ValueEnvelope] = field(default_factory=list)
    sweep_id: str | None = None
    pipeline_id: str | None = None
    probe_of: str | None = None
    notes: list[str] = field(default_factory=list)

    def add_note(self, text: str) -> None:
        self.notes.append(text)

    def upsert_value(self, envelope: ValueEnvelope) -> None:
        """同名信封覆盖旧的（最新结果优先），其余保留。"""
        envelope.validate()
        for index, existing in enumerate(self.values):
            if existing.name == envelope.name:
                self.values[index] = envelope
                return
        self.values.append(envelope)

    def as_dict(self) -> dict:
        data = asdict(self)
        data["values"] = [item.as_dict() for item in self.values]
        data["artifacts"] = [asdict(item) for item in self.artifacts]
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ExperimentRecord":
        values = data.pop("values", [])
        artifacts = data.pop("artifacts", [])
        deck = data.pop("deck")
        simulator = data.pop("simulator")
        record = cls(**data, deck=DeckRef(**deck), simulator=SimulatorRef(**simulator))
        record.values = [_envelope_from_dict(v) for v in values]
        record.artifacts = [ArtifactRef(**a) for a in artifacts]
        return record


def _envelope_from_dict(data: dict) -> ValueEnvelope:
    inputs = data.pop("inputs", [])
    # 落盘的 null 还原成 NaN：内存里的信封永远是数值，不是 None
    if data.get("value") is None:
        data["value"] = float("nan")
    residuals = data.get("residuals") or {}
    data["residuals"] = {
        key: float("nan") if item is None else item for key, item in residuals.items()
    }
    envelope = ValueEnvelope(**data)
    envelope.inputs = [InputRef(**item) for item in inputs]
    return envelope


def _resolve_input(file: str, case_dir: Path) -> Path:
    """把信封里的输入路径解析成真实文件。

    新记录存**相对案例目录**的路径；旧记录可能是绝对路径。工作区搬移后
    绝对路径失效时退回 ``case_dir/<文件名>``——真伪仍由 sha256 兜底，
    不会把同名但内容不同的文件当成同一份产物。
    """
    path = Path(file)
    if not path.is_absolute():
        return Path(case_dir) / path
    if path.is_file():
        return path
    fallback = Path(case_dir) / path.name
    return fallback if fallback.is_file() else path


def record_id() -> str:
    return uuid.uuid4().hex[:12]


def build_agent_value(case_dir: Path, spec: dict) -> ValueEnvelope:
    """把调用方（agent）自算的值做成信封。

    **策略**：agent 自算值只允许 ``verification="unverified"``。"通过"状态
    保留给能机器复算的内置配方——否则契约会退化成自证，比一份 CSV 更危险
    （CSV 至少没人误以为它被验证过）。这里能做的是把**出处**钉住：输入文件
    存在、sha256 与声明一致、参数与假设完整；文件日后被改动时
    :meth:`RecordStore.revalidate` 会把它降级为 ``failed``。
    """
    if not isinstance(spec, dict):
        raise ContractError("每个值必须是对象")
    name = str(spec.get("name") or "").strip()
    if not name:
        raise ContractError("值缺少 name")
    if "value" not in spec:
        raise ContractError(f"{name}: 缺少 value")
    try:
        value = float(spec["value"])
    except (TypeError, ValueError):
        raise ContractError(f"{name}: value 必须是数值") from None
    if not math.isfinite(value):
        raise ContractError(f"{name}: value 必须是有限数（NaN/Inf 不可入契约）")

    verification = spec.get("verification", "unverified")
    if verification != "unverified":
        raise ContractError(
            f"{name}: agent 自算值只允许 verification=\"unverified\"；"
            "“通过”状态保留给可机器复算的内置配方"
        )

    inputs: list[InputRef] = []
    case_root = Path(case_dir).resolve()
    for item in spec.get("inputs") or []:
        reference = {"file": item} if isinstance(item, str) else dict(item)
        file_name = reference.get("file")
        if not file_name:
            raise ContractError(f"{name}: input 缺少 file")
        path = Path(file_name)
        if not path.is_absolute():
            path = Path(case_dir) / path
        if not path.is_file():
            raise ContractError(f"{name}: 输入文件不存在: {path}")
        actual = sha256_of(path)
        stated = reference.get("sha256")
        if stated and stated != actual:
            raise ContractError(
                f"{name}: 输入 {path.name} 的 sha256 与声明不一致"
                "（文件可能被改过或声明写错）"
            )
        # 存相对案例目录的路径：绝对路径会把证据链绑死在本机工作区，
        # 搬移/归档后整份记录都会因"文件不存在"降级（blind3 核查发现）
        try:
            stored = path.resolve().relative_to(case_root).as_posix()
        except ValueError:
            stored = str(path.resolve())
        inputs.append(InputRef(
            file=stored, sha256=actual,
            signal=reference.get("signal"), note=reference.get("note"),
        ))

    envelope = ValueEnvelope(
        name=name,
        value=value,
        source=str(spec.get("source", "derived")),
        unit=spec.get("unit"),
        recipe=spec.get("recipe"),
        inputs=inputs,
        params=dict(spec.get("params") or {}),
        assumptions=list(spec.get("assumptions") or []),
        verification="unverified",
        residuals={
            str(key): float(item) for key, item in (spec.get("residuals") or {}).items()
        },
        note=spec.get("note"),
    )
    envelope.validate()
    return envelope


class RecordStore:
    """记录的持久化：`cases/<case>/record-<id>.json`，原子写入。"""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = Path(workspace_root)

    def path_for(self, case: str, record_id: str) -> Path:
        return self.workspace_root / case / f"{RECORD_PREFIX}{record_id}.json"

    def create(
        self,
        *,
        case: str,
        job_id: str,
        deck_path: Path,
        simulator_app: str,
        simulator_version: str | None = None,
        objective: str | None = None,
        pipeline_id: str | None = None,
        sweep_id: str | None = None,
        probe_of: str | None = None,
        created_at: float | None = None,
    ) -> ExperimentRecord:
        record = ExperimentRecord(
            record_id=record_id(),
            case=case,
            job_id=job_id,
            created_at=created_at if created_at is not None else time.time(),
            deck=DeckRef(file=str(deck_path), sha256=sha256_of(deck_path)),
            simulator=SimulatorRef(app=simulator_app, version=simulator_version),
            objective=objective,
            pipeline_id=pipeline_id,
            sweep_id=sweep_id,
            probe_of=probe_of,
        )
        self.save(record)
        return record

    def save(self, record: ExperimentRecord) -> None:
        path = self.path_for(record.case, record.record_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 唯一临时名 + 原子替换（并发写同一记录时固定 .tmp 名会碰撞）
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            temporary.write_text(
                # allow_nan=False：证据链要能被 JS/jq 等严格解析器消费，
                # 任何漏网的 NaN 都在这里立刻炸掉，而不是写出非法 JSON
                json.dumps(
                    record.as_dict(), ensure_ascii=False, indent=2, allow_nan=False
                ),
                encoding="utf-8",
            )
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise

    def get(self, case: str, record_id: str) -> ExperimentRecord | None:
        path = self.path_for(case, record_id)
        return self._load(path)

    def get_by_job(self, job_id: str, case: str | None = None) -> ExperimentRecord | None:
        root = self.workspace_root
        if not root.is_dir():
            return None
        if case:
            candidates = sorted((root / case).glob(f"{RECORD_PREFIX}*.json"))
        else:
            candidates = sorted(root.rglob(f"{RECORD_PREFIX}*.json"))
        for path in candidates:
            loaded = self._load(path)
            if loaded is not None and loaded.job_id == job_id:
                return loaded
        return None

    def ensure_for_job(
        self,
        *,
        case: str,
        job_id: str,
        deck_path: Path,
        simulator_app: str,
        simulator_version: str | None = None,
        pipeline_id: str | None = None,
        sweep_id: str | None = None,
        probe_of: str | None = None,
    ) -> ExperimentRecord:
        """按 job 取记录；不存在（旧案例或服务重启丢失）则补建骨架。"""
        record = self.get_by_job(job_id, case)
        if record is not None:
            if probe_of is not None and record.probe_of != probe_of:
                record.probe_of = probe_of
                self.save(record)
            return record
        return self.create(
            case=case, job_id=job_id, deck_path=deck_path,
            simulator_app=simulator_app, simulator_version=simulator_version,
            pipeline_id=pipeline_id, sweep_id=sweep_id, probe_of=probe_of,
        )

    @staticmethod
    def _load(path: Path) -> ExperimentRecord | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        try:
            return ExperimentRecord.from_dict(data)
        except TypeError:
            return None


    def revalidate(self, record: ExperimentRecord, case_dir: Path) -> list[str]:
        """按信封记录的 inputs hash 重新校验产物，不匹配的信封降级 ``failed``。

        这是反篡改断言：任何被复算的输入如果与记录时的快照不一致，
        对应结论自动失效——"复现"与"失效"都是机器断言，不依赖人的自觉。
        返回失效信封的名字列表。
        """
        invalidated: list[str] = []
        for envelope in record.values:
            problems = []
            for ref in envelope.inputs:
                ref_path = _resolve_input(ref.file, case_dir)
                current = sha256_of(ref_path) if ref_path.is_file() else None
                if current is None:
                    problems.append(f"{ref.file}: 文件不存在")
                elif ref.sha256 and current != ref.sha256:
                    problems.append(f"{ref.file}: 内容与记录时不一致（hash 不匹配）")
            if problems:
                envelope.verification = "failed"
                envelope.note = "；".join(problems)
                invalidated.append(envelope.name)
        if invalidated:
            self.save(record)
        return invalidated


def refresh_artifacts(record: ExperimentRecord, case_dir: Path) -> None:
    """把案例目录下当前产物（含 hash）写回记录。

    记录的是"现在盘上有什么"；信封里的 inputs hash 是计算时的快照——
    两者不一致正是反篡改检测的工作原理。
    """
    record.artifacts = []
    for path in sorted(Path(case_dir).rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(case_dir)
        if relative.parts[0] in {"logs", "results"} or path.name.startswith(
            ("job-", "record-")
        ):
            continue
        record.artifacts.append(
            ArtifactRef(
                path=str(relative).replace("\\", "/"),
                sha256=sha256_of(path),
                size=path.stat().st_size,
            )
        )
