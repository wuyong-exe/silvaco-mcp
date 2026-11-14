"""面向工具层的编排函数。

MCP 工具与 CLI 都调用这里，保持"工具薄、模块厚"。
每个函数返回可直接 JSON 序列化的 dict，错误也走返回值而不是异常，
方便 agent 直接读到原因。
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from ..config import Settings, load_settings
from .check import SUPPORTED_SIMULATORS, check_deck, first_go_target, go_targets
from .detect import detect_silvaco, read_resources, resolve_concurrency
from .jobs import JobRecord, JobRegistry
from .record import RecordStore, refresh_artifacts, sha256_of
from .results import collect_results, compute_values, summarize
from .runner import JobRunner, recover
from .workspace import prepare_case, slugify

_RUNNERS: dict[tuple[str, int], JobRunner] = {}
_RUNNER_LOCK = threading.Lock()

_TERMINAL = {"done", "failed", "cancelled"}


def _runner(settings: Settings, resources=None) -> tuple[JobRunner, str]:
    """按 §7.4 解析并发数：显式配置优先，否则自动建议并封顶 2。"""
    if resources is None:
        resources = read_resources()
    value, reason = resolve_concurrency(settings.max_concurrency, resources)
    key = (str(settings.workspace_root), value)
    with _RUNNER_LOCK:
        runner = _RUNNERS.get(key)
        if runner is None:
            registry = JobRegistry(settings)
            recover(registry)
            runner = JobRunner(registry, value, max_retries=settings.max_retries)
            _RUNNERS[key] = runner
        return runner, reason


def run_deck(
    *,
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
    mode: str = "full",
    timeout_s: float | None = None,
    strict: bool = False,
    force: bool = False,
    wait: bool = False,
    wait_timeout_s: float = 600.0,
    settings: Settings | None = None,
) -> dict:
    """把 deck 提交到案例工作区并异步执行。

    ``mode`` 只是标签（probe/full），**不会改写 deck**：粗网格探针版本应由
    调用方自己提供。

    多求解器 deck（``go athena`` 后又 ``go atlas``）默认拒绝：启动器一次只能
    运行一个工具，实测 Athena 会把 Atlas 段落的语句报为非法命令。``force=True``
    可跳过这条保护。
    """
    settings = settings or load_settings()

    if (deck_path is None) == (deck_text is None):
        return {"ok": False, "error": "deck_path 与 deck_text 必须且只能提供其一"}
    if mode not in {"probe", "full"}:
        return {"ok": False, "error": f"mode 只能是 probe 或 full，收到 {mode!r}"}

    source: Path | None = None
    if deck_path is not None:
        source = Path(deck_path).expanduser()
        if not source.is_file():
            return {"ok": False, "error": f"deck 不存在: {source}"}
        text = source.read_text(encoding="latin-1", errors="replace")
        deck_name = source.name
    else:
        text = deck_text or ""
        deck_name = None

    simulator = first_go_target(text)
    if simulator not in SUPPORTED_SIMULATORS:
        return {
            "ok": False,
            "error": f"不支持的求解器 {simulator!r}；仅支持 "
                     f"{', '.join(sorted(SUPPORTED_SIMULATORS))}",
            "supported": sorted(SUPPORTED_SIMULATORS),
        }

    targets = sorted(set(go_targets(text)))
    if len(targets) > 1 and not force:
        return {
            "ok": False,
            "error": f"deck 在多个求解器之间切换 {targets}；启动器一次只能运行一个工具",
            "hint": "把 deck 拆成单求解器的两段分别运行，或以 force=True 强制尝试",
            "simulators": targets,
        }

    install = detect_silvaco(settings, probe_banner=False)
    if install.launcher is None:
        return {
            "ok": False,
            "error": "未找到 Silvaco 启动器；请设置 SILVACO_HOME",
            "issues": list(install.issues),
        }

    case_name = slugify(case or (Path(deck_name).stem if deck_name else "case"))
    workspace = prepare_case(settings, case_name)
    deck_file = workspace.root / (deck_name or f"{case_name}.in")
    if source is None:
        deck_file.write_text(text, encoding="latin-1", errors="replace")
    elif source.resolve() != deck_file.resolve():
        deck_file.write_bytes(source.read_bytes())

    report = check_deck(deck_file)
    if strict and not report.ok:
        return {
            "ok": False,
            "error": "静态检查未通过，未提交运行",
            "check": report.as_dict(),
        }

    registry = JobRegistry(settings)
    record = registry.create(
        case=case_name,
        simulator=simulator,
        deck=deck_file,
        mode=mode,
        timeout_s=float(timeout_s) if timeout_s else settings.job_timeout_s,
        cwd=workspace.root,
    )
    store = RecordStore(settings.workspace_root)
    experiment = store.create(
        case=case_name,
        job_id=record.job_id,
        deck_path=deck_file,
        simulator_app=simulator,
    )
    runner, concurrency_reason = _runner(settings, install.resources)
    runner.submit(record, [str(install.launcher), simulator, deck_file.name])
    payload = {
        "ok": True,
        "job": record.as_dict(),
        "simulator": simulator,
        "case": case_name,
        "check": report.as_dict(),
        "record": experiment.as_dict(),
        "concurrency": {"effective": runner.max_concurrency, "reason": concurrency_reason},
    }
    if wait:
        payload["wait"] = _wait_for(registry, record, wait_timeout_s)
        # wait 结束后刷新 job 快照，避免调用方读到提交时的旧状态
        if payload["wait"].get("state") in _TERMINAL:
            payload["job"] = payload["wait"]
    return payload


def _wait_for(registry: JobRegistry, record: JobRecord, wait_timeout_s: float) -> dict:
    deadline = time.time() + max(1.0, wait_timeout_s)
    while time.time() < deadline:
        current = registry.get(record.job_id, record.case)
        if current is not None and current.state in _TERMINAL:
            return current.as_dict()
        time.sleep(0.2)
    current = registry.get(record.job_id, record.case) or record
    return {**current.as_dict(), "note": "等待超时，作业仍在进行"}


def get_job_status(
    *,
    job_id: str | None = None,
    case: str | None = None,
    tail_lines: int = 40,
    settings: Settings | None = None,
) -> dict:
    settings = settings or load_settings()
    registry = JobRegistry(settings)

    if job_id is None:
        records = registry.list(limit=20)
        if case:
            slug = slugify(case)
            records = [r for r in records if r.case == slug]
        return {"ok": True, "jobs": [r.as_dict() for r in records]}

    record = registry.get(job_id, slugify(case) if case else None)
    if record is None:
        return {"ok": False, "error": f"未找到作业 {job_id}"}
    runner, concurrency_reason = _runner(settings)
    status = runner.status(record, tail_lines=tail_lines)
    status["concurrency"] = {"effective": runner.max_concurrency,
                             "reason": concurrency_reason}
    return {"ok": True, **status}


def cancel_job(
    *,
    job_id: str,
    case: str | None = None,
    settings: Settings | None = None,
) -> dict:
    settings = settings or load_settings()
    registry = JobRegistry(settings)
    record = registry.get(job_id, slugify(case) if case else None)
    if record is None:
        return {"ok": False, "error": f"未找到作业 {job_id}"}
    ok, message = _runner(settings)[0].cancel(record)
    current = registry.get(record.job_id, record.case) or record
    return {"ok": ok, "message": message, "job": current.as_dict()}


def read_results(
    *,
    job_id: str | None = None,
    case: str | None = None,
    x_code: int | None = None,
    y_codes: list[int] | None = None,
    field_code: int | None = None,
    render: bool = True,
    settings: Settings | None = None,
) -> dict:
    settings = settings or load_settings()
    registry = JobRegistry(settings)

    record: JobRecord | None = None
    if job_id is not None:
        record = registry.get(job_id, slugify(case) if case else None)
        if record is None:
            return {"ok": False, "error": f"未找到作业 {job_id}"}
    elif case is not None:
        # 按案例取最新作业——"读该案例的最新结果"是常态入口
        slug = slugify(case)
        candidates = [r for r in registry.list(limit=50) if r.case == slug]
        record = candidates[0] if candidates else None
        if record is None:
            return {"ok": False, "error": f"案例 {case} 下没有任何作业"}
    else:
        return {"ok": False, "error": "需要 job_id 或 case 之一"}

    if record is not None:
        case_dir = Path(record.cwd)
        deck_path = Path(record.deck)
        stdout_path = Path(record.stdout_path)
        case_name = record.case
        job_state = record.state
        job_payload = record.as_dict()
    else:
        case_name = slugify(case or "")
        case_dir = settings.case_dir(case_name)
        if not case_dir.is_dir():
            return {"ok": False, "error": f"案例目录不存在: {case_dir}"}
        deck_path = _newest(case_dir, "*.in")
        stdout_path = _newest(case_dir / "logs", "*.out")
        job_state = None
        job_payload = None

    collected = collect_results(
        case_dir,
        deck_path=deck_path,
        stdout_path=stdout_path,
        x_code=x_code,
        y_codes=tuple(y_codes) if y_codes else None,
        field_code=field_code,
        render=render,
    )

    # 证据链：确保记录存在 → 运行配方 → 回填产物 hash → 反篡改复验 → 落盘
    store = RecordStore(settings.workspace_root)
    if record is not None:
        experiment = store.ensure_for_job(
            case=record.case,
            job_id=record.job_id,
            deck_path=Path(record.deck),
            simulator_app=record.simulator,
        )
    else:
        experiment = store.create(
            case=case_name,
            job_id="no-job",
            deck_path=deck_path or (case_dir / "unknown.in"),
            simulator_app="unknown",
        )
    deck_text = None
    deck_file = Path(experiment.deck.file)
    if deck_file.is_file():
        deck_text = deck_file.read_text(encoding="latin-1", errors="replace")
    envelopes = compute_values(
        collected.curves,
        collected.structure,
        deck_text=deck_text,
        deck_path=str(deck_file) if deck_file.is_file() else None,
        curve_sha256=sha256_of(collected.curves.source) if collected.curves else None,
        structure_sha256=(sha256_of(collected.structure.source)
                          if collected.structure else None),
        deck_sha256=sha256_of(deck_file),
    )
    for envelope in envelopes:
        experiment.upsert_value(envelope)
    refresh_artifacts(experiment, case_dir)
    store.revalidate(experiment, case_dir)
    store.save(experiment)

    payload = {
        "ok": True,
        "case": case_name,
        "job_state": job_state,
        "job": job_payload,
        "record": {
            "record_id": experiment.record_id,
            "deck": experiment.deck.__dict__,
            "artifacts": [a.__dict__ for a in experiment.artifacts],
        },
        "values": [v.as_dict() for v in experiment.values],
    }
    payload.update(summarize(collected, case_dir))
    return payload


def _newest(directory: Path, pattern: str) -> Path | None:
    if not directory.is_dir():
        return None
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None
