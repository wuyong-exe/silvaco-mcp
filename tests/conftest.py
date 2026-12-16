from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.config import find_install_root, resolve_examples_root

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def install_root() -> Path:
    """Silvaco 安装根：SILVACO_HOME > 常见路径探测；缺失时清晰 skip。"""
    root = find_install_root()
    if root is None:
        pytest.skip(
            "未找到 Silvaco 安装根；设置 SILVACO_HOME=<安装根> 后重跑 silvaco 测试"
        )
    return root


@pytest.fixture(scope="session")
def examples_root() -> Path:
    """示例库根：SILVACO_EXAMPLES > SILVACO_HOME/examples > 探测；缺失时清晰 skip。"""
    path, _source = resolve_examples_root()
    if path is None or not path.is_dir():
        pytest.skip(
            "未找到 Silvaco 示例库；设置 SILVACO_EXAMPLES=<examples 根>"
            "（或 SILVACO_HOME=<安装根>）后重跑"
        )
    return path
