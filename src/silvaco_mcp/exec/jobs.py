"""作业记录与注册表。

状态机：

```
queued ──> running ──> done
                  ├─> failed
                  ├─> cancelled
                  └─> timeout   （进程不杀，仅放弃结果）
```

每次状态变化都原子写回 ``job-<id>.json``，因此 MCP 重启后可以扫描恢复。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import Settings

JOB_PREFIX = "job-"


@dataclass
class JobRecord:
    job_id: str
    case: str
    simulator: str
    deck: str
    mode: str
    state: str
    cwd: str
    stdout_path: str
    timeout_s: float
    created_at: float
    pipeline_id: str | None = None
    started_at: float | None = None
    ended_at: float | None = None
    pid: int | None = None
    returncode: int | None = None
    diagnosis: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def duration(self) -> float | None:
        if self.started_at is None:
            return None
        end = self.ended_at if self.ended_at is not None else time.time()
        return end - self.started_at

    def as_dict(self) -> dict:
        data = asdict(self)
        data["duration_s"] = None if self.duration is None else round(self.duration, 2)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "JobRecord":
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in allowed})


class JobRegistry:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def job_path(self, case: str, job_id: str) -> Path:
        return self.settings.case_dir(case) / f"{JOB_PREFIX}{job_id}.json"

    def create(
        self,
        *,
        case: str,
        simulator: str,
        deck: Path,
        mode: str,
        timeout_s: float,
        cwd: Path,
        stdout_path: Path | None = None,
    ) -> JobRecord:
        job_id = uuid.uuid4().hex[:12]
        if stdout_path is None:
            stdout_path = cwd / "logs" / f"{job_id}.out"
        record = JobRecord(
            job_id=job_id,
            case=case,
            simulator=simulator,
            deck=str(deck),
            mode=mode,
            state="queued",
            cwd=str(cwd),
            stdout_path=str(stdout_path),
            timeout_s=timeout_s,
            created_at=time.time(),
        )
        self.save(record)
        return record

    def save(self, record: JobRecord) -> None:
        path = self.job_path(record.case, record.job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Windows 下并发写同一目标时，固定 .tmp 名会互相碰撞（WinError 32），
        # 因此每个写入者使用唯一的临时名，再原子替换
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            temporary.write_text(
                json.dumps(record.as_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise

    def get(self, job_id: str, case: str | None = None) -> JobRecord | None:
        if case:
            path = self.job_path(case, job_id)
            return self._load(path)
        root = self.settings.workspace_root
        if not root.is_dir():
            return None
        for path in root.rglob(f"{JOB_PREFIX}{job_id}.json"):
            record = self._load(path)
            if record is not None:
                return record
        return None

    def list(self, limit: int = 20) -> list[JobRecord]:
        root = self.settings.workspace_root
        if not root.is_dir():
            return []
        records = [
            record
            for path in root.rglob(f"{JOB_PREFIX}*.json")
            if (record := self._load(path)) is not None
        ]
        records.sort(key=lambda r: r.created_at, reverse=True)
        return records[:limit]

    @staticmethod
    def _load(path: Path) -> JobRecord | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        try:
            return JobRecord.from_dict(data)
        except TypeError:
            return None
