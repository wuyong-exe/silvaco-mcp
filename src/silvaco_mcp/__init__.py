"""Silvaco 输出解析与渲染。

当前为解析层：只做忠实解析与明确诊断，不含物理判断。
"""

from __future__ import annotations

from .errors import (
    EmptyDataError,
    FieldConsistencyError,
    FieldNotFound,
    FormatError,
    NotCurveFile,
    NotStructureFile,
    SilvacoError,
)
from .log import read_curves
from .models import CurveSet, Signal, SsfMeta, Structure
from .structure import describe_fields, read_structure

__version__ = "1.0.0b1"

__all__ = [
    "CurveSet",
    "EmptyDataError",
    "FieldConsistencyError",
    "FieldNotFound",
    "FormatError",
    "NotCurveFile",
    "NotStructureFile",
    "Signal",
    "SilvacoError",
    "SsfMeta",
    "Structure",
    "__version__",
    "describe_fields",
    "read_curves",
    "read_structure",
]
