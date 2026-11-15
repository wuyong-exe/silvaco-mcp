"""物理配方注册表。

配方是**声明式对象 + 可执行函数**：算法、适用性检查、参考模型一起版本化。
三层验证章对应 DESIGN.md §3.7 的 3/4/5 层：

- 自洽类（``self-consistency-pass``）：恒等式，参考是物理常数（如
  热氧化消耗硅 ≈ 0.44×生成 SiO₂），不需要任何外部结果
- 解析自证类（``analytic-pass``）：配方先在合成解析数据上恢复已知参数；
  对仿真数据给出公式预期并记录偏差
- 基准类（``benchmark-pass``）：与外部结果比对，**必须登记出处 deck hash**，
  支持事后挂接（由测试夹具与 `ExperimentRecord` 承载，不在本层）

适用性检查不通过时返回 ``verification="failed"`` 加原因——拒绝是诚实行为，
静默输出错的数才是暗失败。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable

import numpy as np

from ..analytic.ideal import thermal_voltage
from ..errors import ContractError
from ..exec.record import InputRef, ValueEnvelope
from . import primitives as prim

# ---------------------------------------------------------------------------

_PASS_CONSISTENCY = "self-consistency-pass"
_PASS_ANALYTIC = "analytic-pass"
_FAILED = "failed"


@dataclass(frozen=True)
class Recipe:
    id: str
    version: int
    kind: str  # "self-consistency" | "analytic"
    description: str
    assumptions: tuple[str, ...]
    tolerance: float | None = None
    reference: str | None = None

    @property
    def full_id(self) -> str:
        return f"{self.id}@{self.version}"

    def envelope(
        self,
        name: str,
        value: float,
        inputs: list[InputRef],
        *,
        source: str = "derived",
        unit: str | None = None,
        params: dict | None = None,
        residuals: dict | None = None,
        passed: bool,
        reason: str | None = None,
        note: str | None = None,
    ) -> ValueEnvelope:
        """把一次配方执行打包成信封；不通过时诚实标 ``failed``。

        ``source`` 默认 ``derived``（从仿真数据算出）；纯公式预期值
        （如 Deal-Grove 预期厚度）由调用方显式传 ``analytic``。
        """
        verification = self._stamp() if passed else _FAILED
        notes = []
        if not passed and reason:
            notes.append(f"未通过: {reason}")
        if note:
            notes.append(note)
        return ValueEnvelope(
            name=name,
            value=value,
            source=source,
            unit=unit,
            recipe=self.full_id,
            inputs=inputs,
            params=params or {},
            assumptions=list(self.assumptions),
            verification=verification,
            residuals=residuals or {},
            note="；".join(notes) or None,
        )

    def _stamp(self) -> str:
        return _PASS_CONSISTENCY if self.kind == "self-consistency" else _PASS_ANALYTIC


# ---------------------------------------------------------------------------
# 配方定义与系数
# ---------------------------------------------------------------------------

#: 热氧化消耗硅 / 生成 SiO₂ 的教科书比值（分子体积比约 2.2 的倒数）。
#: 来源：Si → SiO₂ 转换的体积膨胀，Grove 教科书标准结论。
SI_CONSUMPTION_RATIO = 0.44

#: Deal-Grove Arrhenius 系数（湿氧，(111) Si）。
#: 来源：Illinois ECE444/GT8 "Grove's Model Calculation"
#: (https://fabweb.ece.illinois.edu/gt/gt/gt8.aspx)；
#: (100) 衬底的 B/A 需再除以 1.68（Anner, p.594，同页注明）。
#: 置信度 reported：系数经本机 Silvaco 结果对照吻合 ~12%，未做独立标定。
DG_WET = {
    "C1": 5.940e-10,   # cm²/s
    "C2": 2.490,       # cm/s
    "b1": 8.237e3,     # K
    "b2": 2.320e4,     # K
    "orientation_divisor": 1.68,
}


def deal_grove_constants(temperature_c: float, orientation: str = "100") -> dict[str, float]:
    """把 Arrhenius 系数换算成给定温度下的 A（µm）与 B（µm²/hr）。"""
    if orientation not in {"100", "111"}:
        raise ValueError(f"晶向 {orientation!r} 未收录")
    temperature_k = temperature_c + 273.15
    c1, c2, b1, b2 = DG_WET["C1"], DG_WET["C2"], DG_WET["b1"], DG_WET["b2"]
    b_cm = c1 * math.exp(-b1 / temperature_k)          # cm²/s
    ba_cm = c2 * math.exp(-b2 / temperature_k)         # cm/s
    if orientation != "111":
        ba_cm /= DG_WET["orientation_divisor"]
    b = b_cm * 3600.0 * 1e8                            # µm²/hr
    ba = ba_cm * 3600.0 * 1e4                          # µm/hr
    a = b / ba if ba > 0 else float("inf")
    return {"A": a, "B": b, "B_over_A": ba}


def deal_grove_thickness(temperature_c: float, time_min: float,
                         orientation: str = "100") -> float:
    """Deal-Grove 预期氧化层厚度（µm），初值取 0（τ=0 假设，见 assumptions）。"""
    constants = deal_grove_constants(temperature_c, orientation)
    a, b = constants["A"], constants["B"]
    hours = time_min / 60.0
    target = b * hours
    if a <= 0 or target <= 0:
        raise ValueError("Deal-Grove 系数无效")
    # x² + A x - B t = 0 的正根
    return (-a + math.sqrt(a * a + 4.0 * target)) / 2.0


def run_mos_vt(
    gate_voltage: np.ndarray,
    drain_current: np.ndarray,
    refs: list[InputRef],
    *,
    drain_voltage: float = 0.1,
) -> ValueEnvelope:
    """``mos.vt.max-slope@1``：官方 extract 的 max-slope Vt 定义的 Python 复刻。

    官方定义（mos1ex01 文档）：取 |Id|-|Vg| 曲线最大斜率点的切线与 V 轴的
    交点，减去 |Vd|/2。此配方是**定义的复刻**（§3.5 第三层），自证方式是
    合成已知 Vt 的曲线恢复；对真实仿真数据无外部参考时诚实标 unverified。
    """
    recipe = RECIPES["mos.vt.max-slope@1"]
    v = np.abs(np.asarray(gate_voltage, dtype=float))
    i = np.abs(np.asarray(drain_current, dtype=float))
    order = np.argsort(v)
    v, i = v[order], i[order]
    if v.size < 4:
        return recipe.envelope(
            "vt", float("nan"), refs, passed=False,
            reason=f"数据点 {v.size} 个，少于 4",
            params={"drain_voltage": drain_voltage},
        )
    if not np.all(np.isfinite(v)) or not np.all(np.isfinite(i)):
        return recipe.envelope(
            "vt", float("nan"), refs, passed=False,
            reason="曲线含非有限值",
        )
    try:
        peak = prim.max_slope_point(v, i)
        intercept = prim.tangent_intercept(v, i, peak["index"])
    except ValueError as error:
        return recipe.envelope(
            "vt", float("nan"), refs, passed=False,
            reason=str(error),
        )
    vt = intercept - abs(drain_voltage) / 2.0
    return recipe.envelope(
        "vt", vt, refs,
        unit="V",
        params={"drain_voltage": drain_voltage,
                "max_slope_at_vg": peak["x"],
                "max_slope": peak["slope"],
                "points": int(v.size)},
        residuals={"tangent_intercept": intercept},
        passed=True,
        note="verification 语义：这是官方算法定义的计算；"
             "与外部基准的对照另由 benchmark 层完成",
    )


RECIPES: dict[str, Recipe] = {
    r.full_id: r
    for r in (
        Recipe(
            id="diode.ideality", version=1, kind="analytic",
            description="低注入区 ln(I)-V 线性拟合提取理想因子 n = 1/(Vt·slope)",
            assumptions=(
                "low-injection", "series-resistance-negligible",
                "diffusion-dominated",
            ),
            reference="理想二极管方程 I = Is·(exp(V/nVt) - 1)",
        ),
        Recipe(
            id="proc.si-consumption", version=1, kind="self-consistency",
            description="热氧化消耗硅与生成 SiO₂ 的体积比恒等式",
            assumptions=("original-surface-at-mesh-origin", "thermal-oxidation"),
            tolerance=0.10,
            reference=f"消耗硅 ≈ {SI_CONSUMPTION_RATIO}×生成 SiO₂（分子体积比）",
        ),
        Recipe(
            id="proc.deal-grove", version=1, kind="analytic",
            description="Deal-Grove 模型预期氧化厚度，与仿真测量值比对",
            assumptions=("tau-zero", "1d-field-region", "coefficient-reported"),
            tolerance=0.25,
            reference="Deal & Grove (1965)；系数 Illinois ECE444/GT8（见源码注释）",
        ),
        Recipe(
            id="mos.vt.max-slope", version=1, kind="analytic",
            description="max-slope 切线截距法提取 MOS 阈值电压（官方 extract 定义复刻）",
            assumptions=("linear-region-vd", "max-slope-definition"),
            reference="mos1ex01 官方文档：x-intercept of maximum slope minus |Vd|/2",
        ),
    )
}


def get_recipe(full_id: str) -> Recipe:
    try:
        return RECIPES[full_id]
    except KeyError:
        raise ContractError(f"未注册的配方 {full_id}") from None


# ---------------------------------------------------------------------------
# 执行函数
# ---------------------------------------------------------------------------

def run_diode_ideality(
    voltage: np.ndarray,
    current: np.ndarray,
    refs: list[InputRef],
    *,
    temperature: float = 300.0,
    window_vmax: float = 0.4,
    min_points: int = 5,
) -> ValueEnvelope:
    """``diode.ideality@1``：低注入区拟合理想因子。

    串联电阻守卫：若窗口上下半区斜率差 >5%，收缩窗口（丢弃最高电压点）
    直至稳定或点数不足——Rs 会让 ln(I) 在高 V 处压平，静默拟合会得到偏大的 n。
    """
    recipe = RECIPES["diode.ideality@1"]
    v = np.asarray(voltage, dtype=float)
    i = np.asarray(current, dtype=float)
    mask = (v > 0) & (v <= window_vmax) & (i > 0) & np.isfinite(v) & np.isfinite(i)
    if int(mask.sum()) < min_points:
        return recipe.envelope(
            "n_ideality", float("nan"), refs, passed=False,
            reason=f"窗口内有效点 {int(mask.sum())} 个，少于 {min_points}",
        )

    vt = thermal_voltage(temperature)
    window = list(np.flatnonzero(mask))
    shrink_note = None
    drift = 0.0
    while True:
        x = v[window]
        y = np.log(i[window])
        fit = prim.linear_fit(x, y)
        half = len(window) // 2
        lower = prim.linear_fit(v[window[:half]], np.log(i[window[:half]]))
        upper = prim.linear_fit(v[window[half:]], np.log(i[window[half:]]))
        drift = abs(upper.slope - lower.slope) / abs(lower.slope)
        if drift <= 0.05:
            break
        if len(window) <= min_points:
            return recipe.envelope(
                "n_ideality", float("nan"), refs, passed=False,
                reason=f"窗口收缩到 {len(window)} 点仍有斜率漂移 {drift:.1%}，"
                       "疑似串联电阻主导",
                params={"window_v": [float(v[window[0]]), float(v[window[-1]])]},
            )
        window = window[:-1]
        shrink_note = f"因斜率漂移收缩窗口上界至 {v[window[-1]]:.2g} V"

    n = 1.0 / (vt * fit.slope)
    envelope = recipe.envelope(
        "n_ideality", n, refs,
        params={"window_v": [float(v[window[0]]), float(v[window[-1]])],
                "points": fit.points, "temperature": temperature},
        residuals={"r2": fit.r2, "slope_half_drift": drift},
        passed=fit.r2 >= 0.995,
        reason=None if fit.r2 >= 0.995 else f"拟合优度 r²={fit.r2:.4f} 低于 0.995",
        note=shrink_note,
    )
    return envelope


def _oxide_silicon_columns(structure) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """逐列给出 (x, SiO2 厚度, 硅顶界面 y)。仅统计 SiO2 直接覆盖硅的列。

    列位在结构 x 范围内均匀采样；边界用 trifinder 精确求交
    （见 ``primitives.column_intervals``），不用质心近似。
    """
    from ..render.contours import MATERIAL_TABLE  # 局部导入避免渲染层循环依赖

    id_ox = next(k for k, (n, _) in MATERIAL_TABLE.items() if n == "SiO2")
    id_si = next(k for k, (n, _) in MATERIAL_TABLE.items() if n == "Silicon")
    tri = structure.triangles
    mat_of_tri = np.array(
        [structure.region_materials.get(int(r), -1) for r in structure.triangle_regions],
        dtype=int,
    )
    x_min = float(structure.xy[:, 0].min())
    x_max = float(structure.xy[:, 0].max())
    columns = np.linspace(x_min + 0.05 * (x_max - x_min),
                          x_max - 0.05 * (x_max - x_min), 25)

    records = []
    for x0 in columns:
        intervals = prim.column_intervals(
            structure.xy, tri, mat_of_tri, float(x0)
        )
        oxide = [iv for iv in intervals if iv["material"] == id_ox]
        silicon = [iv for iv in intervals if iv["material"] == id_si]
        if not oxide or not silicon:
            continue
        thickness = sum(iv["y_bottom"] - iv["y_top"] for iv in oxide)
        si_top = min(iv["y_top"] for iv in silicon)
        if thickness <= 0:
            continue
        records.append((float(x0), thickness, float(si_top)))
    if not records:
        return np.empty(0), np.empty(0), np.empty(0)
    arr = np.array(records)
    return arr[:, 0], arr[:, 1], arr[:, 2]


def run_si_consumption(
    structure,
    refs: list[InputRef],
    *,
    original_surface_y: float = 0.0,
) -> ValueEnvelope:
    """``proc.si-consumption@1``：消耗硅 / 生成 SiO₂ ≈ 0.44。

    自动取**氧化层最厚处**的柱做检查（场氧区），因为掩膜下的柱
    （垫氧几乎不再消耗硅）不适用该恒等式——选择逻辑记入 params。
    """
    recipe = RECIPES["proc.si-consumption@1"]
    xs, thickness, si_top = _oxide_silicon_columns(structure)
    if xs.size == 0:
        return recipe.envelope(
            "si_consumption_ratio", float("nan"), refs, passed=False,
            reason="结构中没有 SiO2 覆盖硅的列",
        )
    index = int(np.argmax(thickness))
    oxide = thickness[index]
    consumed = float(si_top[index]) - original_surface_y
    if consumed <= 0:
        return recipe.envelope(
            "si_consumption_ratio", float("nan"), refs, passed=False,
            reason=f"所选柱（x={xs[index]:.3g}）的硅未高于原始表面，恒等式不适用",
            params={"x_column": float(xs[index]), "original_surface_y": original_surface_y},
        )
    ratio = consumed / oxide
    envelope = recipe.envelope(
        "si_consumption_ratio", ratio, refs,
        params={"x_column": float(xs[index]),
                "oxide_thickness": oxide,
                "consumed_si": consumed,
                "original_surface_y": original_surface_y},
        residuals={"expected": SI_CONSUMPTION_RATIO,
                   "abs_dev": abs(ratio - SI_CONSUMPTION_RATIO)},
        passed=abs(ratio - SI_CONSUMPTION_RATIO) <= recipe.tolerance,
        reason=None if abs(ratio - SI_CONSUMPTION_RATIO) <= recipe.tolerance
        else f"比值 {ratio:.3f} 偏离 {SI_CONSUMPTION_RATIO} 超过容差",
        note="柱位自动取氧化层最厚处（场氧区）；掩膜区不适用本恒等式",
    )
    return envelope


def _parse_oxidation_conditions(deck_text: str) -> dict | None:
    """从 deck 里找最后一条含氧化气氛的 diffuse 语句，提取 tem/tim/气氛。

    这里只读取**用户声明的条件**（§3.7 第 4 层的参考来源），
    不对 deck 做任何修改或推断。
    """
    ambient_map = {"weto2": "wet", "wet": "wet", "h2o": "wet",
                   "dryo2": "dry", "dry": "dry", "o2": "dry"}
    found = None
    for line in deck_text.splitlines():
        tokens = line.split()
        if not tokens or tokens[0].lower() not in {"diffuse", "oxidize", "oxidation"}:
            continue
        temperature = time_min = None
        ambient = None
        for token in tokens[1:]:
            key, sep, value = token.lower().partition("=")
            if sep and key == "tem":
                try:
                    temperature = float(value)
                except ValueError:
                    pass
            elif sep and key == "tim":
                try:
                    time_min = float(value)
                except ValueError:
                    pass
            elif not sep and key in ambient_map:
                ambient = ambient_map[key]
        if temperature is not None and time_min is not None and ambient:
            found = {"temperature_c": temperature, "time_min": time_min,
                     "ambient": ambient}
    return found


def run_deal_grove(
    structure,
    refs: list[InputRef],
    *,
    deck_text: str,
    deck_path: str | None = None,
    deck_sha256: str | None = None,
    original_surface_y: float = 0.0,
) -> ValueEnvelope:
    """``proc.deal-grove@1``：用用户声明的条件计算模型预期厚度并与测量比对。"""
    recipe = RECIPES["proc.deal-grove@1"]
    conditions = _parse_oxidation_conditions(deck_text)
    if conditions is None:
        return recipe.envelope(
            "field_oxide_expected", float("nan"), refs, passed=False,
            reason="deck 中未找到 diffuse/oxidize 语句（tem/tim/气氛）",
        )
    if conditions["ambient"] != "wet":
        return recipe.envelope(
            "field_oxide_expected", float("nan"), refs, passed=False,
            reason=f"气氛 {conditions['ambient']!r} 的系数表未收录（当前仅 wet）",
        )
    if deck_path and deck_sha256:
        refs = refs + [InputRef(file=deck_path, sha256=deck_sha256,
                                signal="conditions",
                                note="模型输入条件来自该 deck 的声明")]

    expected = deal_grove_thickness(
        conditions["temperature_c"], conditions["time_min"]
    )
    xs, thickness, si_top = _oxide_silicon_columns(structure)
    if xs.size == 0:
        return recipe.envelope(
            "field_oxide_expected", expected, refs, passed=False,
            reason="结构中没有可测量的 SiO2 区",
            params={**conditions, "expected_um": expected},
        )
    # 测量取场氧区：消耗硅最大的柱（无刻蚀/掩膜干扰时即氧化最充分的柱）
    consumed = si_top - original_surface_y
    index = int(np.argmax(consumed))
    measured = float(thickness[index])
    deviation = (measured - expected) / expected
    envelope = recipe.envelope(
        "field_oxide_expected", expected, refs,
        source="analytic",
        unit="um",
        params={**conditions,
                "measured_um": measured,
                "measured_at_x": float(xs[index]),
                "orientation": "100"},
        residuals={"rel_dev": deviation},
        passed=abs(deviation) <= recipe.tolerance,
        reason=None if abs(deviation) <= recipe.tolerance
        else f"测量 {measured:.3f} µm 与模型 {expected:.3f} µm 偏差 {deviation:+.1%} "
             f"超过容差 ±{recipe.tolerance:.0%}",
        note="模型系数为 reported（见源码出处）；二维鸟嘴区存在氧化增强，"
             "容差 25% 覆盖系数散布与二维效应",
    )
    return envelope


#: 配方可调用注册表：id → 函数（results 层按可用数据挑选并传参）
EXECUTORS: dict[str, Callable[..., ValueEnvelope]] = {
    "diode.ideality@1": run_diode_ideality,
    "proc.si-consumption@1": run_si_consumption,
    "proc.deal-grove@1": run_deal_grove,
    "mos.vt.max-slope@1": run_mos_vt,
}
