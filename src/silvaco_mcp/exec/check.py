"""deck 静态检查（lint）。

**这不是语法编译器。** 真实 deck 里有三种续行写法、大小写混用、大量缩写
（``y.m`` / ``elec`` / ``diffus``），做完整语法校验必然误报。这里只报
确定性高的结构问题，宁可漏报。

语句名的合法性**有意不校验**：语料里有上千个不同首 token（含大量合法缩写），
白名单只会制造噪声；真正的拼写错误由运行失败兜底。

规则分三级：``error`` 表示几乎必然跑不起来；``warning`` 表示大概率有问题；
``info`` 表示值得知道但通常无害。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_SIMULATORS = frozenset({"atlas", "athena"})

#: 网格相关语句
_MESH_KEYWORDS = frozenset(
    {"mesh", "x.mesh", "y.mesh", "z.mesh", "x.m", "y.m", "z.m",
     "base.mesh", "constr.mesh"}
)

#: 可能带 ``infile=`` 的语句（加载结构/网格/初始结构）
_INFILE_KEYWORDS = frozenset({"init", "mesh", "structure", "regrid"})
_INFILE = re.compile(r"\binfile\s*=\s*(\"[^\"]+\"|'[^']+'|\S+)", re.IGNORECASE)


def referenced_inputs(text: str) -> list[tuple[int, str]]:
    """deck 引用的外部输入文件：``(行号, 文件名)``。

    这些文件不会随 deck 自动出现在案例工作区里——``run_deck`` 只拷贝 deck
    本身，所以既要在检查阶段提示，也要在提交阶段装配（见 ``exec.api``）。
    """
    statements, _ = parse_statements(text)
    found: list[tuple[int, str]] = []
    for statement in statements:
        if statement.keyword not in _INFILE_KEYWORDS:
            continue
        for match in _INFILE.finditer(statement.text):
            name = match.group(1).strip("\"'")
            if name:
                found.append((statement.line, name))
    return found


@dataclass(frozen=True)
class Issue:
    level: str
    code: str
    message: str
    line: int | None = None

    def as_dict(self) -> dict:
        return {"level": self.level, "code": self.code,
                "message": self.message, "line": self.line}


@dataclass(frozen=True)
class Statement:
    line: int
    text: str
    keyword: str


@dataclass(frozen=True)
class DeckReport:
    path: Path
    statements: int
    simulator: str | None
    issues: tuple[Issue, ...]

    @property
    def errors(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.level == "error")

    @property
    def warnings(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.level == "warning")

    @property
    def infos(self) -> tuple[Issue, ...]:
        return tuple(i for i in self.issues if i.level == "info")

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {
            "path": str(self.path),
            "ok": self.ok,
            "statements": self.statements,
            "simulator": self.simulator,
            "errors": [i.as_dict() for i in self.errors],
            "warnings": [i.as_dict() for i in self.warnings],
            "infos": [i.as_dict() for i in self.infos],
        }


def parse_statements(text: str) -> tuple[list[Statement], list[Issue]]:
    """把 deck 文本拆成语句，处理 ``\\`` 与 ``+`` 续行、注释与 SPICE 行。"""
    statements: list[Statement] = []
    issues: list[Issue] = []
    pending: str | None = None
    pending_line: int | None = None

    for line_no, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()

        if pending is not None:
            if not stripped or stripped.startswith("#"):
                continue
            merged = f"{pending} {stripped}".strip()
            if merged.endswith("\\"):
                pending = merged[:-1].strip()
                continue
            _add(statements, pending_line or line_no, merged)
            pending = None
            pending_line = None
            continue

        if not stripped or stripped.startswith("#") or stripped.startswith("*"):
            continue
        if stripped.startswith("+"):
            # 没有基句的 SPICE 续行，忽略
            continue
        if stripped.startswith("."):
            # SPICE 指令（.MODEL/.TRAN/...），不属于 Silvaco 语句
            continue
        if stripped.endswith("\\"):
            pending = stripped[:-1].strip()
            pending_line = line_no
            continue
        _add(statements, line_no, stripped)

    if pending is not None:
        issues.append(
            Issue("error", "dangling-continuation",
                  "文件以续行符 \\ 结尾，最后一条语句不完整", pending_line)
        )
    return statements, issues


def _add(statements: list[Statement], line_no: int, text: str) -> None:
    if not text:
        return
    keyword = text.split()[0].lower()
    statements.append(Statement(line=line_no, text=text, keyword=keyword))


def _first(statements: list[Statement], keywords) -> int | None:
    for statement in statements:
        if statement.keyword in keywords:
            return statement.line
    return None


def _is_init(text: str) -> bool:
    """``solve init`` 与裸 ``solve`` 都视为初始化语句（后者等价于零偏求解）。"""
    parts = text.split()
    return len(parts) == 1 or parts[1].lower() == "init"


def first_go_target(text: str) -> str | None:
    """返回 deck 中第一条 ``go`` 的目标（小写）。"""
    targets = go_targets(text)
    return targets[0] if targets else None


def go_targets(text: str) -> list[str]:
    """按出现顺序返回 deck 中所有 ``go`` 的目标。"""
    statements, _ = parse_statements(text)
    targets: list[str] = []
    for statement in statements:
        if statement.keyword != "go":
            continue
        parts = statement.text.split()
        if len(parts) > 1:
            targets.append(parts[1].lower())
    return targets


def check_deck(path: Path | str) -> DeckReport:
    """检查一个 deck 文件。"""
    source = Path(path)
    text = source.read_text(encoding="latin-1", errors="replace")
    statements, issues = parse_statements(text)
    issues = list(issues)

    if not statements:
        issues.append(Issue("error", "empty-deck", "没有任何可执行语句"))
        return DeckReport(source, 0, None, tuple(issues))

    for statement in statements:
        if statement.text.count('"') % 2:
            issues.append(
                Issue("error", "unbalanced-quotes",
                      f"引号数量为奇数: {statement.text[:60]}", statement.line)
            )

    go_statements = [s for s in statements if s.keyword == "go"]
    simulator: str | None = None
    if not go_statements:
        issues.append(Issue("error", "missing-go", "缺少 go 语句，无法确定求解器"))
    else:
        parts = go_statements[0].text.split()
        simulator = parts[1].lower() if len(parts) > 1 else None
        if simulator not in SUPPORTED_SIMULATORS:
            issues.append(
                Issue("error", "unsupported-simulator",
                      f"求解器 {simulator!r} 不受支持；仅支持 "
                      f"{', '.join(sorted(SUPPORTED_SIMULATORS))}",
                      go_statements[0].line)
            )

        targets = sorted(
            {
                statement.text.split()[1].lower()
                for statement in go_statements
                if len(statement.text.split()) > 1
            }
        )
        if len(targets) > 1:
            issues.append(
                Issue("error", "multi-simulator",
                      f"deck 在多个求解器之间切换 {targets}；"
                      "启动器一次只能运行一个工具（实测 Athena 会把 Atlas 段报为非法命令），"
                      "需 DeckBuild 或人工拆分",
                      go_statements[0].line)
            )

    # 外部输入文件（init/mesh infile=）不在 deck 同目录：run_deck 只拷 deck
    # 本身，缺文件到了求解器里只是一行 "cannot open file"，回溯成本很高
    for line, name in referenced_inputs(text):
        if name.startswith("$") or "/" in name or "\\" in name:
            continue        # 变量或显式路径：不猜
        if not (source.parent / name).is_file():
            issues.append(Issue(
                "warning", "missing-input",
                f"引用的输入文件 {name} 不在 deck 同目录；运行时需先放入"
                "案例工作区（run_deck 会自动装配同目录下的文件）",
                line,
            ))

    # 以下顺序规则只对 Atlas 有意义：Athena 工艺 deck 没有 mesh/solve 是正常的
    if simulator == "atlas":
        first_region = _first(statements, {"region"})
        first_mesh = _first(statements, _MESH_KEYWORDS)
        if first_region is not None and first_mesh is not None and first_region < first_mesh:
            issues.append(
                Issue("warning", "region-before-mesh",
                      "region 出现在 mesh 之前；Atlas 通常要求先定义网格", first_region)
            )

        for keyword, label in (("doping", "doping"), ("electrode", "electrode"),
                               ("elec", "electrode")):
            position = _first(statements, {keyword})
            if position is not None and first_region is not None and position < first_region:
                issues.append(
                    Issue("warning", f"{label}-before-region",
                          f"{label} 出现在 region 之前", position)
                )
                break

    first_solve = _first(statements, {"solve"})
    first_init = next(
        (s.line for s in statements
         if s.keyword == "solve" and _is_init(s.text)),
        None,
    )
    if simulator == "atlas" and first_solve is None:
        issues.append(Issue("warning", "no-solve", "没有任何 solve 语句"))
    elif simulator == "atlas" and first_solve is not None and first_init is None:
        issues.append(Issue("warning", "no-solve-init",
                            "没有 solve init；初始解可能不稳定", first_solve))

    first_log = _first(statements, {"log"})
    if first_log is not None and (first_solve is None or first_log < first_solve):
        issues.append(
            Issue("warning", "log-before-solve",
                  "log 出现在第一条 solve 之前，可能记录不到数据", first_log)
        )

    if _first(statements, {"quit"}) is None:
        issues.append(Issue("info", "no-quit",
                            "deck 没有 quit；批处理下通常仍能正常结束"))

    if _first(statements, {"loop", "l.end"}) is not None:
        issues.append(
            Issue("info", "deckbuild-loop",
                  "使用 loop/assign；loop 由 DeckBuild 解释，批处理下的语义需验证")
        )

    if _first(statements, {"tonyplot", "tonyplot3d"}) is not None:
        issues.append(
            Issue("info", "tonyplot-ignored",
                  "含 tonyplot；批处理运行时会被忽略（实测无副作用）")
        )

    issues.sort(key=lambda i: (i.line or 0, i.level, i.code))
    return DeckReport(source, len(statements), simulator, tuple(issues))
