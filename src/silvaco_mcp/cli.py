"""命令行入口：``python -m silvaco_mcp inspect <file>``。

存在的意义是给"不经过 agent"的观察窗口：调试解析与渲染时，
人能直接看到信号表、字段表与出图结果。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from . import __version__
from .errors import NotCurveFile, NotStructureFile, SilvacoError
from .fields import describe_structure_code
from .log import read_curves
from .models import CurveSet, Structure
from .render import render_curves, render_field
from .structure import read_structure


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="silvaco_mcp",
        description="Silvaco SSF 文件检查与出图",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect = subparsers.add_parser("inspect", help="检查一个 .log 或 .str 文件")
    inspect.add_argument("path", type=Path)
    inspect.add_argument("--x", type=int, default=None, help="横轴字段码（默认第一列）")
    inspect.add_argument("--y", type=int, action="append", default=None,
                         help="纵轴字段码，可重复")
    inspect.add_argument("--field", type=int, default=None,
                         help=".str 的字段码（默认第一个已知字段）")
    inspect.add_argument("--log-x", action="store_true")
    inspect.add_argument("--log-y", action="store_true")
    inspect.add_argument("--scale", choices=("linear", "log", "symlog"), default=None)
    inspect.add_argument("--png", type=Path, default=None, help="输出 PNG 路径")
    inspect.add_argument("--points", type=int, default=4000, help="曲线抽稀上限")
    inspect.add_argument("--json", action="store_true", help="以 JSON 输出摘要")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "inspect":
        return _inspect(args)
    return 2


def _inspect(args: argparse.Namespace) -> int:
    path: Path = args.path
    if not path.is_file():
        print(f"文件不存在: {path}", file=sys.stderr)
        return 2
    try:
        payload = _load(path)
    except (NotCurveFile, NotStructureFile) as error:
        print(str(error), file=sys.stderr)
        return 3
    except SilvacoError as error:
        print(f"解析失败: {error}", file=sys.stderr)
        return 4

    if isinstance(payload, CurveSet):
        summary = _curve_summary(payload)
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            _print_curve_summary(payload)
        if args.png:
            x_code = args.x if args.x is not None else payload.codes[0]
            y_codes = tuple(args.y) if args.y else None
            try:
                data = render_curves(
                    payload, x_code, y_codes,
                    log_x=args.log_x, log_y=args.log_y,
                    max_points=args.points,
                )
            except ValueError as error:
                print(f"出图失败: {error}", file=sys.stderr)
                return 5
            _write_png(args.png, data)
    else:
        summary = _structure_summary(payload)
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            _print_structure_summary(payload)
        if args.png:
            code = args.field if args.field is not None else _default_field(payload)
            try:
                data = render_field(payload, code, scale=args.scale)
            except (ValueError, SilvacoError) as error:
                print(f"出图失败: {error}", file=sys.stderr)
                return 5
            _write_png(args.png, data)
    return 0


def _load(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".str":
        return read_structure(path)
    if suffix == ".log":
        return read_curves(path)
    try:
        return read_curves(path)
    except NotCurveFile:
        return read_structure(path)


def _default_field(structure: Structure) -> int:
    for code in (115, 149, 100, 124):
        if structure.has(code):
            return code
    return structure.field_codes[0]


def _write_png(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"已写出 {path} ({len(data)} bytes)")


def _curve_summary(curve_set: CurveSet) -> dict:
    return {
        "kind": "curves",
        "source": str(curve_set.source),
        "tool": curve_set.meta.tool,
        "version": curve_set.meta.version,
        "created_at": curve_set.meta.created_at,
        "points": curve_set.points,
        "codes": list(curve_set.codes),
        "electrodes": list(curve_set.electrodes),
        "unknown_codes": list(curve_set.unknown_codes),
        "skipped_rows": curve_set.skipped_rows,
        "signals": [
            {
                "code": signal.code,
                "name": signal.name,
                "unit": signal.unit,
                "confidence": signal.confidence,
                "name_source": signal.name_source,
                "min": _finite(signal.values, np.min),
                "max": _finite(signal.values, np.max),
            }
            for signal in curve_set.signals
        ],
    }


def _structure_summary(structure: Structure) -> dict:
    return {
        "kind": "structure",
        "source": str(structure.source),
        "tool": structure.meta.tool,
        "version": structure.meta.version,
        "nodes": structure.node_count,
        "triangles": structure.triangle_count,
        "regions": {str(k): v for k, v in sorted(structure.region_materials.items())},
        "electrodes": dict(structure.electrodes),
        "field_codes": list(structure.field_codes),
        "fields": [
            {
                "code": code,
                "name": describe_structure_code(code).name,
                "unit": describe_structure_code(code).unit,
                "confidence": describe_structure_code(code).confidence,
                "min": _finite(structure.field(code), np.min),
                "max": _finite(structure.field(code), np.max),
            }
            for code in structure.field_codes
        ],
    }


def _finite(values: np.ndarray, reducer) -> float | None:
    finite = values[np.isfinite(values)]
    return float(reducer(finite)) if finite.size else None


def _print_curve_summary(curve_set: CurveSet) -> None:
    print(f"文件     {curve_set.source}")
    print(f"类型     curves  ({curve_set.meta.tool or '?'} {curve_set.meta.version or '?'})")
    if curve_set.meta.created_at:
        print(f"创建时间 {curve_set.meta.created_at}")
    print(f"数据点   {curve_set.points}    跳过行 {curve_set.skipped_rows}")
    if curve_set.electrodes:
        print(f"电极     {', '.join(curve_set.electrodes)}")
    if curve_set.unknown_codes:
        print(f"未知码   {', '.join(map(str, curve_set.unknown_codes))}")
    print()
    header = f"{'码':>6}  {'名称':<34} {'单位':<9} {'来源':<8} {'最小':>12} {'最大':>12}"
    print(header)
    print("-" * len(header))
    for signal in curve_set.signals:
        name = signal.name or f"code:{signal.code}"
        minimum = _finite(signal.values, np.min)
        maximum = _finite(signal.values, np.max)
        print(
            f"{signal.code:>6}  {name[:34]:<34} {(signal.unit or '')[:9]:<9} "
            f"{(signal.confidence or '-'):<8} {_fmt(minimum):>12} {_fmt(maximum):>12}"
        )


def _print_structure_summary(structure: Structure) -> None:
    print(f"文件     {structure.source}")
    print(f"类型     structure  ({structure.meta.tool or '?'} {structure.meta.version or '?'})")
    print(f"节点     {structure.node_count}    三角 {structure.triangle_count}")
    if structure.region_materials:
        regions = ", ".join(f"{k}->{v}" for k, v in sorted(structure.region_materials.items()))
        print(f"区域材料 {regions}")
    if structure.electrodes:
        print(f"电极     {', '.join(structure.electrodes)}")
    x0, x1, y0, y1 = structure.bounds()
    print(f"范围     x {x0:g}..{x1:g}   y {y0:g}..{y1:g}")
    print()
    header = f"{'码':>6}  {'名称':<32} {'单位':<9} {'可信度':<9} {'最小':>12} {'最大':>12}"
    print(header)
    print("-" * len(header))
    for code in structure.field_codes:
        spec = describe_structure_code(code)
        values = structure.field(code)
        print(
            f"{code:>6}  {spec.name[:32]:<32} {(spec.unit or '')[:9]:<9} "
            f"{(spec.confidence or '-'):<9} "
            f"{_fmt(_finite(values, np.min)):>12} {_fmt(_finite(values, np.max)):>12}"
        )


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.4g}"


if __name__ == "__main__":
    raise SystemExit(main())
