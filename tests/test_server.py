from __future__ import annotations

import asyncio

from silvaco_mcp import __version__
from silvaco_mcp.server import mcp

EXPECTED_TOOLS = {
    "detect_silvaco",
    "check_deck",
    "run_deck",
    "get_job_status",
    "cancel_job",
    "read_results",
    "record_values",
    "plan_sweep",
    "run_sweep",
    "surface_profile",
    "sweep_results",
}


def test_server_reports_package_version() -> None:
    """握手里的 serverInfo.version 必须是本服务版本，而不是 mcp SDK 版本。"""
    options = mcp._mcp_server.create_initialization_options()
    assert options.server_version == __version__


def test_expected_tools_are_registered() -> None:
    tools = asyncio.run(mcp.list_tools())
    names = {tool.name for tool in tools}
    assert EXPECTED_TOOLS <= names


def test_tool_descriptions_are_present() -> None:
    tools = asyncio.run(mcp.list_tools())
    for tool in tools:
        if tool.name in EXPECTED_TOOLS:
            assert tool.description and len(tool.description) > 10, tool.name


def test_resources_are_registered() -> None:
    resources = asyncio.run(mcp.list_resources())
    uris = {str(resource.uri) for resource in resources}
    assert "silvaco://install" in uris
    assert "silvaco://config" in uris


def test_check_deck_tool_callable(tmp_path) -> None:
    deck = tmp_path / "x.in"
    deck.write_text("go atlas\nmesh\nregion num=1 silicon\nsolve init\nquit\n",
                    encoding="latin-1")
    content = asyncio.run(mcp.call_tool("check_deck", {"path": str(deck)}))
    # FastMCP 返回 (content, structured)；这里只断言调用成功且有结果
    assert content
