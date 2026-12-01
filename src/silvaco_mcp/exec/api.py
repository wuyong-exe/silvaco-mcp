"""面向工具层的编排函数。

MCP 工具与 CLI 都调用这里，保持"工具薄、模块厚"。
每个函数返回可直接 JSON 序列化的 dict，错误也走返回值而不是异常，
方便 agent 直接读到原因。
"""

from __future__ import annotations

import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from ..config import Settings, load_settings
from ..errors import ContractError
from ..metrics import recipes as recipe_mod
from . import pipeline as pipeline_mod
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
        "staged_inputs": staged,
        "concurrency": {"effective": runner.max_concurrency, "reason": concurrency_reason},
    }
    if wait:
        payload["wait"] = _wait_for(registry, record, wait_timeout_s)
        # wait 结束后刷新 job 快照，避免调用方读到提交时的旧状态
        if payload["wait"].get("state") in _TERMINAL:
            payload["job"] = payload["wait"]
        # 版本以启动器横幅为准，写进记录（§3.7 可复现：同 deck + 同版本）
        version = _banner_version(Path(record.stdout_path))
        if version and experiment.simulator.version is None:
            experiment.simulator.version = version
            store.save(experiment)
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
    相对路径按案例目录解析。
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


_BANNER_VERSION = re.compile(
    r"^\s*Version:\s*\S+\s+(?P<version>\S+)", re.MULTILINE | re.IGNORECASE
)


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
