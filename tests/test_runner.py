from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.jobs import JobRegistry
from silvaco_mcp.exec.runner import JobRunner, classify, pid_alive, tail_text
from silvaco_mcp.exec.workspace import prepare_case

TERMINAL = {"done", "failed", "cancelled"}


def _settings(tmp_path: Path, **overrides) -> Settings:
    defaults = dict(
        install_root=None,
        workspace_root=tmp_path / "cases",
        max_concurrency=2,
        job_timeout_s=10.0,
        max_retries=1,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _record(registry: JobRegistry, case_dir: Path, timeout: float = 10.0):
    return registry.create(
        case=case_dir.name,
        simulator="atlas",
        deck=case_dir / "x.in",
        mode="probe",
        timeout_s=timeout,
        cwd=case_dir,
    )


def _wait_state(registry: JobRegistry, record, states: set[str],
                timeout: float = 15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = registry.get(record.job_id, record.case)
        if current is not None and current.state in states:
            return current
        time.sleep(0.05)
    raise AssertionError(f"状态未在 {timeout}s 内到达 {states}: {current.state}")


def test_classify_success() -> None:
    state, diag = classify(0, "...\nATLAS version 5.30.0.R finished at Fri\n")
    assert state == "done"
    assert diag == []


def test_classify_athena_success_without_marker() -> None:
    """Athena 成功时不打印任何结束标记（实测），退出码 0 即完成。"""
    text = (
        "GO line is ignored in stand-alone mode.\n"
        "Solving time (hh:mm:ss.t)  01:30:00.0\n"
        "TONYPLOT line is ignored in stand-alone mode.\n"
    )
    state, diag = classify(0, text)
    assert state == "done"
    assert diag == []


def test_classify_athena_syntax_error() -> None:
    text = (
        "SYNTAX ERROR in file athena_bad.in\n"
        "\tthis_is_not_a_command is not a legal command\n"
    )
    state, diag = classify(0, text)
    assert state == "failed"
    assert any("失败签名" in item for item in diag)
    assert any("not a legal command" in item for item in diag)


def test_classify_aborted_with_error() -> None:
    text = (
        " ** ERROR #  1, in line #  2 **\n"
        " * Invalid card type specification *\n"
        "ATLAS version 5.30.0.R aborted at Fri\n"
    )
    state, diag = classify(0, text)
    assert state == "failed"
    assert diag and "ERROR #1" in diag[0]
    assert "Invalid card type" in diag[0]


def test_classify_nonzero_exit_is_failed() -> None:
    state, diag = classify(1, "some output")
    assert state == "failed"
    assert diag


def test_tail_text(tmp_path: Path) -> None:
    path = tmp_path / "big.out"
    path.write_bytes(b"x" * 1000 + b"TAIL")
    assert tail_text(path, max_bytes=10).endswith("TAIL")


def test_pid_alive() -> None:
    import os

    assert pid_alive(os.getpid())
    assert not pid_alive(999999)


def test_job_runs_to_done(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    registry = JobRegistry(settings)
    runner = JobRunner(registry, settings.max_concurrency)
    case = prepare_case(settings, "case-ok")
    record = _record(registry, case.root)

    runner.submit(
        record,
        [sys.executable, "-c",
         "print('ATLAS version test finished at Fri')"],
    )
    final = _wait_state(registry, record, TERMINAL)
    assert final.state == "done"
    assert final.returncode == 0
    assert Path(final.stdout_path).is_file()


def test_job_error_is_classified(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    registry = JobRegistry(settings)
    runner = JobRunner(registry, settings.max_concurrency)
    case = prepare_case(settings, "case-bad")
    record = _record(registry, case.root)

    runner.submit(
        record,
        [sys.executable, "-c",
         "print(' ** ERROR #  3, in line #  7 **');"
         "print(' * bad card *');"
         "print('ATLAS version test aborted at Fri')"],
    )
    final = _wait_state(registry, record, TERMINAL)
    assert final.state == "failed"
    assert any("ERROR #3" in item for item in final.diagnosis)


def test_job_timeout_keeps_process(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    registry = JobRegistry(settings)
    runner = JobRunner(registry, settings.max_concurrency)
    case = prepare_case(settings, "case-slow")
    record = _record(registry, case.root, timeout=0.2)

    runner.submit(record, [sys.executable, "-c", "import time; time.sleep(1.0)"])
    timed_out = _wait_state(registry, record, {"timeout"}, timeout=5.0)
    assert "进程保留" in " ".join(timed_out.diagnosis)

    # 进程自然结束后状态仍是 timeout，但应补上退出码
    deadline = time.time() + 10.0
    while time.time() < deadline:
        current = registry.get(record.job_id, record.case)
        if current is not None and current.ended_at is not None:
            break
        time.sleep(0.1)
    current = registry.get(record.job_id, record.case)
    assert current is not None
    assert current.state == "timeout"
    assert current.returncode is not None


def test_cancel_terminates_and_keeps_state(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    registry = JobRegistry(settings)
    runner = JobRunner(registry, settings.max_concurrency)
    case = prepare_case(settings, "case-cancel")
    record = _record(registry, case.root, timeout=60.0)

    runner.submit(record, [sys.executable, "-c", "import time; time.sleep(30)"])
    running = _wait_state(registry, record, {"running"}, timeout=10.0)
    assert running.pid

    ok, message = runner.cancel(running)
    assert ok, message

    final = _wait_state(registry, record, {"cancelled"}, timeout=10.0)
    assert final.state == "cancelled"
    # 等运行线程收尾，确认不会把 cancelled 覆盖成 failed
    time.sleep(0.5)
    final = registry.get(record.job_id, record.case)
    assert final is not None
    assert final.state == "cancelled"


def test_cancel_unknown_job_is_noop(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    registry = JobRegistry(settings)
    runner = JobRunner(registry, settings.max_concurrency)
    case = prepare_case(settings, "case-noop")
    record = _record(registry, case.root)
    record.state = "done"
    registry.save(record)

    ok, message = runner.cancel(record)
    assert not ok
    assert "已结束" in message
