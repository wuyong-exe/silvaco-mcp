from __future__ import annotations

from pathlib import Path


def write_sample(tmp_path: Path, name: str, text: str) -> Path:
    """写一个 latin-1 编码的临时样本文件。"""
    path = tmp_path / name
    path.write_text(text, encoding="latin-1")
    return path
