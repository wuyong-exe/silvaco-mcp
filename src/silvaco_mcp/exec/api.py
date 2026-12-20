"""面向工具层的编排函数。

MCP 工具与 CLI 都调用这里，保持"工具薄、模块厚"。
每个函数返回可直接 JSON 序列化的 dict，错误也走返回值而不是异常，
方便 agent 直接读到原因。
"""

from __future__ import annotations

import json
import math
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from ..config import Settings, load_settings
from ..errors import ContractError, SilvacoError
from ..metrics import recipes as recipe_mod
from ..metrics.primitives import top_surface_profile
from ..structure import read_structure
from . import pipeline as pipeline_mod
from . import profile as profile_mod
from . import sweep as sweep_mod
from .check import (
    SUPPORTED_SIMULATORS,
    check_deck,
    first_go_target,
    go_targets,
    referenced_inputs,
)
from .detect import detect_silvaco, read_resources, resolve_concurrency
from .jobs import JobRecord, JobRegistry
from .record import (
    InputRef,
    RecordStore,
    build_agent_value,
    refresh_artifacts,
    sha256_of,
)
from .results import collect_results, compute_values, summarize
from .runner import JobRunner, recover, tail_text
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


def _submit_deck(
    *,
    settings: Settings,
    install,
    source: Path | None,
    text: str,
    deck_name: str,
    case: str,
    simulator: str,
    mode: str,
    timeout_s: float,
    strict: bool,
    sweep_id: str | None = None,
    probe_of: str | None = None,
) -> dict:
    """落盘 + 输入装配 + 静态检查 + 建 job/record + 提交。

    ``run_deck`` 与 ``run_sweep`` 共用这一条提交路径，避免两处语义漂移
    （例如一处补了输入装配、另一处漏了）。返回 ``ok=False`` 时不建 job。
    """
    case_name = slugify(case)
    workspace = prepare_case(settings, case_name)
    deck_file = workspace.root / (deck_name or f"{case_name}.in")
    if source is None:
        deck_file.write_text(text, encoding="latin-1", errors="replace")
    elif source.resolve() != deck_file.resolve():
        deck_file.write_bytes(source.read_bytes())

    # deck 引用的输入文件（init/mesh infile=）随 deck 一起进案例工作区：
    # 不改 deck 一个字（原则 13），只是补齐它运行所需的文件
    staged = _stage_inputs(source, workspace.root, text)

    report = check_deck(deck_file)
    if strict and not report.ok:
        return {
            "ok": False,
            "error": "静态检查未通过，未提交运行",
            "check": report.as_dict(),
        }

    registry = JobRegistry(settings)
    job = registry.create(
        case=case_name,
        simulator=simulator,
        deck=deck_file,
        mode=mode,
        timeout_s=float(timeout_s),
        cwd=workspace.root,
    )
    store = RecordStore(settings.workspace_root)
    experiment = store.create(
        case=case_name,
        job_id=job.job_id,
        deck_path=deck_file,
        simulator_app=simulator,
        sweep_id=sweep_id,
        probe_of=probe_of,
    )
    runner, concurrency_reason = _runner(settings, install.resources)
    runner.submit(job, [str(install.launcher), simulator, deck_file.name])
    return {
        "ok": True,
        "case": case_name,
        "deck_file": deck_file,
        "job": job,
        "record": experiment,
        "check": report,
        "staged": staged,
        "runner": runner,
        "concurrency": concurrency_reason,
        "store": store,
    }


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
    probe_of: str | None = None,
) -> dict:
    """把 deck 提交到案例工作区并异步执行。

    ``mode`` 只是标签（probe/full），**不会改写 deck**：粗网格探针版本应由
    调用方自己提供。

    ``probe_of`` 把探针记录关联到所探测的全量：全量已跑时填其 ``job_id``；
    全量未跑时填全量 deck 的 sha256（探针可先于全量运行）。该字段只写入
    ``ExperimentRecord.probe_of``，不改 deck、不改求解器行为。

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
    submitted = _submit_deck(
        settings=settings,
        install=install,
        source=source,
        text=text,
        deck_name=deck_name or "",
        case=case_name,
        simulator=simulator,
        mode=mode,
        timeout_s=float(timeout_s) if timeout_s else settings.job_timeout_s,
        strict=strict,
        sweep_id=None,
        probe_of=probe_of,
    )
    if not submitted.get("ok"):
        return submitted

    job = submitted["job"]
    experiment = submitted["record"]
    registry = JobRegistry(settings)
    payload = {
        "ok": True,
        "job": job.as_dict(),
        "simulator": simulator,
        "case": submitted["case"],
        "check": submitted["check"].as_dict(),
        "record": experiment.as_dict(),
        "staged_inputs": submitted["staged"],
        "concurrency": {
            "effective": submitted["runner"].max_concurrency,
            "reason": submitted["concurrency"],
        },
    }
    if wait:
        payload["wait"] = _wait_for(registry, job, wait_timeout_s)
        # wait 结束后刷新 job 快照，避免调用方读到提交时的旧状态
        if payload["wait"].get("state") in _TERMINAL:
            payload["job"] = payload["wait"]
        # 版本以启动器横幅为准，写进记录（§3.7 可复现：同 deck + 同版本）
        version = _banner_version(Path(job.stdout_path))
        if version and experiment.simulator.version is None:
            experiment.simulator.version = version
            submitted["store"].save(experiment)
            payload["record"] = experiment.as_dict()
    return payload


def plan_deck(
    *,
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
    settings: Settings | None = None,
) -> dict:
    """为多求解器 deck 生成显式分段计划（不运行）。

    返回段序列、交接方式（explicit/injected）、每处注入的 transformations、
    produces/consumes 与 hash；计划落盘到 ``cases/<case>/plan.json``。
    """
    settings = settings or load_settings()
    if (deck_path is None) == (deck_text is None):
        return {"ok": False, "error": "deck_path 与 deck_text 必须且只能提供其一"}

    if deck_path is not None:
        source = Path(deck_path).expanduser()
        if not source.is_file():
            return {"ok": False, "error": f"deck 不存在: {source}"}
        text = source.read_text(encoding="latin-1", errors="replace")
        deck_name = source.name
    else:
        text = deck_text or ""
        deck_name = None

    case_name = slugify(case or (Path(deck_name).stem if deck_name else "case"))
    try:
        plan = pipeline_mod.build_plan(text, case=case_name)
    except ValueError as error:
        return {"ok": False, "error": str(error)}

    case_dir = pipeline_mod.write_plan_files(plan, settings)
    return {"ok": True, "case": plan.case, "plan": plan.as_dict(),
            "plan_file": str(case_dir / "plan.json")}


def run_pipeline(
    *,
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
    wait_timeout_s: float = 1800.0,
    settings: Settings | None = None,
) -> dict:
    """按 ExecutionPlan 串行执行各段（athena → atlas）。

    交接：前段把 handoff_file 复制到后段目录并登记 hash；前段非 done
    时后段标记 blocked 不执行（§7.6 串行规则）。每段一个 job 与
    ExperimentRecord，共享同一 pipeline_id。
    """
    settings = settings or load_settings()
    if (deck_path is None) == (deck_text is None):
        return {"ok": False, "error": "deck_path 与 deck_text 必须且只能提供其一"}

    if deck_path is not None:
        source = Path(deck_path).expanduser()
        if not source.is_file():
            return {"ok": False, "error": f"deck 不存在: {source}"}
        text = source.read_text(encoding="latin-1", errors="replace")
        deck_name = source.name
    else:
        text = deck_text or ""
        deck_name = None

    case_name = slugify(case or (Path(deck_name).stem if deck_name else "case"))
    try:
        plan = pipeline_mod.build_plan(text, case=case_name)
    except ValueError as error:
        return {"ok": False, "error": str(error)}

    install = detect_silvaco(settings, probe_banner=False)
    if install.launcher is None:
        return {"ok": False, "error": "未找到 Silvaco 启动器；请设置 SILVACO_HOME"}

    case_dir = pipeline_mod.write_plan_files(plan, settings)
    pipeline_id = uuid.uuid4().hex[:12]
    store = RecordStore(settings.workspace_root)
    registry = JobRegistry(settings)
    runner, concurrency_reason = _runner(settings, install.resources)

    stages: list[dict] = []
    handoff_file = plan.handoff_file
    prev_ok = True

    for index, section in enumerate(plan.sections, 1):
        stage_dir = case_dir / "stages" / f"{index:02d}-{section.simulator}"
        if not prev_ok:
            stages.append({
                "stage": index, "simulator": section.simulator,
                "state": "blocked",
                "reason": "前段未完成，按 §7.6 串行规则跳过",
            })
            continue

        deck_file = stage_dir / "deck.in"
        job = registry.create(
            case=plan.case,
            simulator=section.simulator,
            deck=deck_file,
            mode="pipeline",
            timeout_s=settings.job_timeout_s,
            cwd=stage_dir,
        )
        experiment = store.create(
            case=plan.case,
            job_id=job.job_id,
            deck_path=deck_file,
            simulator_app=section.simulator,
            pipeline_id=pipeline_id,
        )
        runner.submit(job, [str(install.launcher), section.simulator, "deck.in"])
        final = _wait_for(registry, job, wait_timeout_s)
        stage_state = final.get("state")

        # 段落记录也要写下实际求解器版本（可复现性判定需要它，§3.7）
        version = _banner_version(Path(job.stdout_path))
        if version and experiment.simulator.version is None:
            experiment.simulator.version = version
            store.save(experiment)

        handoff_note = None
        if stage_state == "done" and handoff_file:
            handoff_path = stage_dir / handoff_file
            if not handoff_path.is_file():
                handoff_note = f"交接文件 {handoff_file} 未生成；后段可能无法加载结构"
            elif index < len(plan.sections):
                next_dir = (case_dir / "stages"
                            / f"{index + 1:02d}-{plan.sections[index].simulator}")
                next_dir.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(handoff_path, next_dir / handoff_file)

        stages.append({
            "stage": index,
            "simulator": section.simulator,
            "job_id": job.job_id,
            "record_id": experiment.record_id,
            "state": stage_state,
            "duration_s": final.get("duration_s"),
            "diagnosis": final.get("diagnosis"),
            "note": handoff_note,
            # 失败时附 stdout 尾部：偶发失败的现场（许可/启动/数值）在这里，
            # 否则只剩一句 diagnosis，排查要翻 tmp 目录（见 FORMAT §5）
            **({} if stage_state == "done"
               else {"stdout_tail": _stdout_tail(job.stdout_path)}),
        })
        if stage_state != "done":
            prev_ok = False

    return {
        "ok": all(s.get("state") == "done" for s in stages),
        "pipeline_id": pipeline_id,
        "case": plan.case,
        "handoff": plan.handoff,
        "handoff_file": handoff_file,
        "limitations": plan.limitations,
        "concurrency": {"effective": runner.max_concurrency,
                        "reason": concurrency_reason},
        "stages": stages,
    }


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
    structure: str | None = None,
    log: str | None = None,
    render: bool = True,
    recipe_id: str | None = None,
    vd: float | None = None,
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

    # 案例根目录恒定（分段执行的产物在 stages/ 子目录，靠 rglob 查找）
    case_name = slugify(record.case if record is not None else (case or ""))
    case_dir = settings.case_dir(case_name)
    if record is not None:
        deck_path = Path(record.deck)
        stdout_path = Path(record.stdout_path)
        job_state = record.state
        job_payload = record.as_dict()
    else:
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
        structure_name=structure,
        log_name=log,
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

    # 求解器版本以产物文件头为准：探测得到的"默认版本"未必是实际跑的那个，
    # 只有产物自己写的版本才是这条记录的事实（§3.7 可复现：同 deck + 同版本）
    if experiment.simulator.version is None:
        version = _artifact_version(collected, stdout_path)
        if version:
            experiment.simulator.version = version

    envelopes = compute_values(
        collected.curves,
        collected.structure,
        deck_text=deck_text,
        deck_path=str(deck_file) if deck_file.is_file() else None,
        curve_sha256=sha256_of(collected.curves.source) if collected.curves else None,
        structure_sha256=(sha256_of(collected.structure.source)
                          if collected.structure else None),
        deck_sha256=sha256_of(deck_file),
        notes=collected.notes,
    )
    for envelope in envelopes:
        experiment.upsert_value(envelope)
    refresh_artifacts(experiment, case_dir)
    store.revalidate(experiment, case_dir)

    # 显式配方入口：对指定信号运行单个配方（如 mos.vt.max-slope@1）
    if recipe_id:
        if collected.curves is None or x_code is None or not y_codes or len(y_codes) != 1:
            return {"ok": False,
                    "error": "配方需要通过 x_code/y_codes 各指定一个信号码"}
        signal_x = collected.curves.signal(x_code).values
        signal_y = collected.curves.signal(y_codes[0]).values
        refs = [InputRef(file=str(collected.curves.source),
                         sha256=sha256_of(collected.curves.source),
                         signal=x_code),
                InputRef(file=str(collected.curves.source),
                         sha256=sha256_of(collected.curves.source),
                         signal=y_codes[0])]
        if recipe_id == "mos.vt.max-slope@1":
            envelope = recipe_mod.run_mos_vt(
                signal_x, signal_y, refs,
                drain_voltage=float(vd) if vd else 0.1,
            )
        else:
            return {"ok": False,
                    "error": f"配方 {recipe_id} 不能通过 read_results 直接运行"}
        experiment.upsert_value(envelope)

    store.save(experiment)

    payload = {
        "ok": True,
        "case": case_name,
        "job_state": job_state,
        "job": job_payload,
        "record": {
            "record_id": experiment.record_id,
            "job_id": experiment.job_id,
            "deck": experiment.deck.__dict__,
            "simulator": experiment.simulator.__dict__,
            "artifacts": [a.__dict__ for a in experiment.artifacts],
        },
        "values": [v.as_dict() for v in experiment.values],
    }
    payload.update(summarize(collected, case_dir))
    return payload


def record_values(
    *,
    values: list[dict] | None = None,
    job_id: str | None = None,
    case: str | None = None,
    settings: Settings | None = None,
) -> dict:
    """把 agent 自算的派生值写入实验记录（只允许 ``unverified``）。

    出处由本函数钉住：输入文件必须存在、给了 sha256 就必须与文件一致；
    值本身不做机器验算——"通过"状态仍只属于能重算的内置配方，否则契约
    会退化成自证。输入文件日后变化时，复验会把这些值降级 ``failed``。

    每个值的字段：``name / value`` 必填；``unit / source / recipe / inputs /
    params / assumptions / residuals / note`` 可选。``inputs`` 可写成
    ``["a.str"]`` 或 ``[{"file": "a.str", "signal": "top-surface"}]``，
    相对路径按案例目录解析；**信封里存的是相对案例目录的路径**，
    工作区搬移后仍可复验。

    ``case`` 是记录所在的案例名；**扫描点的案例名是 ``<sweep_id>-<点名>``**，
    见 ``sweeps/<sweep_id>/plan.json`` 的 ``case_name``。
    """
    settings = settings or load_settings()
    if not values:
        return {"ok": False, "error": "values 不能为空"}

    registry = JobRegistry(settings)
    if job_id is not None:
        job = registry.get(job_id, slugify(case) if case else None)
    elif case is not None:
        matches = [r for r in registry.list(limit=50) if r.case == slugify(case)]
        job = matches[0] if matches else None
    else:
        return {"ok": False, "error": "需要 job_id 或 case 之一"}
    if job is None:
        return {"ok": False, "error": f"未找到作业 {job_id or case}"}

    case_dir = settings.case_dir(job.case)
    store = RecordStore(settings.workspace_root)
    experiment = store.ensure_for_job(
        case=job.case,
        job_id=job.job_id,
        deck_path=Path(job.deck),
        simulator_app=job.simulator,
    )
    try:
        envelopes = [build_agent_value(case_dir, spec) for spec in values]
    except ContractError as error:
        return {"ok": False, "error": str(error)}

    for envelope in envelopes:
        experiment.upsert_value(envelope)
    refresh_artifacts(experiment, case_dir)
    invalidated = store.revalidate(experiment, case_dir)
    store.save(experiment)

    return {
        "ok": True,
        "case": job.case,
        "job_id": job.job_id,
        "record_id": experiment.record_id,
        "record": {
            "record_id": experiment.record_id,
            "job_id": experiment.job_id,
            "deck": experiment.deck.__dict__,
            "simulator": experiment.simulator.__dict__,
            "artifacts": [a.__dict__ for a in experiment.artifacts],
        },
        "values": [value.as_dict() for value in experiment.values],
        "invalidated": invalidated,
    }


def plan_sweep(
    *,
    deck_path: str | None = None,
    deck_text: str | None = None,
    points: list[dict] | None = None,
    case: str = "sweep",
    sweep_id: str | None = None,
    point_timeout_s: float | None = None,
    total_budget_s: float | None = None,
    stop_condition: str | None = None,
    on_point_failure: str = "continue",
    settings: Settings | None = None,
) -> dict:
    """从基准 deck + 显式点列表生成扫描计划（只出计划，不执行）。

    ``points`` 形如 ``[{"name": "t1.0", "params": {"time": 1.0}}, ...]``。
    **点集由调用方给出**，产品不做笛卡尔积、不内置任何点集。每处改写都记在
    ``transformations`` 里（原文 / 注入 / 理由），原 deck 的 sha256 入计划。

    返回里 ``points[].deck`` 是相对 ``sweeps/<sweep_id>/`` 的路径；
    ``points[].case_name`` 是该点的运行目录名，``record_values`` /
    ``surface_profile`` 的 ``case`` 参数用它。
    """
    settings = settings or load_settings()
    if (deck_path is None) == (deck_text is None):
        return {"ok": False, "error": "deck_path 与 deck_text 必须且只能提供其一"}
    if on_point_failure not in {"continue", "abort"}:
        return {"ok": False, "error": "on_point_failure 只能是 continue 或 abort"}

    source: Path | None = None
    if deck_path is not None:
        source = Path(deck_path).expanduser()
        if not source.is_file():
            return {"ok": False, "error": f"deck 不存在: {source}"}
        text = source.read_text(encoding="latin-1", errors="replace")
        deck_name = source.name
    else:
        text = deck_text or ""
        deck_name = f"{slugify(case)}.in"

    simulator = first_go_target(text)
    if simulator not in SUPPORTED_SIMULATORS:
        return {
            "ok": False,
            "error": f"不支持的求解器 {simulator!r}；仅支持 "
                     f"{', '.join(sorted(SUPPORTED_SIMULATORS))}",
        }
    targets = sorted(set(go_targets(text)))
    if len(targets) > 1:
        return {
            "ok": False,
            "error": f"deck 在多个求解器之间切换 {targets}；扫描只支持单求解器 deck",
            "simulators": targets,
        }

    sweep_id = sweep_id or sweep_mod.new_sweep_id()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", sweep_id):
        return {"ok": False, "error": f"sweep_id {sweep_id!r} 含非法字符"}
    if settings.sweep_dir(sweep_id).exists():
        return {"ok": False, "error": f"sweep_id {sweep_id} 已存在，不覆盖既有计划"}

    concurrency, concurrency_reason = resolve_concurrency(
        settings.max_concurrency, read_resources()
    )
    budget = {
        "total_points": len(points or []),
        "max_concurrency": concurrency,
        "concurrency_reason": concurrency_reason,
        "point_timeout_s": float(point_timeout_s or settings.job_timeout_s),
        "total_budget_s": float(total_budget_s) if total_budget_s else None,
        "stop_condition": stop_condition or "跑完全部点（失败按 on_point_failure 处理）",
        "on_point_failure": on_point_failure,
    }

    try:
        plan = sweep_mod.build_sweep_plan(
            deck_text=text, deck_name=deck_name, points=points or [],
            case=slugify(case), sweep_id=sweep_id, budget=budget,
        )
        plan["simulator"] = simulator
        plan_path = sweep_mod.write_sweep_plan(plan, settings)
    except sweep_mod.SweepError as error:
        return {"ok": False, "error": str(error)}

    return {
        "ok": True,
        "sweep_id": sweep_id,
        "case": slugify(case),
        "simulator": simulator,
        "plan": str(plan_path),
        "budget": budget,
        "points": [
            {
                "name": point["name"],
                "params": point["params"],
                "case_name": point["case_name"],
                "deck": point["deck"],
                "deck_sha256": point["deck_sha256"],
                "transformations": point["transformations"],
            }
            for point in plan["points"]
        ],
    }


def run_sweep(
    *,
    sweep_id: str,
    wait: bool = False,
    wait_timeout_s: float = 600.0,
    settings: Settings | None = None,
) -> dict:
    """执行已落盘的扫描计划：每点一个 job / 一份记录，共用 ``sweep_id``。"""
    settings = settings or load_settings()
    plan = sweep_mod.load_sweep_plan(sweep_id, settings)
    if plan is None:
        return {"ok": False, "error": f"未找到扫描计划 {sweep_id}"}

    changed = sweep_mod.verify_sweep_plan(plan, settings)
    if changed:
        return {
            "ok": False,
            "error": f"计划中的 deck 与登记 sha256 不一致（被改动或损坏）: {changed}",
        }

    install = detect_silvaco(settings, probe_banner=False)
    if install.launcher is None:
        return {
            "ok": False,
            "error": "未找到 Silvaco 启动器；请设置 SILVACO_HOME",
            "issues": list(install.issues),
        }

    sweep_dir = settings.sweep_dir(sweep_id)
    budget = plan.get("budget") or {}
    on_failure = budget.get("on_point_failure", "continue")
    point_timeout = float(budget.get("point_timeout_s") or settings.job_timeout_s)
    total_budget = budget.get("total_budget_s")
    started = time.time()
    deadline = started + float(total_budget) if total_budget else None

    registry = JobRegistry(settings)
    results: list[dict] = []
    counts: dict[str, int] = {}
    previous_failed = False
    budget_stopped = False

    for index, point in enumerate(plan.get("points") or [], 1):
        deck_path = sweep_dir / point["deck"]
        base = {
            "index": index, "name": point["name"], "case": point["case_name"],
            "deck": point["deck"],
        }
        if budget_stopped or (deadline is not None and time.time() > deadline):
            budget_stopped = True
            results.append({**base, "state": "skipped_budget",
                            "diagnosis": ["总预算耗尽，未提交"]})
            continue
        if previous_failed and on_failure == "abort":
            results.append({**base, "state": "blocked",
                            "diagnosis": ["前一点失败（on_point_failure=abort）"]})
            continue

        text = deck_path.read_text(encoding="latin-1", errors="replace")
        submitted = _submit_deck(
            settings=settings,
            install=install,
            source=deck_path,
            text=text,
            deck_name=deck_path.name,
            case=point["case_name"],
            simulator=plan.get("simulator") or first_go_target(text) or "",
            mode="sweep",
            timeout_s=point_timeout,
            strict=False,
            sweep_id=sweep_id,
        )
        if not submitted.get("ok"):
            results.append({**base, "state": "failed",
                            "diagnosis": [submitted.get("error") or "提交失败"]})
            previous_failed = True
            continue

        job = submitted["job"]
        experiment = submitted["record"]
        if wait:
            final = _wait_for(registry, job, wait_timeout_s)
            state = final.get("state")
            diagnosis = final.get("diagnosis") or []
            version = _banner_version(Path(job.stdout_path))
            if version and experiment.simulator.version is None:
                experiment.simulator.version = version
                submitted["store"].save(experiment)
        else:
            current = registry.get(job.job_id, job.case) or job
            state = current.state
            diagnosis = current.diagnosis

        results.append({
            **base,
            "job_id": job.job_id,
            "record_id": experiment.record_id,
            "state": state,
            "diagnosis": diagnosis,
            "duration_s": (registry.get(job.job_id, job.case) or job).duration,
            **({} if state == "done"
               else {"stdout_tail": _stdout_tail(job.stdout_path)}),
        })
        if state != "done":
            previous_failed = True

    for item in results:
        counts[item["state"]] = counts.get(item["state"], 0) + 1

    payload = {
        "sweep_id": sweep_id,
        "started_at": started,
        "finished_at": time.time(),
        "points": results,
        "counts": counts,
    }
    (sweep_dir / "run.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    ok = all(item["state"] == "done" for item in results) if wait else True
    return {"ok": ok, **payload, "plan": str(sweep_dir / "plan.json")}


def surface_profile(
    *,
    path: str | None = None,
    case: str | None = None,
    structure: str | None = None,
    xs: list[float] | None = None,
    x_range: list[float] | None = None,
    x_step: float | None = None,
    mesh_nodes: bool = False,
    intervals: list[list[float]] | None = None,
    write_csv: bool = True,
    settings: Settings | None = None,
) -> dict:
    """结构表面轮廓 h(x) 与区间统计（**数学原语，不是物理指标**）。

    采样口径四选一必填（``xs`` / ``x_range`` / ``x_step`` / ``mesh_nodes``），
    没有默认值；口径随结果与 CSV sidecar 一起返回。``mesh_nodes`` 口径会附
    一条均值警示——网格非均匀时不同口径的 mean 可差数个百分点。

    ``intervals`` 是**闭区间**；若任务定义是开区间（如 CMP 的 ``S_trench``
    在 x∈(1,2)），请把端点内缩（如 ``[1.0001, 1.9999]``），否则会把侧壁
    顶点算进 max/min。
    """
    settings = settings or load_settings()
    if path is not None and case is not None:
        return {"ok": False, "error": "path 与 case 只能提供其一"}

    if path is not None:
        source_path = Path(path).expanduser()
        if not source_path.is_file():
            return {"ok": False, "error": f"结构文件不存在: {source_path}"}
        case_name = None
    elif case is not None:
        case_name = slugify(case)
        case_dir = settings.case_dir(case_name)
        if not case_dir.is_dir():
            return {"ok": False, "error": f"案例目录不存在: {case_dir}"}
        source_path, problem = _pick_structure(case_dir, structure)
        if problem:
            return {"ok": False, "error": problem}
        assert source_path is not None
    else:
        return {"ok": False, "error": "需要 path 或 case 之一"}

    try:
        structure_obj = read_structure(source_path)
    except SilvacoError as error:
        return {"ok": False, "error": str(error)}

    if structure_obj.dimension == 3:
        return {
            "ok": False,
            "error": "3D 结构没有表面轮廓概念：表面轮廓是竖直线与 2D 三角边"
                     "求交，3D 网格（mesh three.d）不是 2D 三角截面。"
                     "不做 3D 表面指标；请用 read_results / inspect 读 3D JSON 摘要"
                     "与材料分层统计，或用 inspect --png --z-layer <n> 看切片",
        }
    if structure_obj.dimension != 2:
        return {
            "ok": False,
            "error": "1D 结构（Coord1D）没有表面轮廓概念：表面轮廓是竖直线与"
                     "三角边求交，1D 无三角网格。请用 read_results / inspect "
                     "读深度剖面（profile-<code>.png）",
        }

    try:
        points, sampling, notes = profile_mod.sample_points(
            structure_obj, xs=xs, x_range=x_range,
            x_step=x_step, mesh_nodes=mesh_nodes,
        )
        profile = top_surface_profile(
            structure_obj.xy, structure_obj.triangles, points
        )
        stats = profile_mod.interval_stats(points, profile, intervals)
    except ValueError as error:
        return {"ok": False, "error": str(error)}

    values = [
        None if not math.isfinite(value) else (0.0 if value == 0 else float(value))
        for value in profile.tolist()
    ]
    payload: dict = {
        "ok": True,
        "source": str(source_path),
        "sha256": sha256_of(source_path),
        "points": int(points.size),
        "sampling": sampling,
        "h": values,
        "intervals": stats,
        "notes": notes,
    }

    if write_csv:
        root = settings.case_dir(case_name) if case_name else source_path.parent
        csv_path, sidecar = profile_mod.write_profile_csv(
            root / "results", source_path.stem, points, profile,
            sampling=sampling, intervals=stats,
            source=source_path, sha256=payload["sha256"],
        )
        payload["csv"] = str(csv_path)
        payload["sampling_file"] = str(sidecar)

    return payload


def _pick_structure(case_dir: Path, name: str | None) -> tuple[Path | None, str | None]:
    candidates = sorted(
        case_dir.rglob("*.str"), key=lambda item: item.stat().st_mtime
    )
    if not candidates:
        return None, "案例目录里没有 .str 结构文件"
    if name:
        matches = [path for path in candidates if path.name == name]
        if not matches:
            available = ", ".join(path.name for path in candidates)
            return None, f"指定的结构文件 {name} 不存在；可用: {available}"
        return matches[-1], None
    return candidates[-1], None


def sweep_results(*, sweep_id: str, settings: Settings | None = None) -> dict:
    """汇总同一 sweep_id 下所有点的记录：点 × 指标矩阵（带 verification）。"""
    settings = settings or load_settings()
    plan = sweep_mod.load_sweep_plan(sweep_id, settings)
    if plan is None:
        return {"ok": False, "error": f"未找到扫描计划 {sweep_id}"}

    sweep_dir = settings.sweep_dir(sweep_id)
    run_path = sweep_dir / "run.json"
    run_data: dict = {}
    if run_path.is_file():
        try:
            run_data = json.loads(run_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            run_data = {}
    entries = {item["name"]: item for item in run_data.get("points") or []}

    store = RecordStore(settings.workspace_root)
    rows: list[dict] = []
    value_names: list[str] = []
    param_names: list[str] = []

    for point in plan.get("points") or []:
        entry = entries.get(point["name"], {})
        case_name = point["case_name"]
        for key in point.get("params") or {}:
            if key not in param_names:
                param_names.append(key)

        record = None
        if entry.get("record_id"):
            record = store.get(case_name, entry["record_id"])
        values: dict[str, dict] = {}
        if record is not None:
            store.revalidate(record, settings.case_dir(case_name))
            store.save(record)
            for envelope in record.values:
                values[envelope.name] = {
                    "value": (None if not math.isfinite(envelope.value)
                              else float(envelope.value)),
                    "unit": envelope.unit,
                    "source": envelope.source,
                    "recipe": envelope.recipe,
                    "verification": envelope.verification,
                }
                if envelope.name not in value_names:
                    value_names.append(envelope.name)

        rows.append({
            "point": point["name"],
            "params": point.get("params") or {},
            "case": case_name,
            "job_id": entry.get("job_id"),
            "record_id": entry.get("record_id"),
            "state": entry.get("state") or ("not-run" if not entry else "unknown"),
            "diagnosis": entry.get("diagnosis") or [],
            "values": values,
        })

    columns = ["point", "state", "case"] + param_names
    matrix_path = sweep_dir / "matrix.csv"
    header = list(columns)
    for name in value_names:
        header.append(name)
        header.append(f"{name}.verification")
    lines = [",".join(header)]
    for row in rows:
        cells = [row["point"], row["state"], row["case"]]
        for key in param_names:
            cells.append(str(row["params"].get(key, "")))
        for name in value_names:
            cell = row["values"].get(name)
            if cell is None or cell.get("value") is None:
                cells.extend(["", ""])
            else:
                cells.extend([f"{cell['value']:.12g}", cell.get("verification") or ""])
        lines.append(",".join(cells))
    matrix_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "sweep_id": sweep_id,
        "matrix": str(matrix_path),
        "columns": columns,
        "value_names": value_names,
        "rows": rows,
    }


_BANNER_VERSION = re.compile(
    r"^\s*Version:\s*\S+\s+(?P<version>\S+)", re.MULTILINE | re.IGNORECASE
)

def _stdout_tail(stdout_path: Path | str | None, lines: int = 20) -> list[str]:
    """stdout 末尾若干行（失败现场）；文件不存在返回空列表。"""
    if not stdout_path:
        return []
    path = Path(stdout_path)
    if not path.is_file():
        return []
    return tail_text(path).splitlines()[-lines:]


def _banner_version(stdout_path: Path | None) -> str | None:
    """从启动器横幅读求解器版本：``Version: athena 5.21.2 (aka 5.22.3.R)``。

    这是"实际跑的是哪个版本"的现场证据——安装目录里可能并存多个版本，
    探测得到的默认版本未必等于启动器真正加载的那个。只读文件头 8 KiB。
    """
    if stdout_path is None or not Path(stdout_path).is_file():
        return None
    with open(stdout_path, encoding="latin-1", errors="replace") as handle:
        head = handle.read(8192)
    match = _BANNER_VERSION.search(head)
    return match.group("version") if match else None


def _stage_inputs(source: Path | None, target_dir: Path, text: str) -> list[str]:
    """把 deck 同目录下被 ``infile=`` 引用的文件拷进案例工作区。

    deck 即规范：不改 deck 一个字，只补齐它运行所需的输入文件。只处理
    纯文件名——带路径或 DeckBuild 变量（``$"…"``）的形式不猜。
    """
    if source is None:
        return []
    staged: list[str] = []
    for _, name in referenced_inputs(text):
        if any(token in name for token in ("/", "\\", "$")):
            continue
        candidate = source.parent / name
        target = target_dir / name
        if candidate.is_file() and not target.exists():
            shutil.copyfile(candidate, target)
            staged.append(name)
    return staged


def _artifact_version(collected, stdout_path: Path | None = None) -> str | None:
    """产物文件头里记录的求解器版本；没有就诚实返回 None。"""
    for artifact in (collected.structure, collected.curves):
        version = getattr(getattr(artifact, "meta", None), "version", None)
        if version:
            return str(version)
    return _banner_version(stdout_path)


def _newest(directory: Path, pattern: str) -> Path | None:
    if not directory.is_dir():
        return None
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None
