from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "silvaco-core" / "scripts"
SKILLS = REPO / "skills"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


classify_request = _load("classify_request")
find_examples = _load("find_examples")


# ---------------------------------------------------------------- gate

@pytest.mark.parametrize(
    "text, action, script",
    [
        ("go devedit\nmesh\nquit\n", "reject", "R1"),
        ("go athena\nextract name=tox\nquit\n", "reject", "R2"),
        ("go athena\nloop steps=3\nassign name=x n=1\nl.end\nquit\n",
         "reject", "R3"),
        ("go athena\nimplant boron dose=1e13 energy=30\nquit\n",
         "require_reference", "R4"),
        ("go atlas\nsolve ac freq=1e6\nquit\n", "allow", None),
        ("go atlas\nsolve tran tstep=1e-9\nquit\n", "allow", None),
        ("go atlas\nmesh three.d\nz.mesh l=0 spacing=0.1\nquit\n",
         "allow", None),
        ("go atlas\nmesh\nquit\ngo athena\nquit\n", "reject", "R6"),
        ("go atlas\nmesh\nregion num=1 silicon\nsolve init\nquit\n",
         "allow", None),
    ],
)
def test_gate_actions(text: str, action: str, script: str | None) -> None:
    result = classify_request.classify(text)
    assert result["action"] == action, result
    assert result.get("script") == script, result


def test_gate_extract_vt_is_covered_by_recipe() -> None:
    result = classify_request.classify("go athena\nextract name=vt\nquit\n")
    assert result["action"] == "allow"
    assert any("extract 用配方替代" in warning for warning in result["warnings"])


def test_gate_reports_uncovered_extract_metrics() -> None:
    result = classify_request.classify("go athena\nextract name=tox\nquit\n")
    assert result["uncovered"] == ["tox"]
    assert "tox" not in result["covered"]


def test_gate_pipeline_athena_atlas_is_allowed() -> None:
    result = classify_request.classify(
        "go athena\ninitial\ngo atlas\nsolve init\nquit\n"
    )
    assert result["action"] == "allow"
    assert any("pipeline" in warning for warning in result["warnings"])


# ---------------------------------------------------------------- examples

def _corpus(tmp_path: Path) -> Path:
    root = tmp_path / "examples"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir()
    (root / "a" / "polish.in").write_text(
        "go athena\npolish machine=cmp time=1 minute\nquit\n", encoding="latin-1"
    )
    (root / "a" / "implant.in").write_text(
        "go athena\nimplant boron dose=1e13\nquit\n", encoding="latin-1"
    )
    (root / "b" / "device.in").write_text(
        "go atlas\nmesh\nsolve init\nquit\n", encoding="latin-1"
    )
    return root


def test_find_examples_by_solver(tmp_path: Path) -> None:
    results = find_examples.search(_corpus(tmp_path), solver="athena")
    assert {Path(item["path"]).name for item in results} == {"polish.in", "implant.in"}


def test_find_examples_by_statement_and_keyword(tmp_path: Path) -> None:
    root = _corpus(tmp_path)
    by_statement = find_examples.search(root, solver="athena", statements=("polish",))
    assert [Path(item["path"]).name for item in by_statement] == ["polish.in"]
    by_keyword = find_examples.search(root, keyword="boron")
    assert [Path(item["path"]).name for item in by_keyword] == ["implant.in"]


def test_find_examples_limit(tmp_path: Path) -> None:
    results = find_examples.search(_corpus(tmp_path), limit=1)
    assert len(results) == 1


def test_find_examples_cli_missing_library(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "missing"
    code = find_examples.main(["--root", str(missing)])
    captured = capsys.readouterr()
    assert code == 2
    payload = json.loads(captured.out)
    assert payload["root"] == str(missing)
    assert payload["root_source"] == "arg"
    assert payload["results"] == []
    assert "示例库路径不存在" in captured.err
    assert "SILVACO_EXAMPLES" in captured.err


def test_find_examples_cli_no_match_is_not_missing(tmp_path: Path, capsys) -> None:
    root = _corpus(tmp_path)
    code = find_examples.main(["--root", str(root), "--keyword", "no-such-token"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["root"] == str(root)
    assert payload["root_source"] == "arg"
    assert payload["results"] == []
    assert "未匹配" in captured.err


def test_find_examples_cli_match_payload(tmp_path: Path, capsys) -> None:
    root = _corpus(tmp_path)
    code = find_examples.main(["--root", str(root), "--solver", "athena"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["root"] == str(root)
    assert payload["root_source"] == "arg"
    names = {Path(item["path"]).name for item in payload["results"]}
    assert names == {"polish.in", "implant.in"}


def test_find_examples_cli_env_source(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _corpus(tmp_path)
    monkeypatch.setenv("SILVACO_EXAMPLES", str(root))
    code = find_examples.main(["--solver", "atlas"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["root_source"] == "env"
    assert [Path(item["path"]).name for item in payload["results"]] == ["device.in"]


def test_require_example_reports_local_versions(tmp_path: Path) -> None:
    from helpers import require_example

    examples = tmp_path / "examples"
    deck = (
        examples / "deckbuild" / "4.2.5.R" / "diode" / "diodeex01"
        / "diodeex01.in"
    )
    deck.parent.mkdir(parents=True)
    deck.write_text("go atlas\n", encoding="latin-1")
    assert require_example(
        examples, "4.2.5.R", "diode/diodeex01/diodeex01.in"
    ) == deck
    with pytest.raises(BaseException) as info:
        require_example(examples, "4.2.0.R", "diode/diodeex01/diodeex01.in")
    message = str(info.value)
    assert "4.2.0.R" in message and "4.2.5.R" in message


# ---------------------------------------------------------------- 结构与边界

def test_skill_files_exist() -> None:
    for name in (
        "COVERAGE.md",
        "silvaco-core/SKILL.md",
        "silvaco-core/references/gate.md",
        "silvaco-core/references/probe-and-degrade.md",
        "silvaco-athena-process/SKILL.md",
        "silvaco-atlas-dc/SKILL.md",
        "silvaco-pipeline/SKILL.md",
    ):
        assert (SKILLS / name).is_file(), name


def test_skill_frontmatter_has_name_and_description() -> None:
    for path in SKILLS.glob("*/SKILL.md"):
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), path
        head = text.split("---", 2)[1]
        assert "name:" in head and "description:" in head, path


def test_coverage_lists_validated_and_read_verified_scenarios() -> None:
    """COVERAGE 至少包含 5 个基础已验证场景，并登记读取已验证档。"""
    text = (SKILLS / "COVERAGE.md").read_text(encoding="utf-8")
    for scenario in ("热氧化", "刻蚀", "CMP", "diode I-V", "MOS Id-Vg"):
        assert scenario in text
    assert "未验证" in text and "不支持" in text
    assert "读取已验证" in text
    assert ".exp" in text
    assert "只有 5 个" not in text


def test_gate_composite_reports_secondary_hits() -> None:
    """复合闸门：loop 拒绝时，同时命中的 implant 要一并告知。"""
    result = classify_request.classify(
        "go athena\nloop steps=3\nassign name=d n=1e13\nimplant boron dose=1e13\nl.end\nquit\n"
    )
    assert result["action"] == "reject"
    assert result["script"] == "R3"
    assert "implant" in result.get("also_unverified", [])
    assert any("同时含未验证领域" in warning for warning in result["warnings"])


def test_gate_structural_gate_precedes_statement_gate() -> None:
    """判定顺序：段序（G4）先于语句（G2）。"""
    result = classify_request.classify(
        "go atlas\nsolve init\nquit\ngo athena\nloop steps=2\nl.end\nquit\n"
    )
    assert result["action"] == "reject"
    assert result["gate"] == "G4"
    assert result["script"] == "R6"


def test_gate_r6_wording_exists() -> None:
    text = (SKILLS / "silvaco-core" / "references" / "gate.md").read_text(encoding="utf-8")
    assert "R6 段序不支持" in text
    assert "reject 的边界" in text
    assert "两个工具都要跑" in text


def test_gate_g4_rejection_also_reports_unverified_domains() -> None:
    """G4 拒绝时也要一并告知同时命中的未验证领域（核查可选打磨项）。"""
    result = classify_request.classify(
        "go atlas\nsolve init\nquit\n"
        "go athena\nimplant boron dose=1e13\nquit\n"
    )
    assert result["action"] == "reject"
    assert result["gate"] == "G4"
    assert result["script"] == "R6"
    assert "implant" in result.get("also_unverified", [])
    assert any("同时含未验证领域" in warning for warning in result["warnings"])


def test_gate_read_verified_allow_with_warnings() -> None:
    """AC / 瞬态 / 3D：allow + warning（不硬拒读取路径，但新写 deck 仍 R4）。"""
    cases = {
        "go atlas\nsolve ac freq=1e6\nquit\n": (
            "ac", ("读取已验证", "新写 deck 仍需参考 deck")),
        "go atlas\nsolve tran tstep=1e-9\nquit\n": (
            "transient", ("读取已验证", "新写 deck 仍需参考 deck")),
        "go atlas\nsolve dt=1e-6 tfinal=0.001\nquit\n": (
            "transient", ("读取已验证", "新写 deck 仍需参考 deck")),
        "go atlas\nsolve ramp=1 ramptime=1e-9 tstop=10e-9 tstep=1e-12\nquit\n": (
            "transient", ("读取已验证", "新写 deck 仍需参考 deck")),
        "go atlas\nmesh three.d\nz.mesh l=0 spacing=0.1\nquit\n": (
            "3d", ("读取已验证", "新写 deck 仍需参考 deck",
                   "按 z 层切片出图", "不做体渲染", "surface_profile 显式拒绝")),
    }
    for text, (feature, expected) in cases.items():
        result = classify_request.classify(text)
        assert result["action"] == "allow", result
        assert result["script"] is None
        assert result.get("read_verified") == [feature], result
        joined = "\n".join(result["warnings"])
        for fragment in expected:
            assert fragment in joined, (feature, joined)


def test_gate_transient_time_keywords_ignore_comments() -> None:
    """时间步进关键字在非注释行触发瞬态读取已验证；注释行不触发。"""
    result = classify_request.classify(
        "go atlas\nsolve init\n# tstep=1e-9 tfinal=1e-6\nquit\n"
    )
    assert result["action"] == "allow"
    assert result.get("read_verified") is None, result


def test_gate_unverified_domains_still_require_reference() -> None:
    """反向检查：beam / thermal / optical / mixedmode 不得被误放行。"""
    decks = {
        "beam": "go atlas\nbeam x=1\nquit\n",
        "thermal": "go atlas\nthermal\nquit\n",
        "optical": "go atlas\noptical\nquit\n",
        "mixedmode": "go atlas\nmixedmode\nquit\n",
    }
    for feature, text in decks.items():
        result = classify_request.classify(text)
        assert result["action"] == "require_reference", (feature, result)
        assert result["script"] == "R4", (feature, result)
        assert feature in result.get("unverified_features", []), (feature, result)


GATE_MD_TOKENS = {
    "implant": ["implant"],
    "lithography": ["illumination", "layout", "image", "projection", "pupil.filter"],
    "stress": ["stress"],
    "beam": ["beam"],
    "thermal": ["thermal"],
    "optical": ["optical"],
    "mixedmode": ["mixedmode"],
}


def _gate_md_g3_section() -> str:
    text = (SKILLS / "silvaco-core" / "references" / "gate.md").read_text(
        encoding="utf-8"
    )
    start = text.index("### G3 未验证特征")
    tail = text[start:]
    end = tail.find("\n## ")
    return tail[:end] if end != -1 else tail


def _token_re(token: str) -> str:
    return r"(?i)(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])"


def test_3d_slice_docs_synced() -> None:
    structures = (
        SKILLS / "silvaco-core" / "references" / "structures.md"
    ).read_text(encoding="utf-8")
    assert "slice-materials-z<n>.png" in structures
    assert "slice-field-z<n>.png" in structures
    assert "材料图可能每层相同" in structures
    assert "不做体渲染/等值面/表面指标" in structures
    coverage = (SKILLS / "COVERAGE.md").read_text(encoding="utf-8")
    assert "按 z 层切片出图" in coverage
    assert "读取已验证（部分支持）" in coverage
    gate = (
        SKILLS / "silvaco-core" / "references" / "gate.md"
    ).read_text(encoding="utf-8")
    assert "按 z 层切片出图" in gate


def test_probe_and_degrade_docs_and_coverage() -> None:
    """探针/受控退化规程落地（DESIGN §3.3/§3.6）：关键词与 COVERAGE 登记。"""
    probe = (
        SKILLS / "silvaco-core" / "references" / "probe-and-degrade.md"
    ).read_text(encoding="utf-8")
    for keyword in (
        "探针", "只证明", "不证明", "探针不证明物理可信度",
        "每次只改一个变量", "关复杂模型", "GUMMEL", "减小偏压步长", "粗网格",
        "不得自动重复同一 deck", "probe_of", "job_id", "sha256",
        "silvaco-convergence-debugging",
    ):
        assert keyword in probe, keyword

    coverage = (SKILLS / "COVERAGE.md").read_text(encoding="utf-8")
    assert "探针（cheap proxy）" in coverage
    assert "受控退化（收敛排错）" in coverage
    assert "规程已落地" in coverage

    workflow = (
        SKILLS / "silvaco-core" / "references" / "workflow.md"
    ).read_text(encoding="utf-8")
    assert "probe-and-degrade.md" in workflow
    evidence = (
        SKILLS / "silvaco-core" / "references" / "evidence.md"
    ).read_text(encoding="utf-8")
    assert "probe_of" in evidence
    assert "不证明物理可信度" in evidence


def test_gate_md_and_script_unverified_lists_agree() -> None:
    """双向一致性：脚本 UNVERIFIED key ↔ gate.md G3 段特征词。"""
    script_keys = {*classify_request.ATHENA_UNVERIFIED, *classify_request.ATLAS_UNVERIFIED}
    assert set(GATE_MD_TOKENS) == script_keys
    assert set(classify_request.ATLAS_READ_VERIFIED) == {"ac", "transient", "3d"}

    section = _gate_md_g3_section()
    for key, tokens in GATE_MD_TOKENS.items():
        for token in tokens:
            assert re.search(_token_re(token), section), (
                f"gate.md G3 段缺脚本 key {key} 的特征词 {token}"
            )
    for token in ("ac", "transient", "three.d", "z.mesh", ".exp"):
        assert not re.search(_token_re(token), section), (
            f"gate.md G3 段仍含已移出/读取已验证的特征词 {token}"
        )
