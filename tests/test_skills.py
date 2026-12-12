from __future__ import annotations

import importlib.util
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
        ("go atlas\nsolve ac freq=1e6\nquit\n", "require_reference", "R4"),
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


# ---------------------------------------------------------------- 结构与边界

def test_skill_files_exist() -> None:
    for name in (
        "COVERAGE.md",
        "silvaco-core/SKILL.md",
        "silvaco-core/references/gate.md",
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


def test_coverage_lists_the_five_validated_scenarios() -> None:
    text = (SKILLS / "COVERAGE.md").read_text(encoding="utf-8")
    for scenario in ("热氧化", "刻蚀", "CMP", "diode I-V", "MOS Id-Vg"):
        assert scenario in text
    assert "未验证" in text and "不支持" in text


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
