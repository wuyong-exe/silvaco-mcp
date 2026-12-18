"""探针记录关联（probe_of）：API / CLI / MCP schema。"""

from __future__ import annotations

import asyncio
import types
from pathlib import Path

from silvaco_mcp import cli
from silvaco_mcp.config import Settings
from silvaco_mcp.exec import api
from silvaco_mcp.exec.api import run_deck
from silvaco_mcp.exec.jobs import JobRegistry
from silvaco_mcp.exec.record import RecordStore, sha256_of
from silvaco_mcp.server import mcp


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        install_root=None,
        workspace_root=tmp_path / "cases",
        max_concurrency=1,
        job_timeout_s=5.0,
        max_retries=0,
    )


def _install_fakes(monkeypatch, tmp_path: Path) -> None:
    install = types.SimpleNamespace(
        launcher=tmp_path / "fake-silvaco.exe",
        resources=object(),
        issues=(),
    )
    monkeypatch.setattr(
        api, "detect_silvaco",
        lambda settings, probe_banner=False: install,
    )

    class FakeRunner:
        def __init__(self, settings: Settings) -> None:
            self.max_concurrency = 1
            self.registry = JobRegistry(settings)

        def submit(self, record, command) -> None:
            record.state = "done"
            self.registry.save(record)

    monkeypatch.setattr(
        api, "_runner",
        lambda settings, resources=None: (FakeRunner(settings), "test"),
    )


def test_run_deck_probe_of_job_id(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    _install_fakes(monkeypatch, tmp_path)
    payload = run_deck(
        deck_text="go atlas\nsolve init\nquit\n",
        case="probe",
        mode="probe",
        probe_of="full-job-123",
        settings=settings,
    )
    assert payload["ok"], payload
    assert payload["job"]["mode"] == "probe"
    assert payload["record"]["probe_of"] == "full-job-123"
    store = RecordStore(settings.workspace_root)
    stored = store.get_by_job(payload["job"]["job_id"], case=payload["case"])
    assert stored is not None
    assert stored.probe_of == "full-job-123"


def test_run_deck_probe_of_deck_sha_and_deck_unchanged(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    _install_fakes(monkeypatch, tmp_path)
    text = "go atlas\nsolve init\nquit\n"
    deck = tmp_path / "full.in"
    deck.write_text(text, encoding="latin-1")
    full_sha = sha256_of(deck)
    assert full_sha is not None

    payload = run_deck(
        deck_path=str(deck),
        case="probe-sha",
        mode="probe",
        probe_of=full_sha,
        settings=settings,
    )
    assert payload["ok"], payload
    assert payload["record"]["probe_of"] == full_sha
    # mode 只是标签：MCP 不改写 deck（源文件与提交副本内容一致）
    assert deck.read_text(encoding="latin-1") == text
    staged = Path(payload["job"]["deck"])
    assert staged.read_text(encoding="latin-1") == text


def test_run_deck_probe_without_probe_of_is_none(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    _install_fakes(monkeypatch, tmp_path)
    payload = run_deck(
        deck_text="go atlas\nsolve init\nquit\n",
        case="probe-none",
        mode="probe",
        settings=settings,
    )
    assert payload["ok"], payload
    assert payload["record"]["probe_of"] is None


def test_cli_run_accepts_probe_of(tmp_path: Path, monkeypatch) -> None:
    deck = tmp_path / "probe.in"
    deck.write_text("go atlas\nsolve init\nquit\n", encoding="latin-1")
    captured: dict = {}

    def fake_submit(**kwargs):
        captured.update(kwargs)
        return {"ok": True}

    monkeypatch.setattr(cli, "submit_deck", fake_submit)
    code = cli.main([
        "run", str(deck), "--case", "probe", "--mode", "probe",
        "--probe-of", "full-sha-or-job", "--json",
    ])
    assert code == 0
    assert captured["mode"] == "probe"
    assert captured["probe_of"] == "full-sha-or-job"


def test_mcp_run_deck_schema_has_probe_of() -> None:
    tools = asyncio.run(mcp.list_tools())
    tool = next(item for item in tools if item.name == "run_deck")
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", {})
    assert "probe_of" in (schema.get("properties") or {})
