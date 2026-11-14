"""子进程运行器。

两条硬约束（见 ``docs/FORMAT.md`` 与 DESIGN.md §4）：

1. **必须通过 ``silvaco.exe`` 启动器调用**，不能直接拼 ``atlas.exe`` 路径
2. **退出码不可信**：实测失败时启动器也返回 0，因此成功与否以 stdout 的
   ``finished at`` / ``aborted at`` / ``ERROR #`` 为准

超时语义：放弃结果、**不杀进程**，记录 pid；只有 :meth:`JobRunner.cancel`
才会终止进程（Windows 下连同子进程一起）。
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..config import CREATE_NO_WINDOW
from .jobs import JobRecord, JobRegistry
from .workspace import CaseWorkspace

_ERROR_RE = re.compile(r"\*\*\s*ERROR #\s*(\d+),\s*in line #\s*(\d+)\s*\*\*")
#: 求解器无关的失败签名。实测：Atlas 用 `** ERROR #`，Athena 用
#: `SYNTAX ERROR` / `is not a legal command`；两者的退出码都恒为 0。
_FAILURE_SIGNATURES: tuple[re.Pattern[str], ...] = (
    _ERROR_RE,
    re.compile(r"SYNTAX ERROR", re.IGNORECASE),
    re.compile(r"is not a legal command", re.IGNORECASE),
)
_TAIL_BYTES = 64 * 1024


def tail_text(path: Path, max_bytes: int = _TAIL_BYTES) -> str:
    """读取文件末尾，避免把几十 MB 的 stdout 全读进内存。"""
    try:
        size = path.stat().st_size
        with open(path, "rb") as source:
            if size > max_bytes:
                source.seek(size - max_bytes)
            data = source.read()
    except OSError:
        return ""
    return data.decode("latin-1", errors="replace")


def classify(returncode: int | None, text: str) -> tuple[str, list[str]]:
    """按 stdout 判定成功/失败，并抽取错误诊断。

    **求解器无关**：Atlas 成功时打印 ``finished at``，Athena 成功时
    **什么都不打印**（实测），因此"没有 finished"本身不是失败证据。
    失败依据是：非零退出码、``aborted``，或任一失败签名
    （``** ERROR #`` / ``SYNTAX ERROR`` / ``is not a legal command``）。
    """
    diagnosis: list[str] = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = _ERROR_RE.search(line)
        if not match:
            continue
        message = ""
        for follower in lines[index + 1:index + 3]:
            stripped = follower.strip()
            if stripped.startswith("*") and not stripped.startswith("**"):
                message = stripped.strip("* ").strip()
                break
        diagnosis.append(
            f"ERROR #{match.group(1)} 行 {match.group(2)}"
            + (f": {message}" if message else "")
        )

    for pattern in _FAILURE_SIGNATURES[1:]:
        for line in lines:
            if pattern.search(line):
                diagnosis.append(f"失败签名: {line.strip()[:120]}")
                break  # 每种签名只记一条，避免刷屏

    if "aborted" in text.lower():
        return "failed", diagnosis or ["求解器异常终止（aborted）"]
    if returncode not in (0, None):
        return "failed", diagnosis or [f"进程退出码 {returncode}"]
    if diagnosis:
        return "failed", diagnosis

    if "finished at" in text:
        return "done", diagnosis
    # Athena 等求解器成功时不打印结束标记；退出码 0 且无失败签名即视为完成
    return "done", diagnosis


class JobRunner:
    def __init__(self, registry: JobRegistry, max_concurrency: int,
                 max_retries: int = 0) -> None:
        self.registry = registry
        self.max_concurrency = max(1, max_concurrency)
        # 仅用于基础设施错误（进程启动失败）的重试；求解/收敛失败不重试（§7.4）
        self.max_retries = max(0, max_retries)
        self._semaphore = threading.Semaphore(self.max_concurrency)
        self._processes: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    # --- 提交 ---
    def submit(self, record: JobRecord, command: list[str]) -> None:
        thread = threading.Thread(
            target=self._run,
            args=(record, command),
            daemon=True,
            name=f"silvaco-job-{record.job_id}",
        )
        thread.start()

    def _run(self, record: JobRecord, command: list[str]) -> None:
        acquired = self._semaphore.acquire()
        try:
            # 注意：cancel() 修改的是注册表里的副本，这里必须重新读一次，
            # 不能只看手里的 record.state。
            latest = self.registry.get(record.job_id, record.case)
            if latest is not None and latest.state == "cancelled":
                return  # 排队期间被取消

            stdout_path = Path(record.stdout_path)
            stdout_path.parent.mkdir(parents=True, exist_ok=True)
            with open(stdout_path, "wb") as sink:
                process = None
                start_error: OSError | None = None
                for attempt in range(self.max_retries + 1):
                    try:
                        process = subprocess.Popen(
                            command,
                            cwd=record.cwd,
                            stdin=subprocess.DEVNULL,
                            stdout=sink,
                            stderr=subprocess.STDOUT,
                            creationflags=CREATE_NO_WINDOW,
                            start_new_session=(os.name != "nt"),
                        )
                        break
                    except OSError as error:
                        # 仅基础设施错误重试；求解失败不在此列（§7.4）
                        start_error = error
                        time.sleep(0.5 * (attempt + 1))
                if process is None:
                    raise start_error  # type: ignore[misc]
                with self._lock:
                    self._processes[record.job_id] = process
                record.pid = process.pid
                record.state = "running"
                record.started_at = time.time()
                self.registry.save(record)

                try:
                    returncode = process.wait(timeout=record.timeout_s)
                except subprocess.TimeoutExpired:
                    record.state = "timeout"
                    record.diagnosis = [
                        f"超过 {record.timeout_s:g} 秒未结束；进程保留，"
                        "结果不再等待，可用 cancel_job 终止"
                    ]
                    self.registry.save(record)
                    self._semaphore.release()
                    acquired = False
                    returncode = process.wait()  # 不杀进程，只等它自然结束
                else:
                    self._semaphore.release()
                    acquired = False

            record.returncode = returncode
            record.ended_at = time.time()
            with self._lock:
                # 终态判定与 cancel() 互斥：否则线程可能以 failed 覆盖
                # cancel 刚写入的 cancelled（读-改-写竞态）
                latest = self.registry.get(record.job_id, record.case)
                if latest is not None and latest.state == "cancelled":
                    record.state = "cancelled"
                    record.diagnosis = latest.diagnosis
                elif record.state == "timeout":
                    pass  # 保留 timeout，但已记录真实退出码与结束时间
                else:
                    state, diagnosis = classify(returncode, tail_text(stdout_path))
                    record.state = state
                    record.diagnosis = diagnosis
                self.registry.save(record)
        except Exception as error:  # noqa: BLE001 - 任何启动失败都要落到作业记录里
            record.state = "failed"
            record.error = f"{type(error).__name__}: {error}"
            record.ended_at = time.time()
            self.registry.save(record)
        finally:
            if acquired:
                self._semaphore.release()
            with self._lock:
                self._processes.pop(record.job_id, None)

    # --- 取消 ---
    def cancel(self, record: JobRecord) -> tuple[bool, str]:
        if record.state in {"done", "failed", "cancelled"}:
            return False, f"作业已结束（{record.state}），无需取消"

        with self._lock:
            process = self._processes.get(record.job_id)
            latest = self.registry.get(record.job_id, record.case)
            if latest is not None and latest.state in {"done", "failed", "cancelled"}:
                return False, f"作业已结束（{latest.state}），无需取消"
            if process is not None and process.poll() is not None:
                return False, "进程已自行结束"

            pid = record.pid or (latest.pid if latest else None)
            if pid is not None:
                ok, detail = _terminate_tree(pid, process)
                if not ok:
                    return False, detail
            record.state = "cancelled"
            record.ended_at = time.time()
            record.diagnosis = record.diagnosis + ["已被 cancel_job 终止"]
            self.registry.save(record)
        return True, "已发送终止信号"

    # --- 查询 ---
    def status(self, record: JobRecord, tail_lines: int = 40) -> dict:
        stdout_path = Path(record.stdout_path)
        text = tail_text(stdout_path)
        lines = text.splitlines()
        payload = record.as_dict()
        payload["stdout_tail"] = lines[-tail_lines:] if tail_lines > 0 else []
        payload["artifacts"] = CaseWorkspace(Path(record.cwd)).artifacts()
        return payload


def _terminate_tree(pid: int, process: subprocess.Popen | None) -> tuple[bool, str]:
    """终止进程及其子进程。

    ``silvaco.exe`` 会派生 ``atlas.exe`` / ``athena.exe``，只杀启动器会留下
    真正吃 CPU 的子进程，因此 Windows 下用 ``taskkill /T``。
    """
    if sys.platform == "win32":
        completed = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="latin-1",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        if completed.returncode != 0:
            message = (completed.stdout or "") + (completed.stderr or "")
            if "not found" in message.lower() or "没有找到" in message:
                return False, "进程已不存在"
            return False, f"taskkill 失败: {message.strip()[:200]}"
        return True, ""

    if process is not None:
        try:
            os.killpg(os.getpgid(process.pid), 15)
            return True, ""
        except OSError as error:
            return False, f"killpg 失败: {error}"
    return False, "找不到进程句柄"


def pid_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    if sys.platform == "win32":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return bool(ok) and code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def recover(registry: JobRegistry) -> list[JobRecord]:
    """服务重启后的状态修复：running 但进程已不在的作业标为 failed。"""
    fixed: list[JobRecord] = []
    for record in registry.list(limit=200):
        if record.state != "running":
            continue
        if pid_alive(record.pid):
            continue
        record.state = "failed"
        record.ended_at = record.ended_at or time.time()
        record.diagnosis = record.diagnosis + [
            "服务重启后进程已不存在，无法确认结果"
        ]
        registry.save(record)
        fixed.append(record)
    return fixed
