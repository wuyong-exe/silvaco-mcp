from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.config import Settings
from silvaco_mcp.exec.detect import (
    parse_banner,
    read_license_info,
    read_resources,
    scan_versions,
    detect_silvaco,
)

ATLAS_BANNER = """
                                 A T L A S

              Version:  atlas 5.30.0.R (Wed May 13 17:58:02 PDT 2020)

                    ATLAS                           : enabled
                    BLAZE                           : enabled
                    LED                             : not licensed
"""

ATHENA_BANNER = """
                                A T H E N A

              Version:  athena 5.22.3.R (Thu Jan  1 00:00:00 PST 2020)

                    ATHENA                          : Enabled
                    ELITE                           : Not Licensed
                    OPTOLITH                        : License Unavailable
                    SSUPREM4                        : Not Requested
"""

FULL_BANNER = ATLAS_BANNER + """
                Fri Nov 13 14:43:43 2026
                Executing on host: TESTHOST
                Current SFLM Server: TESTHOST:3162/
"""


def test_parse_atlas_banner() -> None:
    banner = parse_banner(ATLAS_BANNER)
    assert banner.ok
    assert banner.version == "5.30.0.R"
    assert banner.products["ATLAS"] == "enabled"
    assert banner.products["LED"] == "not licensed"
    assert banner.licensed_products == ("ATLAS", "BLAZE")
    assert banner.unlicensed_products == ("LED",)


def test_parse_athena_banner_is_case_insensitive() -> None:
    banner = parse_banner(ATHENA_BANNER)
    assert banner.version == "5.22.3.R"
    assert banner.products["ATHENA"] == "enabled"
    assert banner.products["ELITE"] == "not licensed"
    assert banner.products["OPTOLITH"] == "license unavailable"
    assert banner.products["SSUPREM4"] == "not requested"


def test_parse_banner_extracts_host_and_server() -> None:
    banner = parse_banner(FULL_BANNER)
    assert banner.host == "TESTHOST"
    assert banner.sflm_server == "TESTHOST:3162/"


def test_parse_banner_without_content_is_not_ok() -> None:
    banner = parse_banner("nothing useful here")
    assert not banner.ok


def test_scan_versions(tmp_path: Path) -> None:
    for version in ("5.22.1.R", "5.30.0.R"):
        exe = tmp_path / "atlas" / version / "x86-nt" / "atlas.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
    versions, executables = scan_versions(tmp_path / "atlas")
    assert versions == ("5.30.0.R", "5.22.1.R")
    assert set(executables) == {"5.22.1.R", "5.30.0.R"}


def test_scan_versions_missing_dir(tmp_path: Path) -> None:
    assert scan_versions(tmp_path / "nope") == ((), {})


def test_license_local(tmp_path: Path) -> None:
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "license.lic").write_text(
        "LM_HOSTIDS HOST-1234\nNL_HOSTIDS\n", encoding="latin-1"
    )
    info = read_license_info(tmp_path)
    assert info.model == "local"
    assert info.hostid_lines == 1
    assert not info.has_server_line


def test_license_floating(tmp_path: Path) -> None:
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "license.lic").write_text(
        "SERVER lic.example.com 001122334455 3162\n", encoding="latin-1"
    )
    info = read_license_info(tmp_path)
    assert info.model == "floating"
    assert info.has_server_line


def test_license_absent(tmp_path: Path) -> None:
    info = read_license_info(tmp_path)
    assert info.model == "unknown"
    assert info.note and "license.lic" in info.note


def test_read_resources() -> None:
    info = read_resources()
    assert info.suggested_concurrency >= 1


def test_detect_without_probe(tmp_path: Path) -> None:
    """probe_banner=False 时不启动任何进程，只做文件扫描。"""
    exe = tmp_path / "exe" / "silvaco.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    version_dir = tmp_path / "lib" / "atlas" / "5.30.0.R" / "x86-nt"
    version_dir.mkdir(parents=True)
    (version_dir / "atlas.exe").write_bytes(b"MZ")

    settings = Settings(install_root=tmp_path, workspace_root=tmp_path / "cases")
    info = detect_silvaco(settings, probe_banner=False)
    assert info.root == tmp_path
    assert info.launcher == exe
    assert info.simulators["atlas"].versions == ("5.30.0.R",)
    assert info.simulators["athena"].versions == ()
    assert info.examples is None


def test_detect_missing_install() -> None:
    settings = Settings(install_root=None, workspace_root=Path("cases"))
    info = detect_silvaco(settings, probe_banner=False)
    assert not info.available
    assert info.issues


@pytest.mark.silvaco
def test_detect_real_machine() -> None:
    info = detect_silvaco()
    if not info.available:
        pytest.skip("本机未找到可用的 Silvaco 安装")

    assert info.license.model in {"local", "floating"}
    atlas = info.simulators["atlas"]
    assert atlas.banner and atlas.banner.ok
    assert atlas.banner.products.get("ATLAS") == "enabled"
    assert atlas.versions
    assert info.resources.cpu_count and info.resources.cpu_count >= 1
