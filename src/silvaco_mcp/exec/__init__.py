"""执行层：探测、静态检查、作业运行、结果回读。

这一层负责"让 agent 的手够得着 Silvaco"，但仍不含物理判断。
"""

from __future__ import annotations

from .check import DeckReport, Issue, check_deck, first_go_target
from .detect import (
    Banner,
    InstallInfo,
    LicenseInfo,
    ResourceInfo,
    SimulatorInfo,
    detect_silvaco,
)

__all__ = [
    "Banner",
    "DeckReport",
    "InstallInfo",
    "Issue",
    "LicenseInfo",
    "ResourceInfo",
    "SimulatorInfo",
    "check_deck",
    "detect_silvaco",
    "first_go_target",
]
