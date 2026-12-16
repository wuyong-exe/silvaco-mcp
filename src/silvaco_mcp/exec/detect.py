"""环境探测：安装根、版本、授权、算力。

授权判定**只读取文件结构**（行数、有无某类行），不读取、不返回任何
key 或 hostid 的具体内容。真正的"能不能跑"由 ``-h`` banner 的
产品状态表回答。
"""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..config import (
    CREATE_NO_WINDOW,
    LAUNCHER_NAME,
    Settings,
    load_settings,
    resolve_examples_root,
)

#: `<产品> : <状态>` 中可能出现状态词（不同产品大小写不同，统一小写比较）
STATUS_WORDS = frozenset(
    {
        "enabled",
        "not licensed",
        "license unavailable",
        "not requested",
        "1d enabled",
        "1d license unavailable",
        "not available in 1d",
    }
)

_VERSION_RE = re.compile(r"Version:\s+\S+\s+([0-9][0-9A-Za-z.]*)")
_HOST_RE = re.compile(r"Executing on host:\s*(\S+)")
_SFLM_RE = re.compile(r"Current SFLM Server:\s*(\S+)")
_PRODUCT_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9 .+_\-]*?)\s*:\s*(.+?)\s*$")
_VERSION_DIR_RE = re.compile(r"^[0-9][0-9A-Za-z.]*$")


@dataclass(frozen=True)
class Banner:
    """:command:`silvaco.exe <app> -h` 的输出摘要。"""

    ok: bool
    version: str | None = None
    products: dict[str, str] = field(default_factory=dict)
    host: str | None = None
    sflm_server: str | None = None
    error: str | None = None

    @property
    def licensed_products(self) -> tuple[str, ...]:
        return tuple(name for name, status in self.products.items() if status == "enabled")

    @property
    def unlicensed_products(self) -> tuple[str, ...]:
        return tuple(name for name, status in self.products.items() if status != "enabled")

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "version": self.version,
            "products": dict(sorted(self.products.items())),
            "licensed_count": len(self.licensed_products),
            "unlicensed": list(self.unlicensed_products),
            "host": self.host,
            "sflm_server": self.sflm_server,
            "error": self.error,
        }


@dataclass(frozen=True)
class LicenseInfo:
    path: Path | None
    model: str  # "local" | "floating" | "unknown"
    hostid_lines: int
    has_server_line: bool
    note: str | None = None

    def as_dict(self) -> dict:
        return {
            "path": str(self.path) if self.path else None,
            "model": self.model,
            "hostid_lines": self.hostid_lines,
            "has_server_line": self.has_server_line,
            "note": self.note,
        }


@dataclass(frozen=True)
class ResourceInfo:
    cpu_count: int | None
    memory_gb: float | None
    suggested_concurrency: int
    effective_concurrency: int = 2
    concurrency_reason: str = ""

    def as_dict(self) -> dict:
        return {
            "cpu_count": self.cpu_count,
            "memory_gb": self.memory_gb,
            "suggested_concurrency": self.suggested_concurrency,
            "effective_concurrency": self.effective_concurrency,
            "concurrency_reason": self.concurrency_reason,
        }


def resolve_concurrency(configured: int | None,
                        resources: ResourceInfo) -> tuple[int, str]:
    """并发决策（DESIGN.md §7.4）：显式配置优先，否则自动建议并封顶 2。

    返回 ``(生效值, 原因)``——原因随结果返回，让 agent 能解释排队。
    """
    if configured:
        return max(1, configured), f"配置: SILVACO_MAX_CONCURRENCY={configured}"
    value = min(resources.suggested_concurrency, 2)
    return value, (
        f"auto: 内存 {resources.memory_gb}GB、建议 {resources.suggested_concurrency}，"
        "按 §7.4 封顶 2（更高并发需显式配置）"
    )


@dataclass(frozen=True)
class SimulatorInfo:
    name: str
    versions: tuple[str, ...]
    executables: dict[str, Path]
    banner: Banner | None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "versions": list(self.versions),
            "executables": {k: str(v) for k, v in self.executables.items()},
            "banner": self.banner.as_dict() if self.banner else None,
        }


@dataclass(frozen=True)
class InstallInfo:
    root: Path | None
    launcher: Path | None
    simulators: dict[str, SimulatorInfo]
    license: LicenseInfo
    resources: ResourceInfo
    examples: Path | None = None
    examples_source: str | None = None
    issues: tuple[str, ...] = ()

    @property
    def available(self) -> bool:
        return self.launcher is not None and any(
            sim.banner and sim.banner.ok for sim in self.simulators.values()
        )

    def as_dict(self) -> dict:
        return {
            "root": str(self.root) if self.root else None,
            "launcher": str(self.launcher) if self.launcher else None,
            "available": self.available,
            "simulators": {k: v.as_dict() for k, v in self.simulators.items()},
            "license": self.license.as_dict(),
            "resources": self.resources.as_dict(),
            "examples": str(self.examples) if self.examples else None,
            "examples_source": self.examples_source,
            "issues": list(self.issues),
        }


def parse_banner(text: str) -> Banner:
    """从 ``-h`` 输出里抽取版本、产品状态、主机与 SFLM 服务器。"""
    version: str | None = None
    products: dict[str, str] = {}
    host: str | None = None
    sflm: str | None = None

    for line in text.splitlines():
        if version is None:
            match = _VERSION_RE.search(line)
            if match:
                version = match.group(1)
        if host is None:
            match = _HOST_RE.search(line)
            if match:
                host = match.group(1)
        if sflm is None:
            match = _SFLM_RE.search(line)
            if match:
                sflm = match.group(1)
        match = _PRODUCT_RE.match(line)
        if match:
            name, status = match.group(1).strip(), match.group(2).strip().lower()
            if status in STATUS_WORDS:
                products[name.upper()] = status

    return Banner(
        ok=bool(version or products),
        version=version,
        products=products,
        host=host,
        sflm_server=sflm,
    )


def _probe(launcher: Path, application: str, timeout: float) -> Banner:
    try:
        completed = subprocess.run(
            [str(launcher), application, "-h"],
            capture_output=True,
            text=True,
            encoding="latin-1",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return Banner(ok=False, error=f"{type(error).__name__}: {error}")

    output = (completed.stdout or "") + (completed.stderr or "")
    banner = parse_banner(output)
    if not banner.ok:
        return Banner(ok=False, error="banner 中未找到版本或产品状态")
    return banner


def scan_versions(application_lib: Path) -> tuple[tuple[str, ...], dict[str, Path]]:
    """扫描 ``lib/<app>/*`` 下的版本目录与对应可执行文件。"""
    if not application_lib.is_dir():
        return (), {}
    versions: list[str] = []
    executables: dict[str, Path] = {}
    app = application_lib.name
    for entry in application_lib.iterdir():
        if not entry.is_dir() or not _VERSION_DIR_RE.match(entry.name):
            continue
        versions.append(entry.name)
        candidate = entry / "x86-nt" / f"{app}.exe"
        if not candidate.is_file():
            candidate = entry / "x86_64-windows" / f"{app}.exe"
        if candidate.is_file():
            executables[entry.name] = candidate
    return tuple(sorted(versions, key=_version_key, reverse=True)), executables


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def read_license_info(root: Path) -> LicenseInfo:
    """只读判定授权形态，不返回任何密钥内容。"""
    path = root / "etc" / "license.lic"
    if not path.is_file():
        return LicenseInfo(path=None, model="unknown", hostid_lines=0,
                           has_server_line=False, note="未找到 etc/license.lic")

    hostid_lines = 0
    server_lines = 0
    try:
        with open(path, "r", encoding="latin-1", errors="replace") as source:
            for line in source:
                stripped = line.strip()
                upper = stripped.upper()
                if upper.startswith("LM_HOSTIDS"):
                    hostid_lines += 1
                elif upper.startswith("SERVER"):
                    server_lines += 1
    except OSError as error:
        return LicenseInfo(path=path, model="unknown", hostid_lines=0,
                           has_server_line=False, note=f"读取失败: {error}")

    if server_lines:
        model, note = "floating", "存在 SERVER 行，按浮动 license 处理"
    elif hostid_lines:
        model, note = "local", "存在 LM_HOSTIDS 且无 SERVER 行，按本机 node-locked 处理"
    else:
        model, note = "unknown", "未发现 SERVER 或 LM_HOSTIDS 行"
    return LicenseInfo(path=path, model=model, hostid_lines=hostid_lines,
                       has_server_line=bool(server_lines), note=note)


def read_resources() -> ResourceInfo:
    cpu = os.cpu_count()
    memory = _total_memory_gb()
    return ResourceInfo(cpu_count=cpu, memory_gb=memory,
                        suggested_concurrency=_suggest_concurrency(cpu, memory))


def _suggest_concurrency(cpu: int | None, memory_gb: float | None) -> int:
    """并发建议：内存是主要瓶颈（本机 32 核但只有 16 GB）。"""
    if memory_gb is None:
        by_memory = 2
    elif memory_gb < 12:
        by_memory = 1
    elif memory_gb < 24:
        by_memory = 2
    else:
        by_memory = 4
    by_cpu = max(1, (cpu or 4) // 4)
    return max(1, min(by_memory, by_cpu))


def _total_memory_gb() -> float | None:
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return round(status.ullTotalPhys / (1024 ** 3), 2)
        return None
    try:
        with open("/proc/meminfo", "r", encoding="ascii") as source:
            for line in source:
                if line.startswith("MemTotal:"):
                    kib = float(line.split()[1])
                    return round(kib / (1024 ** 2), 2)
    except OSError:
        return None
    return None


def _resolve_examples_issue(
    root: Path | None,
    issues: list[str],
) -> tuple[Path | None, str]:
    """解析示例库并写缺失提示（示例库是可选知识源，措辞不暗示安装损坏）。"""
    candidate, source = resolve_examples_root(install_root=root)
    if candidate is not None and candidate.is_dir():
        return candidate, source
    hint = "示例库是可选知识源：缺失不影响执行已有 deck；新写 deck 需按 R4 提供参考 deck"
    if source in ("arg", "env") and candidate is not None:
        issues.append(
            f"示例库路径不存在或不是目录: {candidate}（来源 {source}）；"
            f"请修正 SILVACO_EXAMPLES 或用 --root 指定；{hint}"
        )
        return None, source
    where = f"{root / 'examples'}" if root is not None else "常见安装路径"
    issues.append(
        f"未找到示例库（{where}）；可设置 SILVACO_EXAMPLES=<examples 根>；{hint}"
    )
    return None, "missing"


def detect_silvaco(
    settings: Settings | None = None,
    *,
    probe_banner: bool = True,
    timeout: float = 30.0,
) -> InstallInfo:
    """探测本机 Silvaco 安装。

    ``probe_banner=False`` 时只做文件系统扫描，不启动任何进程。
    """
    settings = settings or load_settings()
    base_resources = read_resources()
    effective, reason = resolve_concurrency(settings.max_concurrency, base_resources)
    resources = ResourceInfo(
        cpu_count=base_resources.cpu_count,
        memory_gb=base_resources.memory_gb,
        suggested_concurrency=base_resources.suggested_concurrency,
        effective_concurrency=effective,
        concurrency_reason=reason,
    )
    root = settings.install_root
    issues: list[str] = []
    examples, examples_source = _resolve_examples_issue(root, issues)

    if root is None:
        issues.insert(
            0,
            "未找到 Silvaco 安装根；请设置 SILVACO_HOME 或把安装放到常见路径",
        )
        return InstallInfo(
            root=None, launcher=None, simulators={},
            license=LicenseInfo(None, "unknown", 0, False, "未找到安装根"),
            resources=resources, examples=examples,
            examples_source=examples_source, issues=tuple(issues),
        )

    launcher = root / "exe" / LAUNCHER_NAME
    if not launcher.is_file():
        issues.append(f"安装根 {root} 下缺少 exe/{LAUNCHER_NAME}")

    simulators: dict[str, SimulatorInfo] = {}
    for name in ("atlas", "athena"):
        versions, executables = scan_versions(root / "lib" / name)
        if not versions:
            issues.append(f"lib/{name} 下没有版本目录")
        banner = None
        if probe_banner and launcher.is_file():
            banner = _probe(launcher, name, timeout)
            if not banner.ok:
                issues.append(f"{name} 的 -h 探测失败: {banner.error}")
        elif probe_banner:
            issues.append(f"缺少启动器，跳过 {name} 的 -h 探测")
        simulators[name] = SimulatorInfo(
            name=name, versions=versions, executables=executables, banner=banner
        )

    return InstallInfo(
        root=root,
        launcher=launcher if launcher.is_file() else None,
        simulators=simulators,
        license=read_license_info(root),
        resources=resources,
        examples=examples,
        examples_source=examples_source,
        issues=tuple(issues),
    )
