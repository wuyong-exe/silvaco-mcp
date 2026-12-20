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
from .exec.api import (
    get_job_status as job_status,
    plan_deck as plan_multideck,
    plan_sweep as plan_multisweep,
    read_results as collect_case_results,
    record_values as record_case_values,
    run_deck as submit_deck,
    run_pipeline as run_multistage,
    run_sweep as run_multisweep,
    surface_profile as collect_profile,
    sweep_results as collect_sweep_results,
)
from .exec.check import check_deck
from .exec.detect import detect_silvaco
from .exec.results import default_profile_code, default_xy, layer_materials
from .fields import describe_structure_code
from .log import read_curves
from .models import CurveSet, Structure
from .render import render_curves, render_field, render_materials, render_profile_1d
from .structure import _LAYER_CODE, read_structure, slice_layer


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
    inspect.add_argument("--z-layer", type=int, default=None,
                         help="3D 结构切片层号（1-based，与 Z 记录序号一致；"
                              "需配合 --png）")
    inspect.add_argument("--log-x", action="store_true")
    inspect.add_argument("--log-y", action="store_true")
    inspect.add_argument("--scale", choices=("linear", "log", "symlog"), default=None)
    inspect.add_argument("--png", type=Path, default=None, help="输出 PNG 路径")
    inspect.add_argument("--points", type=int, default=4000, help="曲线抽稀上限")
    inspect.add_argument("--json", action="store_true", help="以 JSON 输出摘要")

    plan = subparsers.add_parser("plan", help="多求解器 deck 生成分段计划（不运行）")
    plan.add_argument("path", type=Path)
    plan.add_argument("--case", default=None)
    plan.add_argument("--json", action="store_true")

    pipeline = subparsers.add_parser("pipeline", help="按计划串行执行多求解器 deck")
    pipeline.add_argument("path", type=Path)
    pipeline.add_argument("--case", default=None)
    pipeline.add_argument("--wait-timeout", type=float, default=1800.0)
    pipeline.add_argument("--json", action="store_true")

    detect = subparsers.add_parser("detect", help="探测本机 Silvaco 安装")
    detect.add_argument("--no-probe", action="store_true",
                        help="只做文件扫描，不执行 -h 探测")
    detect.add_argument("--json", action="store_true")

    check = subparsers.add_parser("check", help="静态检查 deck（不执行）")
    check.add_argument("paths", nargs="+", type=Path)
    check.add_argument("--json", action="store_true")

    run = subparsers.add_parser("run", help="提交 deck 并运行")
    run.add_argument("path", type=Path)
    run.add_argument("--case", default=None)
    run.add_argument("--mode", choices=("probe", "full"), default="full")
    run.add_argument("--probe-of", default=None,
                     help="探针关联：全量 job_id 或全量 deck 的 sha256（mode=probe 时用）")
    run.add_argument("--timeout", type=float, default=None)
    run.add_argument("--strict", action="store_true")
    run.add_argument("--force", action="store_true",
                     help="允许运行多求解器 deck（默认拒绝）")
    run.add_argument("--wait", action="store_true")
    run.add_argument("--json", action="store_true")

    status = subparsers.add_parser("status", help="查看作业状态")
    status.add_argument("job_id", nargs="?", default=None)
    status.add_argument("--case", default=None)
    status.add_argument("--tail", type=int, default=30)
    status.add_argument("--json", action="store_true")

    results = subparsers.add_parser("results", help="读取结果")
    results.add_argument("--job", default=None)
    results.add_argument("--case", default=None)
    results.add_argument("--x", type=int, default=None)
    results.add_argument("--y", type=int, action="append", default=None)
    results.add_argument("--field", type=int, default=None)
    results.add_argument("--structure", default=None,
                         help="按文件名选 .str（多结构 deck 用；默认取最新）")
    results.add_argument("--log", default=None,
                         help="按文件名选 .log（默认取最新）")
    results.add_argument("--no-render", action="store_true")
    results.add_argument("--recipe", default=None,
                         help="对指定信号运行配方（如 mos.vt.max-slope@1）")
    results.add_argument("--vd", type=float, default=None)
    results.add_argument("--json", action="store_true")

    record = subparsers.add_parser(
        "record", help="把 agent 自算的派生值写入实验记录（unverified）"
    )
    record.add_argument("--job", default=None)
    record.add_argument("--case", default=None,
                        help="案例名；扫描点是 <sweep_id>-<点名>（见 plan.json）")
    record.add_argument("--file", type=Path, required=True,
                        help="JSON 文件：值数组，或 {\"values\": [...]}")
    record.add_argument("--json", action="store_true")

    sweep_plan = subparsers.add_parser(
        "sweep-plan", help="生成参数扫描计划（显式点集，不执行）"
    )
    sweep_plan.add_argument("deck", type=Path)
    sweep_plan.add_argument("--case", default="sweep")
    sweep_plan.add_argument("--points", required=True,
                            help="点集：JSON 文件路径，或内联 JSON（以 [ 或 { 开头）")
    sweep_plan.add_argument("--sweep-id", default=None)
    sweep_plan.add_argument("--point-timeout", type=float, default=None)
    sweep_plan.add_argument("--budget", type=float, default=None,
                            help="总预算（秒），缺省不限")
    sweep_plan.add_argument("--stop-condition", default=None)
    sweep_plan.add_argument("--on-failure", choices=("continue", "abort"),
                            default="continue")
    sweep_plan.add_argument("--json", action="store_true")

    sweep_run = subparsers.add_parser("sweep-run", help="执行扫描计划")
    sweep_run.add_argument("--sweep", required=True)
    sweep_run.add_argument("--wait", action="store_true")
    sweep_run.add_argument("--wait-timeout", type=float, default=600.0)
    sweep_run.add_argument("--json", action="store_true")

    sweep_results = subparsers.add_parser("sweep-results", help="扫描结果矩阵")
    sweep_results.add_argument("--sweep", required=True)
    sweep_results.add_argument("--json", action="store_true")

    profile = subparsers.add_parser(
        "profile", help="表面轮廓 h(x) 与区间统计（采样口径必填）"
    )
    profile.add_argument("path", type=Path, nargs="?", default=None)
    profile.add_argument("--case", default=None)
    profile.add_argument("--structure", default=None,
                         help="按文件名选 .str（默认取最新）")
    profile.add_argument("--xs", type=float, nargs="+", default=None,
                         help="显式采样点")
    profile.add_argument("--x-range", type=float, nargs=3, default=None,
                         metavar=("X0", "X1", "N"))
    profile.add_argument("--x-step", type=float, default=None)
    profile.add_argument("--mesh-nodes", action="store_true",
                         help="按网格节点 x 取样（均值会受网格密度影响）")
    profile.add_argument("--interval", type=float, nargs=2, action="append",
                         default=None, metavar=("A", "B"))
    profile.add_argument("--no-csv", action="store_true")
    profile.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "inspect": _inspect,
        "detect": _detect,
        "check": _check,
        "run": _run,
        "status": _status,
        "results": _results,
        "record": _record,
        "sweep-plan": _sweep_plan,
        "sweep-run": _sweep_run,
        "sweep-results": _sweep_results,
        "profile": _profile,
        "plan": _plan,
        "pipeline": _pipeline,
    }
    handler = handlers.get(args.command)
    return handler(args) if handler else 2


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
            if args.x is None and payload.suspected_transient:
                print(
                    "出图失败: 日志疑似瞬态但缺少时间轴码 61（Time）；"
                    "请用 --x 显式指定横轴",
                    file=sys.stderr,
                )
                return 5
            if args.x is None and payload.analysis in ("ac", "transient"):
                try:
                    x_code, default_y = default_xy(payload)
                except ValueError as error:
                    print(f"出图失败: {error}", file=sys.stderr)
                    return 5
                y_codes = tuple(args.y) if args.y else list(default_y)
            else:
                x_code = args.x if args.x is not None else payload.codes[0]
                y_codes = tuple(args.y) if args.y else None
            try:
                data = render_curves(
                    payload, x_code, y_codes,
                    log_x=args.log_x or payload.analysis == "ac",
                    log_y=args.log_y,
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
        if args.z_layer is not None and payload.dimension != 3:
            print("出图失败: --z-layer 仅适用于 3D 结构", file=sys.stderr)
            return 5
        if args.png:
            if payload.dimension == 3:
                if args.z_layer is None:
                    print(
                        "出图失败: 3D 结构切片需显式指定 --z-layer <n>"
                        "（1-based，与 Z 记录序号一致）；或用 --json 查看摘要",
                        file=sys.stderr,
                    )
                    return 5
                try:
                    sliced = slice_layer(payload, args.z_layer - 1)
                except ValueError as error:
                    print(f"出图失败: {error}", file=sys.stderr)
                    return 5
                renderable = [
                    code for code in sliced.field_codes if code != _LAYER_CODE
                ]
                if args.field is not None:
                    if args.field == _LAYER_CODE:
                        print("出图失败: 码 600 是 z 层号，不作为可画字段",
                              file=sys.stderr)
                        return 5
                    chosen: int | None = args.field
                elif renderable:
                    chosen = _default_slice_field(sliced, renderable)
                else:
                    chosen = None
                if chosen is not None and not sliced.has(chosen):
                    print(
                        f"出图失败: 切片没有字段 {chosen}（可用: {renderable}）",
                        file=sys.stderr,
                    )
                    return 5
                target = args.png
                out_dir = (
                    target if (target.is_dir() or target.suffix == "")
                    else target.parent
                )
                out_dir.mkdir(parents=True, exist_ok=True)
                try:
                    materials = render_materials(sliced)
                except (ValueError, SilvacoError) as error:
                    print(f"出图失败: 材料切片渲染失败: {error}", file=sys.stderr)
                    return 5
                mat_path = out_dir / f"slice-materials-z{args.z_layer}.png"
                _write_png(mat_path, materials)
                if chosen is not None:
                    try:
                        field_png = render_field(
                            sliced, chosen, scale=args.scale
                        )
                    except (ValueError, SilvacoError) as error:
                        print(f"出图失败: 场量切片渲染失败: {error}",
                              file=sys.stderr)
                        return 5
                    field_path = out_dir / f"slice-field-z{args.z_layer}.png"
                    _write_png(field_path, field_png)
                else:
                    print("3D 切片没有可画场量（仅输出材料图）",
                          file=sys.stderr)
                print(f"切片    {sliced.diagnostics[0]}")
                return 0
            try:
                if payload.dimension == 1:
                    code = (
                        args.field if args.field is not None
                        else default_profile_code(payload)
                    )
                    data = render_profile_1d(payload, code)
                elif not payload.field_codes:
                    # 纯几何结构（CMP/刻蚀终态）：没有场量可画，出材料图
                    data = render_materials(payload)
                else:
                    code = (
                        args.field if args.field is not None
                        else _default_field(payload)
                    )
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


def _default_slice_field(structure: Structure, renderable: list[int]) -> int:
    """3D 切片默认场量：避开层号 600；优先常用物理量。"""
    for code in (115, 149, 100, 124):
        if code in renderable and structure.has(code):
            return code
    return renderable[0]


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
        "analysis": curve_set.analysis,
        "frequency_code": curve_set.frequency_code,
        "suspected_transient": curve_set.suspected_transient,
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
    summary = {
        "kind": "structure",
        "source": str(structure.source),
        "tool": structure.meta.tool,
        "version": structure.meta.version,
        "dimension": structure.dimension,
        "nodes": structure.node_count,
        "triangles": structure.triangle_count,
        "regions": {str(k): v for k, v in sorted(structure.region_materials.items())},
        "electrodes": dict(structure.electrodes),
        "field_codes": list(structure.field_codes),
        "fields": [
            {
                "code": code,
                "name": structure.code_labels.get(code)
                        or describe_structure_code(code).name,
                "unit": describe_structure_code(code).unit,
                "confidence": describe_structure_code(code).confidence,
                "min": _finite(structure.field(code), np.min),
                "max": _finite(structure.field(code), np.max),
            }
            for code in structure.field_codes
        ],
    }
    if structure.depth is not None:
        summary["depth_range"] = [
            float(structure.depth.min()), float(structure.depth.max())
        ]
    if structure.dimension == 3:
        summary["bounds3d"] = list(structure.bounds3d())
        summary["prisms"] = structure.prisms
        summary["z_levels"] = (
            sorted({float(value) for value in structure.xyz[:, 2]})
            if structure.xyz is not None else []
        )
        summary["layer_materials"] = layer_materials(structure)
        summary["diagnostics"] = list(structure.diagnostics)
    return summary


def _finite(values: np.ndarray, reducer) -> float | None:
    finite = values[np.isfinite(values)]
    return float(reducer(finite)) if finite.size else None


def _print_curve_summary(curve_set: CurveSet) -> None:
    print(f"文件     {curve_set.source}")
    print(f"类型     curves  ({curve_set.meta.tool or '?'} {curve_set.meta.version or '?'})")
    if curve_set.meta.created_at:
        print(f"创建时间 {curve_set.meta.created_at}")
    print(f"数据点   {curve_set.points}    跳过行 {curve_set.skipped_rows}")
    if curve_set.analysis != "dc":
        frequency = (
            f"    频点码 {curve_set.frequency_code}"
            if curve_set.frequency_code is not None else ""
        )
        print(f"分析     {curve_set.analysis}{frequency}")
    if curve_set.electrodes:
        print(f"电极     {', '.join(curve_set.electrodes)}")
    if curve_set.unknown_codes:
        print(f"未知码   {', '.join(map(str, curve_set.unknown_codes))}")
    for note in curve_set.diagnostics:
        print(f"提示     {note}")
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
    if structure.dimension == 1:
        print(f"维度     1D（Coord1D，无三角网格）  节点 {structure.node_count}")
    elif structure.dimension == 3:
        print(
            f"维度     3D（mesh three.d）  节点 {structure.node_count}"
            f"  截面三角 {structure.triangle_count}  棱柱 {structure.prisms}"
        )
    else:
        print(f"节点     {structure.node_count}    三角 {structure.triangle_count}")
    if structure.region_materials:
        regions = ", ".join(f"{k}->{v}" for k, v in sorted(structure.region_materials.items()))
        print(f"区域材料 {regions}")
    if structure.electrodes:
        print(f"电极     {', '.join(structure.electrodes)}")
    if structure.dimension == 1 and structure.depth is not None:
        print(f"深度     0..{float(structure.depth.max()):g} um（0 在表面向下）")
    elif structure.dimension == 3 and structure.xyz is not None:
        x0, x1, y0, y1, z0, z1 = structure.bounds3d()
        print(
            f"范围     x {x0:g}..{x1:g}   y {y0:g}..{y1:g}   z {z0:g}..{z1:g}"
        )
        layers = layer_materials(structure)
        if layers:
            print(
                f"分层     {len(layers)} 层"
                f"（z {layers[0]['z']:g}..{layers[-1]['z']:g}，"
                f"每层 {layers[0]['nodes']} 节点）"
            )
    else:
        x0, x1, y0, y1 = structure.bounds()
        print(f"范围     x {x0:g}..{x1:g}   y {y0:g}..{y1:g}")
    for diagnostic in structure.diagnostics:
        print(f"提示     {diagnostic}")
    print()
    header = f"{'码':>6}  {'名称':<32} {'单位':<9} {'可信度':<9} {'最小':>12} {'最大':>12}"
    print(header)
    print("-" * len(header))
    for code in structure.field_codes:
        spec = describe_structure_code(code)
        name = structure.code_labels.get(code) or spec.name
        print(
            f"{code:>6}  {name[:32]:<32} {(spec.unit or '')[:9]:<9} "
            f"{(spec.confidence or '-'):<9} "
            f"{_fmt(_finite(structure.field(code), np.min)):>12} "
            f"{_fmt(_finite(structure.field(code), np.max)):>12}"
        )


def _fmt(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.4g}"


def _plan(args: argparse.Namespace) -> int:
    payload = plan_multideck(deck_path=str(args.path), case=args.case)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(f"计划失败: {payload.get('error')}", file=sys.stderr)
        return 1
    plan = payload["plan"]
    print(f"案例     {payload['case']}  交接 {plan['handoff']}  文件 {plan['handoff_file']}")
    for sec in plan["sections"]:
        print(f"段 {sec['index']}  {sec['simulator']}  "
              f"produces={list(sec['produces'])}  consumes={list(sec['consumes'])}")
        for tr in sec["transformations"]:
            print(f"  注入  {tr['kind']}: {tr['injected']}  ({tr['reason']})")
    for note in plan.get("limitations") or []:
        print(f"  ! {note}")
    print(f"计划文件 {payload['plan_file']}")
    return 0


def _pipeline(args: argparse.Namespace) -> int:
    payload = run_multistage(deck_path=str(args.path), case=args.case,
                             wait_timeout_s=args.wait_timeout)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(f"执行失败: {payload.get('error')}", file=sys.stderr)
        return 1
    print(f"管线     {payload['pipeline_id']}  交接 {payload['handoff']}")
    for stage in payload["stages"]:
        print(f"段 {stage['stage']}  {stage['simulator']:<8} {stage['state']}"
              + (f"  {stage.get('duration_s')}s" if stage.get("duration_s") else ""))
        for line in stage.get("diagnosis") or []:
            print(f"  ! {line}")
    for note in payload.get("limitations") or []:
        print(f"  ! {note}")
    return 0


def _detect(args: argparse.Namespace) -> int:
    info = detect_silvaco(probe_banner=not args.no_probe)
    if args.json:
        print(json.dumps(info.as_dict(), ensure_ascii=False, indent=2))
        return 0 if info.available else 1

    print(f"安装根   {info.root}")
    print(f"启动器   {info.launcher}")
    license_info = info.license
    print(f"授权     {license_info.model}"
          + (f"  ({license_info.note})" if license_info.note else ""))
    resources = info.resources
    print(f"算力     CPU {resources.cpu_count}  内存 {resources.memory_gb} GB"
          f"  建议并发 {resources.suggested_concurrency}")
    if info.examples:
        print(f"示例库   {info.examples}")
    for name, simulator in info.simulators.items():
        versions = ", ".join(simulator.versions) or "-"
        banner = simulator.banner
        if banner and banner.ok:
            print(f"{name:<8} 版本 {banner.version}  已装 {versions}  "
                  f"已授权 {len(banner.licensed_products)} 项  "
                  f"未授权 {len(banner.unlicensed_products)} 项")
        else:
            print(f"{name:<8} 已装 {versions}  (未探测 banner)")
    for issue in info.issues:
        print(f"  ! {issue}")
    return 0 if info.available else 1


def _check(args: argparse.Namespace) -> int:
    reports = []
    for path in args.paths:
        if not path.is_file():
            print(f"文件不存在: {path}", file=sys.stderr)
            reports.append({"path": str(path), "ok": False,
                            "errors": [{"message": "文件不存在"}]})
            continue
        reports.append(check_deck(path).as_dict())

    if args.json:
        payload = reports[0] if len(reports) == 1 else reports
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for report in reports:
            _print_check(report)
    return 0 if all(r.get("ok") for r in reports) else 1


def _print_check(report: dict) -> None:
    status = "OK" if report.get("ok") else "ERROR"
    print(f"{report['path']}  [{status}]  "
          f"simulator={report.get('simulator')}  "
          f"statements={report.get('statements')}")
    for level, key in (("E", "errors"), ("W", "warnings"), ("I", "infos")):
        for issue in report.get(key) or []:
            line = f":{issue['line']}" if issue.get("line") else ""
            print(f"  {level} {issue['code']}{line}  {issue['message']}")


def _run(args: argparse.Namespace) -> int:
    payload = submit_deck(
        deck_path=str(args.path),
        case=args.case,
        mode=args.mode,
        timeout_s=args.timeout,
        strict=args.strict,
        force=args.force,
        wait=args.wait,
        probe_of=args.probe_of,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1

    if not payload.get("ok"):
        print(f"提交失败: {payload.get('error')}", file=sys.stderr)
        for issue in (payload.get("check") or {}).get("errors", []):
            print(f"  E {issue['code']}: {issue['message']}", file=sys.stderr)
        return 1

    job = payload["job"]
    print(f"作业     {job['job_id']}  状态 {job['state']}")
    print(f"案例     {payload['case']}  求解器 {payload['simulator']}")
    print(f"deck     {job['deck']}")
    print(f"输出     {job['stdout_path']}")
    check = payload.get("check") or {}
    print(f"静态检查 {'OK' if check.get('ok') else '有错误'}")
    if args.wait and payload.get("wait"):
        final = payload["wait"]
        print(f"结果     {final['state']}"
              + (f"  诊断 {final['diagnosis']}" if final.get("diagnosis") else ""))
    return 0


def _status(args: argparse.Namespace) -> int:
    payload = job_status(job_id=args.job_id, case=args.case, tail_lines=args.tail)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1

    if not payload.get("ok"):
        print(payload.get("error", "查询失败"), file=sys.stderr)
        return 1
    if "jobs" in payload:
        for job in payload["jobs"]:
            print(f"{job['job_id']}  {job['state']:<9} {job['case']:<20} "
                  f"{job['simulator']}  {job.get('duration_s')}s")
        return 0

    print(f"作业     {payload['job_id']}  状态 {payload['state']}")
    print(f"案例     {payload['case']}  求解器 {payload['simulator']}")
    if payload.get("pid"):
        print(f"进程     {payload['pid']}")
    if payload.get("duration_s") is not None:
        print(f"耗时     {payload['duration_s']}s")
    if payload.get("returncode") is not None:
        print(f"退出码   {payload['returncode']}")
    for line in payload.get("diagnosis") or []:
        print(f"  ! {line}")
    artifacts = payload.get("artifacts") or []
    if artifacts:
        print("产物     " + ", ".join(a["path"] for a in artifacts))
    tail = payload.get("stdout_tail") or []
    if tail:
        print("--- stdout 尾部 ---")
        for line in tail:
            print(line)
    return 0


def _results(args: argparse.Namespace) -> int:
    payload = collect_case_results(
        job_id=args.job,
        case=args.case,
        x_code=args.x,
        y_codes=args.y,
        field_code=args.field,
        structure=args.structure,
        log=args.log,
        render=not args.no_render,
        recipe_id=args.recipe,
        vd=args.vd,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(payload.get("error", "读取失败"), file=sys.stderr)
        return 1

    print(f"案例     {payload['case']}  作业状态 {payload.get('job_state')}")
    record = payload.get("record") or {}
    if record.get("deck", {}).get("sha256"):
        print(f"记录     {record.get('record_id')}  deck sha256 {record['deck']['sha256'][:12]}…")
    extract = payload.get("extract") or {}
    scalars = extract.get("scalars") or []
    if scalars:
        print("extract  标量:")
        for item in scalars:
            print(f"  {item['name']} = {item['value']:.6g}   ({item['source']})")
    curves = extract.get("curves") or []
    if curves:
        print("extract  曲线:")
        for item in curves:
            print(f"  {item['name']}  {item['points']} 点   ({item['source']})")
    values = payload.get("values") or []
    if values:
        print("派生值   (结果契约信封):")
        for item in values:
            value = item.get("value")
            shown = f"{value:.6g}" if isinstance(value, (int, float)) else "None"
            print(f"  {item['name']} = {shown} {item.get('unit') or ''}  "
                  f"[{item.get('source')}/{item.get('verification')}]  {item.get('recipe') or '-'}")
            for note in filter(None, [item.get("note")]):
                print(f"      ! {note}")
    for png in payload.get("pngs") or []:
        print(f"图像     {png['path']}  ({png['bytes']} bytes)")
    curve_info = payload.get("curves") or {}
    for note in curve_info.get("diagnostics") or []:
        print(f"  ! {note}")
    for note in (payload.get("notes") or []) + (extract.get("notes") or []):
        print(f"  ! {note}")
    return 0


def _record(args: argparse.Namespace) -> int:
    try:
        data = json.loads(args.file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"读取 {args.file} 失败: {error}", file=sys.stderr)
        return 2
    values = data.get("values") if isinstance(data, dict) else data
    payload = record_case_values(values=values, job_id=args.job, case=args.case)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(payload.get("error", "写入失败"), file=sys.stderr)
        return 1

    print(f"记录   {payload['record_id']}   案例 {payload['case']}")
    for item in payload["values"]:
        unit = item.get("unit") or ""
        print(f"  {item['name']} = {item['value']:.6g} {unit}  "
              f"[{item.get('source')}/{item.get('verification')}]")
    if payload.get("invalidated"):
        print(f"  ! 因输入变化被降级: {', '.join(payload['invalidated'])}")
    return 0


def _load_points_argument(raw: str):
    """``--points`` 既接受文件路径，也接受内联 JSON（以 ``[`` 或 ``{`` 开头）。"""
    text = raw.strip()
    if text.startswith("[") or text.startswith("{"):
        data = json.loads(text)
    else:
        data = json.loads(Path(raw).read_text(encoding="utf-8"))
    return data.get("points") if isinstance(data, dict) else data


def _sweep_plan(args: argparse.Namespace) -> int:
    try:
        points = _load_points_argument(args.points)
    except (OSError, json.JSONDecodeError) as error:
        print(f"读取点集失败: {error}", file=sys.stderr)
        return 2
    payload = plan_multisweep(
        deck_path=str(args.deck), points=points, case=args.case,
        sweep_id=args.sweep_id, point_timeout_s=args.point_timeout,
        total_budget_s=args.budget, stop_condition=args.stop_condition,
        on_point_failure=args.on_failure,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(payload.get("error", "计划失败"), file=sys.stderr)
        return 1
    budget = payload["budget"]
    print(f"扫描计划 {payload['sweep_id']}   案例 {payload['case']}   "
          f"求解器 {payload['simulator']}")
    print(f"计划     {payload['plan']}")
    print(f"点数     {len(payload['points'])}   并发 {budget['max_concurrency']}   "
          f"失败策略 {budget['on_point_failure']}")
    for point in payload["points"]:
        print(f"  {point['name']}: {point['case_name']}  {point['deck']}")
    return 0


def _sweep_run(args: argparse.Namespace) -> int:
    payload = run_multisweep(
        sweep_id=args.sweep, wait=args.wait, wait_timeout_s=args.wait_timeout
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok") and "points" not in payload:
        print(payload.get("error", "执行失败"), file=sys.stderr)
        return 1
    print(f"扫描     {payload['sweep_id']}   点数 {len(payload['points'])}   "
          f"状态 {payload['counts']}")
    for point in payload["points"]:
        print(f"  {point['name']:<8} {point['state']:<14} {point['case']}")
    return 0 if payload.get("ok") else 1


def _sweep_results(args: argparse.Namespace) -> int:
    payload = collect_sweep_results(sweep_id=args.sweep)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(payload.get("error", "汇总失败"), file=sys.stderr)
        return 1
    print(f"扫描     {payload['sweep_id']}   矩阵 {payload['matrix']}")
    print(f"指标     {', '.join(payload['value_names']) or '（无）'}")
    for row in payload["rows"]:
        cells = ", ".join(
            f"{name}={row['values'][name]['value']}"
            f"[{row['values'][name]['verification']}]"
            for name in payload["value_names"] if name in row["values"]
        )
        print(f"  {row['point']:<8} {row['state']:<14} {cells}")
    return 0


def _profile(args: argparse.Namespace) -> int:
    x_range = None
    if args.x_range is not None:
        x_range = [args.x_range[0], args.x_range[1], int(args.x_range[2])]
    payload = collect_profile(
        path=str(args.path) if args.path else None,
        case=args.case,
        structure=args.structure,
        xs=args.xs,
        x_range=x_range,
        x_step=args.x_step,
        mesh_nodes=args.mesh_nodes,
        intervals=args.interval,
        write_csv=not args.no_csv,
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0 if payload.get("ok") else 1
    if not payload.get("ok"):
        print(payload.get("error", "轮廓失败"), file=sys.stderr)
        return 1
    sampling = payload["sampling"]
    print(f"结构     {payload['source']}")
    print(f"采样     {sampling}")
    print(f"点数     {payload['points']}")
    for item in payload["intervals"]:
        low, high = item["interval"]
        print(f"  [{low:g}, {high:g}]  min={item['min']}  max={item['max']}  "
              f"mean={item['mean']}  n={item['count']}  nan={item['nan_count']}")
    for note in payload.get("notes") or []:
        print(f"  ! {note}")
    if payload.get("csv"):
        print(f"CSV      {payload['csv']}")
        print(f"口径     {payload['sampling_file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
