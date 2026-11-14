"""类型化异常。

解析层的原则是"失败要响"：不做猜测式容错，不静默返回空结果。
能容忍的情况（如坏行）由调用方通过计数上报，不能容忍的一律抛异常。
"""

from __future__ import annotations

from pathlib import Path


class SilvacoError(Exception):
    """本包所有异常的基类。"""


class FormatError(SilvacoError):
    """SSF 记录结构与预期不符。"""

    def __init__(
        self,
        message: str,
        *,
        path: Path | str | None = None,
        line_no: int | None = None,
        line: str | None = None,
    ) -> None:
        self.path = Path(path) if path is not None else None
        self.line_no = line_no
        self.line = line
        location = ""
        if self.path is not None:
            location = str(self.path)
            if line_no is not None:
                location += f":{line_no}"
            location += ": "
        detail = message
        if line is not None:
            detail += f"\n  行内容: {line}"
        super().__init__(location + detail)


class NotCurveFile(SilvacoError):
    """文件看起来不是 SSF 曲线日志（没有 p 记录）。"""

    def __init__(
        self,
        path: Path | str,
        *,
        first_line: str | None = None,
        detail: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.first_line = first_line
        message = f"{self.path}: 不是 SSF 曲线文件"
        if detail:
            message += f"（{detail}）"
        if first_line:
            message += f"\n  首行: {first_line}"
        super().__init__(message)


class NotStructureFile(SilvacoError):
    """文件看起来不是 ASCII .str 结构文件。"""

    def __init__(
        self,
        path: Path | str,
        *,
        first_line: str | None = None,
        detail: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.first_line = first_line
        message = f"{self.path}: 不是 ASCII .str 结构文件"
        if detail:
            message += f"（{detail}）"
        if first_line:
            message += f"\n  首行: {first_line}"
        super().__init__(message)


class EmptyDataError(SilvacoError):
    """记录声明存在，但没有有效数据行。"""


class FieldConsistencyError(SilvacoError):
    """场量之间自检不通过，通常意味着字段编号与当前 Silvaco 版本不匹配。"""


class FieldNotFound(SilvacoError, KeyError):
    """请求的字段码不存在于该文件中。"""

    def __init__(self, code: int, available: tuple[int, ...] = ()) -> None:
        self.code = code
        self.available = available
        message = f"文件中没有字段码 {code}"
        if available:
            message += f"；可用字段: {', '.join(str(c) for c in available)}"
        super().__init__(message)

    def __str__(self) -> str:  # KeyError 会给 message 加上引号，这里还原
        return str(self.args[0]) if self.args else super().__str__()


class ContractError(SilvacoError):
    """结果契约违规：信封缺字段、来源与配方不匹配、验证状态自封等。"""
