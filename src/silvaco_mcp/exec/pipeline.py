"""跨求解器分段执行：ExecutionPlan 的纯规划层。

设计见 DESIGN.md §7.6（v0.6.2）。核心约束：

- **分段是声明式变换**：注入行（DeckBuild auto-interface 的显式化）在
  ``transformations`` 里逐处记录，原版 deck 原文与 hash 照常入链
- **白名单**：仅 `athena → atlas` 两段；跨段变量/loop/`$"var"` 一律拒绝
- 编排（串行执行、交接复制）在 :mod:`silvaco_mcp.exec.api`，避免循环依赖
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Settings
from .check import SUPPORTED_SIMULATORS, parse_statements
from .workspace import slugify

_PIPELINE_ORDER = ("athena", "atlas")
_RISKY_KEYWORDS = frozenset({"set", "loop", "assign", "l.end"})
_VAR_REF = re.compile(r"\$[\"'][A-Za-z_][\w.]*[\"']")
#: atlas 段加载 athena 结构的标准语法（语料 102/275）：mesh infile= / mesh inf=
_MESH_LOAD = re.compile(
    r"^\s*mesh\s+(?:infile|inf)\s*=\s*[\"']?([^\s\"']+)",
    re.IGNORECASE | re.MULTILINE,
)
#: athena 段落盘结构：structure outfile= / struct outfile= / structure outf=
_STRUCTURE_OUT = re.compile(
    r"^\s*(?:structure|struct)\b[^\n]*?\boutfile\s*=\s*[\"']?([^\s\"']+)|"
    r"^\s*(?:structure|struct)\b[^\n]*?\boutf\s*=\s*[\"']?([^\s\"']+)",
    re.IGNORECASE | re.MULTILINE,
)
#: save outf=（athena 与 atlas 通用）
_SAVE_OUT = re.compile(
    r"^\s*save\b[^\n]*?\boutf\s*=\s*[\"']?([^\s\"']+)", re.IGNORECASE
)


@dataclass
class Transformation:
    kind: str
    at_line: int | None
    original: str | None
    injected: str
    reason: str

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "at_line": self.at_line,
            "original": self.original, "injected": self.injected,
            "reason": self.reason,
        }


@dataclass
class Section:
    index: int
    simulator: str
    text: str                  # 注入后的段文本（最终执行的 deck）
    original_text: str         # 原始段文本（切分所得，未注入）
    go_line: int
    transformations: list[Transformation] = field(default_factory=list)
    produces: tuple[str, ...] = ()
    consumes: tuple[str, ...] = ()
    deck_path: Path | None = None


@dataclass
class PipelinePlan:
    case: str
    original_sha256: str
    sections: list[Section]
    handoff: str                # "explicit" | "injected"
    handoff_file: str
    limitations: list[str]
    issues: list[str] = field(default_factory=list)
    dir: Path | None = None

    def as_dict(self) -> dict:
        return {
            "case": self.case,
            "original_sha256": self.original_sha256,
            "handoff": self.handoff,
            "handoff_file": self.handoff_file,
            "limitations": list(self.limitations),
            "issues": list(self.issues),
            "sections": [
                {
                    "index": s.index,
                    "simulator": s.simulator,
                    "deck_path": str(s.deck_path) if s.deck_path else None,
                    "deck_sha256": (sha256_of_file(s.deck_path)
                                    if s.deck_path else sha256_of_text(s.text)),
                    "produces": list(s.produces),
                    "consumes": list(s.consumes),
                    "transformations": [t.as_dict() for t in s.transformations],
                }
                for s in self.sections
            ],
        }


def sha256_of_file(path: Path | None) -> str | None:
    return sha256_of(path) if path else None


def sha256_of_text(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_of(path: Path) -> str | None:
    from .record import sha256_of as _sha

    return _sha(path)


def split_deck(text: str) -> list[Section]:
    """按 `go` 边界切段（不做可执行性判断）。"""
    statements, _ = parse_statements(text)
    lines = text.splitlines()

    go_positions: list[tuple[int, str]] = []
    for statement in statements:
        parts = statement.text.split()
        if parts and parts[0].lower() == "go" and len(parts) > 1:
            go_positions.append((statement.line, parts[1].lower()))
    if not go_positions:
        return []

    sections = []
    for index, (line_no, target) in enumerate(go_positions):
        start = line_no
        end = go_positions[index + 1][0] - 1 if index + 1 < len(go_positions) else len(lines)
        body = "\n".join(lines[start - 1:end])
        sections.append(Section(
            index=index, simulator=target,
            text=body, original_text=body,
            go_line=line_no,
        ))
    return sections


def evaluate_split(text: str) -> tuple[list[Section], list[str], list[str]]:
    """切段并做可执行性校验。返回 (sections, issues, limitations)。"""
    sections = split_deck(text)
    issues: list[str] = []
    limitations: list[str] = []

    if not sections:
        return sections, ["deck 中没有 go 语句，无法分段"], limitations

    targets = [s.simulator for s in sections]
    for target in targets:
        if target not in SUPPORTED_SIMULATORS:
            issues.append(
                f"求解器 {target!r} 不受支持；分段执行仅支持 "
                f"{', '.join(_PIPELINE_ORDER)}"
            )
    supported_seq = [t for t in targets if t in _PIPELINE_ORDER]
    if supported_seq and supported_seq != list(_PIPELINE_ORDER):
        issues.append(
            f"段序列 {targets} 不是白名单组合 {list(_PIPELINE_ORDER)}；"
            "当前仅支持 athena → atlas"
        )

    for section in sections:
        found = sorted(_section_keywords(section, _RISKY_KEYWORDS))
        if found:
            issues.append(
                f"第 {section.index + 1} 段（{section.simulator}）含 "
                f"{', '.join(found)}；跨段变量/循环语义无法用文件交接复制"
            )

    # 变量引用只在**非 extract** 语句里才是风险——extract 由 DeckBuild 解释、
    # 独立模式下被忽略（§4.6.1），其内部的 $"…" 引用不会执行
    for section in sections:
        statements, _ = parse_statements(section.text)
        for statement in statements:
            first = statement.text.split()[0].lower() if statement.text.split() else ""
            if first == "extract":
                continue
            if _VAR_REF.search(statement.text):
                issues.append(
                    f"第 {section.index + 1} 段（{section.simulator}）的非 extract 语句"
                    f"含 DeckBuild 变量引用（{statement.text[:60]}…）；"
                    "跨段变量语义不支持分段"
                )
                break

    for section in sections:
        if _section_keywords(section, {"extract"}):
            limitations.append(
                f"第 {section.index + 1} 段（{section.simulator}）含 extract；"
                "独立运行模式下会被求解器忽略（§4.6.1），"
                "对应物理量需用结果契约中的配方提取"
            )

    return sections, issues, limitations


def _section_keywords(section: Section, keywords: frozenset[str]) -> set[str]:
    statements, _ = parse_statements(section.text)
    found = set()
    for statement in statements:
        first = statement.text.split()[0].lower() if statement.text.split() else ""
        if first in keywords:
            found.add(first)
    return found


def _scan_produces(text: str) -> tuple[str, ...]:
    outputs = []
    for line in text.splitlines():
        match = _STRUCTURE_OUT.match(line) or _SAVE_OUT.match(line)
        if match:
            name = next((g for g in match.groups() if g), None)
            if name:
                outputs.append(name.strip('"'))
    return tuple(dict.fromkeys(outputs))



def _strip_statements(text: str, keywords: frozenset[str]) -> tuple[str, list[dict]]:
    """从 deck 文本中剥离整条语句（含 `\\` 续行块），返回 (新文本, 剥离记录)。

    用于剔除 DeckBuild 级命令（extract 等）：独立运行模式下 athena 会将其
    报为 SYNTAX ERROR 并中止，而其功能由结果契约中的配方替代。
    """
    lines = text.splitlines(keepends=True)
    marks: list[bool] = [False] * len(lines)   # 该行是否属于被剥离的语句块
    in_block = False
    block_is_extract = False
    block_first: int | None = None

    for index, raw in enumerate(lines):
        stripped = raw.strip()
        ends_with_cont = raw.rstrip("\r\n").endswith("\\")
        if in_block:
            marks[index] = block_is_extract
            if not stripped or stripped.startswith("#"):
                continue                      # 空行/注释不打断续行块
            if not ends_with_cont:
                in_block = False              # 续行块到此结束
            continue

        if not stripped or stripped.startswith("#") or stripped.startswith("*"):
            marks[index] = False
            continue
        if stripped.startswith("+") or stripped.startswith("."):
            marks[index] = False              # SPICE 续行/指令，不归入 extract 块
            continue

        first = stripped.split()[0].lower()
        block_is_extract = first in keywords
        marks[index] = block_is_extract
        if block_is_extract and ends_with_cont:
            in_block = True
            block_first = index
        elif block_is_extract:
            block_first = None

    removed: list[dict] = []
    keep: list[str] = []
    index = 0
    while index < len(lines):
        if marks[index]:
            start = index
            block_lines = []
            while index < len(lines) and marks[index]:
                block_lines.append(lines[index].rstrip("\r\n").strip())
                index += 1
            removed.append({
                "at_line": start + 1,
                "original": " | ".join(block_lines)[:120],
                "injected": None,
                "kind": "strip-deckbuild-statement",
                "reason": "DeckBuild 级命令（extract/tonyplot），独立模式下"
                          "会中止仿真或被忽略；功能由渲染层与配方替代",
            })
            continue
        keep.append(lines[index])
        index += 1
    return "".join(keep), removed


def build_plan(
    deck_text: str,
    *,
    case: str,
) -> PipelinePlan:
    """切段 + 校验 + 交接显式化，产出 ExecutionPlan。

    仅支持恰好两段 athena → atlas。隐式交接（auto-interface）在此
    声明式注入：注入处全部记录在 ``transformations``。
    """
    sections, issues, limitations = evaluate_split(deck_text)
    if issues:
        raise ValueError("；".join(issues))
    if len(sections) != 2 or [s.simulator for s in sections] != list(_PIPELINE_ORDER):
        raise ValueError("build_plan 仅支持恰好两段：athena → atlas")

    athena, atlas = sections

    # 剥离 DeckBuild 级命令（extract 等）：独立模式下 athena 会因它们中止；
    # 功能由结果契约中的配方替代（如 mos.vt.max-slope 取代官方 Vt extract）
    strip_keywords = frozenset({"extract", "tonyplot", "tonyplot3d"})
    for section in (athena, atlas):
        stripped_text, removed = _strip_statements(
            section.original_text, strip_keywords
        )
        if removed:
            section.text = stripped_text
            section.transformations.extend(
                Transformation(
                    kind=item["kind"], at_line=item["at_line"],
                    original=item["original"], injected=None,
                    reason=item["reason"],
                )
                for item in removed
            )
            limitations.append(
                f"第 {section.index + 1} 段剥离 {len(removed)} 条 DeckBuild 级语句"
                "（extract）；对应物理量由配方提取"
            )

    athena_produces = _scan_produces(athena.text)

    explicit = bool(_MESH_LOAD.search(atlas.text))
    if explicit:
        handoff = "explicit"
        handoff_file = _MESH_LOAD.search(atlas.text).group(1)
    else:
        # 隐式交接：athena 段尾无落盘 → 注入 structure outfile；
        # 有落盘 → 用最后一个落盘文件名；atlas 段首注入 mesh infile
        if athena_produces:
            handoff = "injected"
            handoff_file = athena_produces[-1]
        else:
            handoff = "injected"
            handoff_file = f"{slugify(case)}_s1.str"
            inject_line = f"structure outfile={handoff_file}"
            athena.text = athena.text.rstrip("\n") + "\n" + inject_line + "\n"
            athena.transformations.append(Transformation(
                kind="inject-structure-outfile", at_line=None, original=None,
                injected=inject_line,
                reason="DeckBuild auto-interface 的显式化：athena 段尾无落盘语句，"
                       "补写当前结构供 atlas 段加载",
            ))
            athena_produces = (handoff_file,)

        inject_line = f"mesh infile={handoff_file}"
        atlas_lines = atlas.text.splitlines()
        insert_at = 0
        for i, line in enumerate(atlas_lines):
            stripped = line.strip()
            first = stripped.split()[0].lower() if stripped.split() else ""
            if first == "go":
                insert_at = i + 1
                break
        atlas_lines.insert(insert_at, inject_line)
        atlas.text = "\n".join(atlas_lines)
        atlas.transformations.append(Transformation(
            kind="inject-mesh-infile", at_line=None, original=None,
            injected=inject_line,
            reason="DeckBuild auto-interface 的显式化：atlas 段无加载语句，"
                   "插入 mesh infile 加载上段结构（语料标准语法，§7.6）",
        ))

    athena.produces = athena_produces
    atlas.consumes = (handoff_file,)
    atlas.produces = _scan_produces(atlas.text)

    return PipelinePlan(
        case=slugify(case),
        original_sha256=sha256_of_text(deck_text),
        sections=[athena, atlas],
        handoff=handoff,
        handoff_file=handoff_file,
        limitations=limitations,
        issues=issues,
    )


def write_plan_files(plan: PipelinePlan, settings: Settings) -> Path:
    """把计划落到案例目录：plan.json + stages/<nn>-<sim>/deck.in。"""
    case_dir = settings.case_dir(plan.case)
    plan.dir = case_dir
    for index, section in enumerate(plan.sections, 1):
        stage_dir = case_dir / "stages" / f"{index:02d}-{section.simulator}"
        stage_dir.mkdir(parents=True, exist_ok=True)
        deck_path = stage_dir / "deck.in"
        text = section.text
        # Athena 独立解析器要求文件以换行结尾，否则末行报 syntax error
        if not text.endswith("\n"):
            text += "\n"
        deck_path.write_text(text, encoding="latin-1")
        section.deck_path = deck_path
    plan_path = case_dir / "plan.json"
    plan_path.write_text(
        json.dumps(plan.as_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return case_dir


def load_plan(case: str, settings: Settings) -> PipelinePlan:
    """从案例目录恢复已写出的计划（供 run_pipeline 使用）。"""
    case_dir = settings.case_dir(slugify(case))
    plan_path = case_dir / "plan.json"
    if not plan_path.is_file():
        raise FileNotFoundError(f"案例 {case} 下没有 plan.json；请先执行 plan_deck")
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    sections = []
    for index, sec in enumerate(data["sections"], 1):
        deck_path = Path(sec["deck_path"]) if sec["deck_path"] else None
        sections.append(Section(
            index=index,
            simulator=sec["simulator"],
            text=deck_path.read_text(encoding="latin-1") if deck_path else "",
            original_text="",
            go_line=0,
            produces=tuple(sec.get("produces", ())),
            consumes=tuple(sec.get("consumes", ())),
            deck_path=deck_path,
        ))
    plan = PipelinePlan(
        case=slugify(case),
        original_sha256=data["original_sha256"],
        sections=sections,
        handoff=data["handoff"],
        handoff_file=data["handoff_file"],
        limitations=data.get("limitations", []),
        issues=data.get("issues", []),
        dir=case_dir,
    )
    return plan
