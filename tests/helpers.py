from __future__ import annotations

from pathlib import Path

import pytest


def write_sample(tmp_path: Path, name: str, text: str) -> Path:
    """写一个 latin-1 编码的临时样本文件。"""
    path = tmp_path / name
    path.write_text(text, encoding="latin-1")
    return path


def available_deckbuild_versions(examples_root: Path) -> list[str]:
    """返回示例库 ``deckbuild/`` 下实际存在的版本目录名。"""
    deckbuild = examples_root / "deckbuild"
    if not deckbuild.is_dir():
        return []
    return sorted(path.name for path in deckbuild.iterdir() if path.is_dir())


def require_example(
    examples_root: Path,
    version: str | tuple[str, ...],
    relative: str,
) -> Path:
    """按声明的版本（可多个，按序尝试）取示例 deck；缺失时 skip 并列出本机版本。"""
    versions = (version,) if isinstance(version, str) else tuple(version)
    for item in versions:
        path = examples_root / "deckbuild" / item / relative
        if path.is_file():
            return path
    local = ", ".join(available_deckbuild_versions(examples_root)) or "无"
    pytest.skip(
        f"示例库缺少 {relative}（声明版本 {', '.join(versions)}）；"
        f"示例库根 {examples_root}；本机 deckbuild 版本: {local}"
    )
