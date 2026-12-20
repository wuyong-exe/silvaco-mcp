#!/usr/bin/env python
"""能力边界闸门（gate）的机器辅助：给一份 deck，判定它落在哪个 pack、是否超界。

规则见 `skills/silvaco-core/references/gate.md`。本脚本**只读 deck、只给建议**，
不改 deck、不跑仿真。退出码：0 = allow，2 = 需要参考 deck（未验证），3 = 拒绝。

用法::

    python classify_request.py <deck.in>
    python classify_request.py <deck.in> --text
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SUPPORTED = {"athena", "atlas"}
PIPELINE_SEQUENCE = ("athena", "atlas")

#: extract 想算的指标 → 可替代配方（其余一律视为无替代）
EXTRACT_RECIPES = {
    "vt": "mos.vt.max-slope@1",
    "vth": "mos.vt.max-slope@1",
}

#: 语料里常见的 extract 指标名（用于识别"想算什么"）
EXTRACT_TOKENS = (
    "vt", "vth", "tox", "xj", "bv", "gm", "isub", "conc", "thick",
    "sheet", "rho", "doping", "width", "area", "cap",
)

#: 未验证的领域特征（命中则 R4：要参考 deck，结论标未验证）
#: 注：athena 的 implant 新写 deck 仍 R4；1D（Coord1D）产物读取本身已验证。
#: ``diffuse`` 同时承载已验证的热氧化，不在这里整句拦截。
ATHENA_UNVERIFIED = {
    "implant": r"(?im)^\s*implant\b",
    "lithography": r"(?im)^\s*(illumination|layout|image|projection|pupil\.filter)\b",
    "stress": r"(?im)^\s*(stress|stress\.relax)\b",
}
ATLAS_UNVERIFIED = {
    "beam": r"(?im)^\s*beam\b",
    "thermal": r"(?im)^\s*(thermal|heat)\b",
    "optical": r"(?im)^\s*(optical|opto)\b",
    "mixedmode": r"(?im)^\s*(mixedmode|circuit)\b",
}

#: 读取已验证的领域特征：产物解析/分类/出图/原语已验证，但新写 deck 仍需参考 deck。
#: 命中只给 allow + warning（不硬拒）——脚本只看 deck 文本，无法区分
#: "读已有产物"与"新写 deck"，硬拒会误挡读取路径；新写约束由 gate.md/pack 要求 agent。
ATLAS_READ_VERIFIED = {
    "ac": r"(?im)^\s*(solve\s+ac|ac\s)",
    # 瞬态特征与 log.py 的 _deck_is_transient 对齐：
    # solve tran / tran / transient，或非注释行含时间步进关键字。
    "transient": (
        r"(?im)^\s*(?:solve\s+tran\b|tran\b|"
        r"[^#\n]*\b(?:tfinal|tstep|tstop|ramptime|transient)\b)"
    ),
    "3d": r"(?im)^\s*(mesh\s+three\.d\b|z\.mesh\b)",
}

_READ_VERIFIED_WARNINGS = {
    "ac": "读取已验证：新写 deck 仍需参考 deck；派生结论不得标已验证"
          "（AC 小信号 solve ac）",
    "transient": "读取已验证：新写 deck 仍需参考 deck；派生结论不得标已验证"
                 "（瞬态 solve tran/transient）",
    "3d": "读取已验证：新写 deck 仍需参考 deck；派生结论不得标已验证"
          "（3D 结构 mesh three.d：摘要可读；按 z 层切片出图；"
          "不做体渲染/等值面/表面指标；surface_profile 显式拒绝）",
}


def _go_targets(text: str) -> list[str]:
    return [item.lower() for item in re.findall(r"(?im)^\s*go\s+(\w+)", text)]


def _extract_metrics(text: str) -> list[str]:
    metrics: list[str] = []
    for match in re.finditer(r"(?im)^\s*extract\b[^\n]*$", text):
        line = match.group(0)
        named = re.search(r"\bname\s*=\s*(\w+)", line, re.I)
        tokens = [named.group(1).lower()] if named else []
        if not tokens:
            tokens = [token for token in EXTRACT_TOKENS
                      if re.search(rf"\b{re.escape(token)}\b", line, re.I)]
        for token in tokens:
            if token not in metrics:
                metrics.append(token)
    return metrics


def _domain_hits(solver: str, text: str) -> list[str]:
    tables = [ATHENA_UNVERIFIED, ATLAS_UNVERIFIED] if solver == "both" else [
        ATHENA_UNVERIFIED if solver == "athena" else ATLAS_UNVERIFIED
    ]
    hits: list[str] = []
    for table in tables:
        for name, pattern in table.items():
            if name not in hits and re.search(pattern, text):
                hits.append(name)
    return hits


def _read_verified_hits(solver: str, text: str) -> list[str]:
    """命中读取已验证特征（目前都是 atlas 侧）；新写 deck 仍按 R4。"""
    if solver not in ("atlas", "both"):
        return []
    return [
        name for name, pattern in ATLAS_READ_VERIFIED.items()
        if re.search(pattern, text)
    ]


def _attach_read_verified(result: dict, solver: str, text: str) -> dict:
    """读取已验证：allow + warning，不硬拒、不进入 also_unverified。"""
    hits = _read_verified_hits(solver, text)
    if not hits:
        return result
    result.setdefault("read_verified", hits)
    result.setdefault("gates", []).append({
        "gate": "G3", "script": None,
        "reason": f"读取已验证领域: {hits}（读取放行；新写 deck 仍 R4）",
    })
    warnings = result.setdefault("warnings", [])
    for name in hits:
        warning = _READ_VERIFIED_WARNINGS[name]
        if warning not in warnings:
            warnings.append(warning)
    return result


def _attach_domain(result: dict, solver: str, text: str) -> dict:
    """复合闸门：已因其它规则拒绝时，把同时命中的未验证领域一并告知。"""
    hits = _domain_hits(solver, text)
    if hits:
        result.setdefault("gates", []).append({
            "gate": "G3", "script": "R4",
            "reason": f"同时含未验证领域: {hits}",
        })
        result["also_unverified"] = hits
        result.setdefault("warnings", []).append(
            f"同时含未验证领域 {hits}；若改走参考 deck 路径，结论需标 unverified"
        )
    return _attach_read_verified(result, solver, text)


def classify(text: str) -> dict:
    targets = _go_targets(text)
    unique = list(dict.fromkeys(targets))
    gates: list[dict] = []
    warnings: list[str] = []

    if not targets:
        return {
            "ok": False, "action": "reject", "gate": "G0", "script": None,
            "reason": "deck 没有 go 语句，无法判定求解器",
            "gates": [], "warnings": [],
        }

    # G1 求解器
    unsupported = sorted({item for item in targets if item not in SUPPORTED})
    if unsupported:
        gates.append({"gate": "G1", "script": "R1",
                      "reason": f"不支持的求解器 {unsupported}"})
        return {
            "ok": False, "action": "reject", "gate": "G1", "script": "R1",
            "reason": f"请求需要 {unsupported}，本工具只支持 atlas / athena",
            "gates": gates, "warnings": warnings,
        }

    # G4 跨求解器
    if len(set(targets)) > 1:
        if tuple(unique[:2]) != PIPELINE_SEQUENCE or len(unique) > 2:
            gates.append({"gate": "G4", "script": "R6",
                          "reason": f"段序列 {unique} 不是 athena → atlas"})
            return _attach_domain({
                "ok": False, "action": "reject", "gate": "G4", "script": "R6",
                "reason": f"只支持 athena → atlas 的段序；收到 {unique}",
                "gates": gates, "warnings": warnings,
            }, "both", text)
        gates.append({"gate": "G4", "script": None,
                      "reason": "athena → atlas，走 pipeline pack"})
        warnings.append("pipeline 只在 mos1ex01 一例上验证过；其余组合需参考 deck")

    solver = unique[0] if len(unique) == 1 else "both"

    # G2 DeckBuild 语句
    if re.search(r"(?im)^\s*extract\b", text):
        metrics = _extract_metrics(text)
        covered = {name: EXTRACT_RECIPES[name] for name in metrics
                   if name in EXTRACT_RECIPES}
        uncovered = [name for name in metrics if name not in EXTRACT_RECIPES]
        gates.append({"gate": "G2", "script": "R2",
                      "reason": f"extract 指标 {metrics}",
                      "covered": covered, "uncovered": uncovered})
        if uncovered or not metrics:
            return _attach_domain({
                "ok": False, "action": "reject", "gate": "G2", "script": "R2",
                "reason": "extract 依赖 DeckBuild，启动器下被忽略；"
                          f"可替代配方只覆盖 {sorted(EXTRACT_RECIPES)}",
                "extract_metrics": metrics, "covered": covered,
                "uncovered": uncovered, "gates": gates, "warnings": warnings,
            }, solver, text)
        warnings.append("extract 用配方替代：" + ", ".join(
            f"{name}→{recipe}" for name, recipe in covered.items()))

    if re.search(r"(?im)^\s*(loop|assign|l\.end)\b", text):
        gates.append({"gate": "G2", "script": "R3",
                      "reason": "原生 loop/assign 不可用（启动器下挂起）"})
        return _attach_domain({
            "ok": False, "action": "reject", "gate": "G2", "script": "R3",
            "reason": "原生 loop/assign 不可用；改用 plan_sweep 的显式点列表",
            "gates": gates, "warnings": warnings,
        }, solver, text)
    if re.search(r'\$["\']', text):
        gates.append({"gate": "G2", "script": "R3",
                      "reason": "含 DeckBuild 变量引用 $\"...\""})
        return _attach_domain({
            "ok": False, "action": "reject", "gate": "G2", "script": "R3",
            "reason": "跨段 DeckBuild 变量不支持；显式写出取值",
            "gates": gates, "warnings": warnings,
        }, solver, text)

    # G3 领域
    hits = _domain_hits(solver, text)
    if hits:
        gates.append({"gate": "G3", "script": "R4",
                      "reason": f"未验证领域特征: {hits}"})
        return _attach_read_verified({
            "ok": False, "action": "require_reference", "gate": "G3", "script": "R4",
            "reason": f"场景含未验证领域 {hits}；需要参考 deck/示例，结论标 unverified",
            "unverified_features": hits, "gates": gates, "warnings": warnings,
        }, solver, text)

    gates.append({"gate": "G3", "script": None,
                  "reason": "未命中已知未验证特征（仍需对照 COVERAGE.md）"})
    if re.search(r"(?im)^\s*tonyplot\b", text):
        warnings.append("tonyplot 语句会被忽略（独立模式）；出图走 read_results")
    return _attach_read_verified({
        "ok": True, "action": "allow", "gate": None, "script": None,
        "solver": solver, "reason": "未命中拒绝/未验证规则",
        "gates": gates, "warnings": warnings,
    }, solver, text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Silvaco deck 能力边界闸门")
    parser.add_argument("deck", type=Path)
    parser.add_argument("--text", action="store_true", help="人类可读输出")
    args = parser.parse_args(argv)

    text = args.deck.read_text(encoding="latin-1", errors="replace")
    result = classify(text)
    if args.text:
        print(f"动作    {result['action']}  闸门 {result.get('gate')}  "
              f"话术 {result.get('script')}")
        print(f"原因    {result['reason']}")
        for gate in result["gates"]:
            print(f"  - {gate['gate']}: {gate['reason']}")
        for warning in result["warnings"]:
            print(f"  ! {warning}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"allow": 0, "require_reference": 2, "reject": 3}[result["action"]]


if __name__ == "__main__":
    raise SystemExit(main())
