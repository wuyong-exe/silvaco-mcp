"""MCP 服务入口。

工具只做参数校验与序列化，真正的逻辑在 ``silvaco_mcp.exec`` 下——
这样不启动 MCP 也能测，也能被 CLI 复用。

信任边界：``run_deck`` 执行的是调用方提供的 deck，等价于以当前用户权限
运行任意仿真脚本。本服务只应在可信的本地环境使用；不要把本服务暴露给
不可信 agent / 网络 / prompt（prompt injection 可诱导执行任意 deck）。
"""

from __future__ import annotations

import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import __version__
from .config import load_settings
from .exec.api import (
    cancel_job as _cancel_job,
    get_job_status as _get_job_status,
    plan_deck as _plan_deck,
    plan_sweep as _plan_sweep,
    read_results as _read_results,
    record_values as _record_values,
    run_deck as _run_deck,
    run_pipeline as _run_pipeline,
    run_sweep as _run_sweep,
    surface_profile as _surface_profile,
    sweep_results as _sweep_results,
)
from .exec.check import check_deck as _check_deck
from .exec.detect import detect_silvaco as _detect_silvaco

mcp = FastMCP(
    "silvaco-mcp",
    instructions=(
        "Silvaco TCAD 工具层。detect_silvaco / check_deck 只读；"
        "run_deck 会以当前用户权限执行调用方提供的 deck；"
        "请仅用于可信本地环境，不要把本服务暴露给不可信 agent / 输入"
        "（prompt injection 可诱导任意 deck 执行）。"
    ),
)

# mcp 1.27.2 的 FastMCP 没有 version 参数，未设置时握手回落到 SDK 自己的
# 版本号（1.27.2），调用方会把 SDK 版本误当成服务版本。这里显式对齐包版本。
mcp._mcp_server.version = __version__


@mcp.tool()
def detect_silvaco(probe_banner: bool = True) -> dict:
    """探测本机 Silvaco 安装。

    返回安装根、启动器、各求解器版本、授权类型、可用算力与探测问题。

    ``probe_banner=True`` 会执行 ``silvaco.exe <app> -h`` 读取产品授权状态；
    设为 False 时只做文件系统扫描，不启动任何进程。
    """
    return _detect_silvaco(probe_banner=probe_banner).as_dict()


@mcp.tool()
def check_deck(path: str) -> dict:
    """静态检查一个 deck（不执行）。

    返回错误 / 警告 / 提示三级问题列表与识别到的求解器。
    ``ok=false`` 表示几乎必然跑不起来。
    """
    report = _check_deck(Path(path).expanduser())
    return report.as_dict()


@mcp.tool()
def run_deck(
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
    mode: str = "full",
    timeout_s: float | None = None,
    strict: bool = False,
    force: bool = False,
    wait: bool = False,
    wait_timeout_s: float = 600.0,
    probe_of: str | None = None,
) -> dict:
    """提交一个 deck 到案例工作区并异步执行，返回 job_id。

    参数二选一：``deck_path``（已有文件）或 ``deck_text``（deck 内容）。
    ``mode`` 只是标签（probe/full），不会改写 deck——粗网格探针版本请自行提供。
    ``probe_of`` 把探针记录关联到全量：全量已跑填其 ``job_id``，全量未跑填全量 deck
    的 sha256（探针可先于全量运行）；只写入记录，不改 deck。
    ``strict=True`` 时静态检查有 error 就拒绝运行。
    ``force=True`` 允许运行多求解器 deck（默认拒绝：启动器无法在工具间切换）。
    ``wait=True`` 会阻塞到作业结束（最长 ``wait_timeout_s``），适合手工调试。

    注意：这会在本机以当前用户权限运行 Silvaco 求解器，等价于运行任意仿真
    脚本；仅用于可信本地环境，不要把不可信 prompt/deck 直接交给本工具
    （prompt injection 可诱导任意 deck 执行）。
    """
    return _run_deck(
        deck_path=deck_path,
        deck_text=deck_text,
        case=case,
        mode=mode,
        timeout_s=timeout_s,
        strict=strict,
        force=force,
        wait=wait,
        wait_timeout_s=wait_timeout_s,
        probe_of=probe_of,
    )


@mcp.tool()
def plan_deck(
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
) -> dict:
    """为多求解器 deck（athena → atlas）生成显式分段计划，**不运行**。

    返回段序列、交接方式、每处注入的 transformations、produces/consumes。
    计划落盘到 ``cases/<case>/plan.json``；确认后用 run_pipeline 执行。
    """
    return _plan_deck(deck_path=deck_path, deck_text=deck_text, case=case)


@mcp.tool()
def run_pipeline(
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str | None = None,
    wait_timeout_s: float = 1800.0,
) -> dict:
    """按 ExecutionPlan 串行执行各段（athena → atlas）。

    每段一个 job；前段非 done 时后段标记 blocked 不执行。
    DeckBuild auto-interface 的隐式交接会以 ``mesh infile=`` 注入，
    注入处全部记录在计划里。结果读取用 read_results(case=…)。
    """
    return _run_pipeline(deck_path=deck_path, deck_text=deck_text,
                         case=case, wait_timeout_s=wait_timeout_s)


@mcp.tool()
def get_job_status(
    job_id: str | None = None,
    case: str | None = None,
    tail_lines: int = 40,
) -> dict:
    """查询作业状态。

    不传 ``job_id`` 时返回最近的作业列表。作业状态为
    queued / running / done / failed / cancelled / timeout；
    失败时 ``diagnosis`` 会指出 stdout 里的 ERROR 行。
    """
    return _get_job_status(job_id=job_id, case=case, tail_lines=tail_lines)


@mcp.tool()
def cancel_job(job_id: str, case: str | None = None) -> dict:
    """终止一个仍在运行的作业（连同 Silvaco 派生的子进程）。

    超时的作业默认不会被杀死；只有本工具会真正终止进程。
    """
    return _cancel_job(job_id=job_id, case=case)


@mcp.tool()
def read_results(
    job_id: str | None = None,
    case: str | None = None,
    x_code: int | None = None,
    y_codes: list[int] | None = None,
    field_code: int | None = None,
    render: bool = True,
    recipe_id: str | None = None,
    vd: float | None = None,
) -> dict:
    """读取一个案例的结果。

    返回顺序体现优先级：extract 标量 → 曲线 → 云图 → 派生值信封。
    ``render=True`` 会把曲线与云图渲染成 PNG 写到 ``<case>/results/``。

    ``recipe_id="mos.vt.max-slope@1"`` 可对指定信号运行 Vt 提取
    （需 ``x_code``=栅压码、``y_codes``=[漏电流码]、``vd``=漏压声明值）。
    """
    return _read_results(
        job_id=job_id,
        case=case,
        x_code=x_code,
        y_codes=y_codes,
        field_code=field_code,
        render=render,
        recipe_id=recipe_id,
        vd=vd,
    )


@mcp.tool()
def record_values(
    values: list[dict],
    job_id: str | None = None,
    case: str | None = None,
) -> dict:
    """把你自己算出的派生值写入实验记录（证据链）。

    每个值至少给 ``name`` 与 ``value``；建议同时给 ``unit``、``recipe``
    （来源说明）、``inputs``（产出的结构/曲线文件）与 ``params``。
    本工具会把输入文件的 sha256 钉进记录，文件日后被改动则对应值自动
    降级为 ``failed``。

    **策略**：agent 自算值一律记为 ``unverified``——"通过"状态只留给能
    机器复算的内置配方。要声明验证状态，请改用配方（``read_results``）。
    """
    return _record_values(values=values, job_id=job_id, case=case)


@mcp.tool()
def plan_sweep(
    points: list[dict],
    deck_path: str | None = None,
    deck_text: str | None = None,
    case: str = "sweep",
    sweep_id: str | None = None,
    point_timeout_s: float | None = None,
    total_budget_s: float | None = None,
    stop_condition: str | None = None,
    on_point_failure: str = "continue",
) -> dict:
    """从基准 deck + 显式点列表生成参数扫描计划（只出计划，不执行）。

    ``points`` 形如 ``[{"name": "t1.0", "params": {"time": 1.0}}, ...]``——
    **点集必须由你显式给出**，工具不做笛卡尔积、不内置任何点集。每处改写
    都会记进 ``transformations``（原文/注入/理由），原 deck 的 sha256 入计划；
    结构输出名会被改成互不覆盖的纯文件名。
    """
    return _plan_sweep(
        deck_path=deck_path, deck_text=deck_text, points=points, case=case,
        sweep_id=sweep_id, point_timeout_s=point_timeout_s,
        total_budget_s=total_budget_s, stop_condition=stop_condition,
        on_point_failure=on_point_failure,
    )


@mcp.tool()
def run_sweep(
    sweep_id: str,
    wait: bool = False,
    wait_timeout_s: float = 600.0,
) -> dict:
    """执行已落盘的扫描计划：每点一个 job / 一份记录，共用同一个 ``sweep_id``。

    失败点默认 ``continue``（记录后继续，见计划里的 ``on_point_failure``）；
    总预算耗尽时剩余点标 ``skipped_budget``。
    """
    return _run_sweep(
        sweep_id=sweep_id, wait=wait, wait_timeout_s=wait_timeout_s
    )


@mcp.tool()
def surface_profile(
    path: str | None = None,
    case: str | None = None,
    structure: str | None = None,
    xs: list[float] | None = None,
    x_range: list[float] | None = None,
    x_step: float | None = None,
    mesh_nodes: bool = False,
    intervals: list[list[float]] | None = None,
    write_csv: bool = True,
) -> dict:
    """结构表面轮廓 h(x) 与区间统计（**数学原语，不是物理指标**）。

    采样口径四选一**必填**、没有默认值：``xs`` / ``x_range=[x0,x1,n]`` /
    ``x_step`` / ``mesh_nodes``。口径随结果与 CSV sidecar 返回；``mesh_nodes``
    （按网格节点 x 取样）会附均值警示——网格非均匀时 mean 可差数个百分点。
    输入可以是 ``path``（.str 文件）或 ``case``（+ ``structure`` 文件名）。
    """
    return _surface_profile(
        path=path, case=case, structure=structure, xs=xs, x_range=x_range,
        x_step=x_step, mesh_nodes=mesh_nodes, intervals=intervals,
        write_csv=write_csv,
    )


@mcp.tool()
def sweep_results(sweep_id: str) -> dict:
    """汇总同一 ``sweep_id`` 下的扫描结果：点 × 指标矩阵。

    每格带 ``verification`` 状态；失败点保留行并给 ``state`` / ``diagnosis``；
    同时写出 ``sweeps/<id>/matrix.csv``。不做趋势判断或排序。
    """
    return _sweep_results(sweep_id=sweep_id)


@mcp.resource("silvaco://install")
def install_resource() -> str:
    """本机安装信息（探测结果），供客户端读取而不必调用工具。"""
    return json.dumps(
        _detect_silvaco(probe_banner=False).as_dict(),
        ensure_ascii=False,
        indent=2,
    )


@mcp.resource("silvaco://config")
def config_resource() -> str:
    """当前运行配置（工作区、并发、超时）。"""
    settings = load_settings()
    return json.dumps(
        {
            "install_root": str(settings.install_root) if settings.install_root else None,
            "workspace_root": str(settings.workspace_root),
            "max_concurrency": settings.max_concurrency,
            "job_timeout_s": settings.job_timeout_s,
            "max_retries": settings.max_retries,
        },
        ensure_ascii=False,
        indent=2,
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
