"""SSF ASCII 记录的底层读取。

`.log` 与 `.str` 共用同一套记录语法：每行首 token 是记录类型，
其后是空白分隔的字段。这里只负责"把行拆成记录"，不解释语义。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .errors import FormatError

_QUOTED = re.compile(r'"([^"]*)"')
_CREATED = re.compile(
    r"created by (?P<tool>.+?)\s+version\s+(?P<version>\S+)\s+on\s+(?P<when>.+?)\s*$",
    re.IGNORECASE,
)
_SSF_VERSION = re.compile(r"#SSF\s*=?\s*([0-9][0-9.]*)")
#: `.str` 头里的工具版本行，如 ``#ATHENA version 5.21.2 (aka 5.22.3.R)``
_TOOL_VERSION = re.compile(
    r"^#?\s*(?P<tool>[A-Za-z][\w.]*)\s+version\s+(?P<version>[0-9][^\s(]*)",
    re.IGNORECASE,
)

ENCODING = "latin-1"


@dataclass(frozen=True)
class Record:
    """一行 SSF 记录。"""

    kind: str
    tokens: tuple[str, ...]
    line_no: int
    raw: str


def iter_records(path: Path | str) -> Iterator[Record]:
    """流式读取记录。

    注释行以 ``kind == "#"`` 产出；空行跳过。文件按 latin-1 解码，
    避免 Windows 本地代码页把高位字节炸成异常。
    """
    with open(path, "r", encoding=ENCODING, errors="replace", newline="") as source:
        for line_no, raw in enumerate(source, 1):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                # 注释行包括 "#SSF 2.0 generic" 与整行 "#" 分隔线，
                # 首 token 可能是 "#SSF"/"#####"，统一归为 "#"
                yield Record("#", (), line_no, line)
                continue
            parts = line.split()
            yield Record(parts[0], tuple(parts[1:]), line_no, line)


def first_line(path: Path | str) -> str | None:
    """取首行，用于诊断"这不是 SSF 文件"。"""
    try:
        with open(path, "r", encoding=ENCODING, errors="replace") as source:
            for raw in source:
                line = raw.strip()
                if line:
                    return line
    except OSError:
        return None
    return None


def parse_counted_codes(
    record: Record,
    path: Path | str | None = None,
    *,
    strict: bool = True,
) -> tuple[int, ...]:
    """解析 ``p <N> <N 个码>`` / ``s <N> <N 个码>``。

    ``strict=True`` 时声明数与实际码数不一致直接报错。
    ``strict=False`` 时以**实际给出的码**为准并交给调用方记录诊断——
    实测语料里存在声明数写错、但数据行与码列一致的旧版本文件
    （例如 ``p 39`` 后面跟着 40 个码）。此时数据行才是权威证据。
    """
    if not record.tokens:
        raise FormatError(
            f"{record.kind} 记录缺少字段声明", path=path,
            line_no=record.line_no, line=record.raw,
        )
    try:
        declared = int(record.tokens[0])
    except ValueError:
        raise FormatError(
            f"{record.kind} 记录的第一个字段应为整数，实际是 {record.tokens[0]!r}",
            path=path, line_no=record.line_no, line=record.raw,
        ) from None

    raw_codes = record.tokens[1:]
    if len(raw_codes) != declared and strict:
        raise FormatError(
            f"{record.kind} 声明 {declared} 个字段，实际给出 {len(raw_codes)} 个",
            path=path, line_no=record.line_no, line=record.raw,
        )
    try:
        return tuple(int(item) for item in raw_codes)
    except ValueError:
        raise FormatError(
            f"{record.kind} 记录中存在非整数码", path=path,
            line_no=record.line_no, line=record.raw,
        ) from None


def declared_count(record: Record) -> int | None:
    """``p``/``s`` 记录声明的字段数；不合法时返回 None。"""
    if not record.tokens:
        return None
    try:
        return int(record.tokens[0])
    except ValueError:
        return None


def parse_f_line(record: Record) -> tuple[str, ...]:
    """解析电极名行。

    实测存在两种写法：``f 2 "anode" "cathode"`` 与
    ``f 5 source gate drain input output``，需要同时支持。
    """
    quoted = _QUOTED.findall(record.raw)
    if quoted:
        return tuple(quoted)
    return tuple(record.tokens[1:])


def parse_w_line(record: Record) -> str | None:
    """解析 ``w <区域> "电极名" ...``，无名时返回 None。

    实测存在 ``w 0 0`` 这种占位行（无引号、第二字段是数字），
    不能把它当成名为 "0" 的电极。
    """
    quoted = _QUOTED.findall(record.raw)
    if quoted:
        return quoted[0]
    if len(record.tokens) <= 1:
        return None
    candidate = record.tokens[1]
    try:
        float(candidate)
    except ValueError:
        return candidate
    return None


def parse_quoted_label(record: Record) -> str | None:
    """从 ``Q <code> <n> "<label>"`` 中取标签。"""
    quoted = _QUOTED.findall(record.raw)
    return quoted[0] if quoted else None


def parse_o_label(record: Record) -> tuple[int, str] | None:
    """从 ``o <序号或码> <名称>`` 中取码与名称。"""
    if len(record.tokens) < 2:
        return None
    try:
        key = int(record.tokens[0])
    except ValueError:
        return None
    name = " ".join(record.tokens[1:]).strip()
    return (key, name) if name else None


def build_meta(tool: str | None, comments: list[str]):
    """把 ``v`` 行与注释整理成 :class:`SsfMeta`。"""
    from .models import SsfMeta

    version: str | None = None
    created_at: str | None = None
    header: dict[str, str] = {}

    for comment in comments:
        match = _CREATED.search(comment)
        if match and version is None:
            version = match.group("version")
            created_at = match.group("when").strip()
            if tool is None:
                tool = match.group("tool").strip()
        elif version is None:
            # `.str` 没有 "created by ... on ..."，但头里有 "#ATHENA version X"
            match = _TOOL_VERSION.search(comment)
            if match:
                version = match.group("version")
                if tool is None:
                    tool = match.group("tool").strip()
        match = _SSF_VERSION.search(comment)
        if match and "SSF" not in header:
            header["SSF"] = match.group(1)

    return SsfMeta(tool=tool, version=version, created_at=created_at, header=header)
