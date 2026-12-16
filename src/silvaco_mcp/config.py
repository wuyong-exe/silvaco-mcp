"""运行配置。

所有可变项都通过环境变量覆盖，不在代码里写死机器相关的路径。

| 环境变量 | 含义 | 默认 |
|---|---|---|
| `SILVACO_HOME` | 安装根目录 | 常见路径探测 |
| `SILVACO_EXAMPLES` | 示例库根（`examples` 目录） | `<安装根>/examples` 或自动探测 |
| `SILVACO_WORKSPACE` | 案例工作区根 | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | 并发仿真数 | `2` |
| `SILVACO_JOB_TIMEOUT` | 单任务超时（秒） | `3600` |
| `SILVACO_MAX_RETRIES` | 同一 deck 的重试上限 | `2` |
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: Windows 下启动控制台程序时避免弹出窗口
CREATE_NO_WINDOW = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
)

#: 探测安装根目录时的候选（仅作为兜底，优先用环境变量）
INSTALL_CANDIDATES: tuple[str, ...] = (
    r"C:\sedatools",
    r"C:\Silvaco",
    r"C:\Program Files\Silvaco",
    "/opt/silvaco",
    "/usr/local/silvaco",
)

LAUNCHER_NAME = "silvaco.exe"


@dataclass(frozen=True)
class Settings:
    install_root: Path | None
    workspace_root: Path
    #: None = 自动（建议值封顶 2，见 §7.4）；显式配置时优先于自动建议
    max_concurrency: int | None = None
    job_timeout_s: float = 3600.0
    #: 仅用于基础设施错误（进程启动失败）的重试上限；
    #: 求解/收敛失败不自动重试，必须走受控退化实验（§3.6/§7.4）
    max_retries: int = 2

    @property
    def launcher(self) -> Path | None:
        if self.install_root is None:
            return None
        candidate = self.install_root / "exe" / LAUNCHER_NAME
        return candidate if candidate.is_file() else None

    def case_dir(self, name: str) -> Path:
        return self.workspace_root / name

    def sweep_dir(self, sweep_id: str) -> Path:
        return self.workspace_root / "sweeps" / sweep_id


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_int_or_none(name: str) -> int | None:
    raw = os.environ.get(name)
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def find_install_root() -> Path | None:
    """按 环境变量 → 候选路径 的顺序定位 Silvaco 安装根。"""
    override = os.environ.get("SILVACO_HOME")
    if override:
        path = Path(override)
        return path if path.is_dir() else None
    for candidate in INSTALL_CANDIDATES:
        path = Path(candidate)
        if (path / "exe" / LAUNCHER_NAME).is_file():
            return path
    return None


def resolve_examples_root(
    explicit: str | Path | None = None,
    *,
    install_root: Path | None = None,
) -> tuple[Path | None, str]:
    """解析 Silvaco 示例库根（``examples`` 目录），返回 ``(候选路径, 来源)``。

    优先级：显式参数 > ``SILVACO_EXAMPLES`` > ``<安装根>/examples``（推导）
    > 常见安装根自动探测。来源取值：``arg`` / ``env`` / ``derived`` /
    ``probed`` / ``missing``。

    显式参数或环境变量指向的路径不存在时仍返回该候选与来源，便于报告配置错误；
    调用方用 ``path.is_dir()`` 判断是否可用。示例库是可选知识源，缺失不影响
    执行已有 deck（新写 deck 需按 R4 提供参考 deck）。
    """
    if explicit is not None:
        return Path(explicit), "arg"
    env_value = os.environ.get("SILVACO_EXAMPLES")
    if env_value:
        return Path(env_value), "env"
    root = install_root
    source = "derived"
    if root is None:
        env_home = os.environ.get("SILVACO_HOME")
        if env_home:
            root = Path(env_home)
        else:
            root = find_install_root()
            source = "probed"
    if root is not None:
        candidate = root / "examples"
        if candidate.is_dir():
            return candidate, source
    return None, "missing"


def load_settings() -> Settings:
    workspace_raw = os.environ.get("SILVACO_WORKSPACE")
    workspace = Path(workspace_raw) if workspace_raw else Path.cwd() / "cases"
    return Settings(
        install_root=find_install_root(),
        workspace_root=workspace,
        max_concurrency=_env_int_or_none("SILVACO_MAX_CONCURRENCY"),
        job_timeout_s=_env_float("SILVACO_JOB_TIMEOUT", 3600.0),
        max_retries=_env_int("SILVACO_MAX_RETRIES", 2),
    )
