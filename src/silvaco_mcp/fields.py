"""字段码表与名称解析。

Silvaco 的 SSF 文件用整数码标识物理量，但**码表随版本和保存的场量变化**，
不能假设固定。因此这里采用三层回退：

1. 文件内元数据（``Q`` / ``o`` 记录）——最可信，来自文件自身
2. 内置表——覆盖常见码，但带 ``confidence`` 标记
3. 无名称——保留为 ``code:<n>`` 原始通道，**不丢数据**

``confidence`` 的取值含义：

- ``verified``：在本机真实文件上验证过
- ``inferred``：由数据相关性推断（例如电极端电压与内部电压同值）
- ``reported``：来自第三方实现（TonyPlotPy 的目录核对），本机未验证
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import SsfMeta

# --- `.log` 电极码族 ------------------------------------------------------
# 实测：第 i 个电极（i 从 0 起）对应三元组 (2+i, 601+i, 20+i)。
ELECTRODE_VOLTAGE_BASE = 2
ELECTRODE_INTERNAL_VOLTAGE_BASE = 601
ELECTRODE_CURRENT_BASE = 20

# 没有 f 记录时使用的保守上界（实测语料中电极数 2–4 占绝大多数）
_DEFAULT_ELECTRODE_COUNT = 4

# 电压单位 V；电极电流在 Atlas 中按 A/µm 输出（见 stdout 的 Jn(A/um)）
_UNIT_VOLTAGE = "V"
_UNIT_CURRENT = "A/um"


@dataclass(frozen=True)
class FieldSpec:
    code: int
    name: str
    unit: str | None = None
    confidence: str | None = None
    note: str | None = None

    @property
    def label(self) -> str:
        return f"{self.name} ({self.unit})" if self.unit else self.name


# --- `.log` 精确定义的码 --------------------------------------------------
LOG_EXACT: dict[int, FieldSpec] = {
    61: FieldSpec(61, "Time", "s", "reported",
                  note="TonyPlotPy 目录；语料中与时间序列同现"),
}


# --- `.str` 字段码 --------------------------------------------------------
STRUCTURE_FIELDS: dict[int, FieldSpec] = {
    # 本机实测（Atlas 5.30.0.R，diodeex01_0.str）
    513: FieldSpec(513, "Region index", None, "verified"),
    115: FieldSpec(115, "Net doping", "cm^-3", "verified",
                   note="带符号，Na - Nd"),
    149: FieldSpec(149, "Total doping", "cm^-3", "verified",
                   note="Na + Nd"),
    71: FieldSpec(71, "Donor concentration", "cm^-3", "verified"),
    72: FieldSpec(72, "Acceptor concentration", "cm^-3", "verified"),
    69: FieldSpec(69, "Composition X", None, "verified"),
    70: FieldSpec(70, "Composition Y", None, "verified"),
    # 来自 TonyPlotPy 的目录核对，本机样本未保存这些场量
    100: FieldSpec(100, "Potential", "V", "reported"),
    103: FieldSpec(103, "Electric field magnitude", "V/cm", "verified",
                   note="本机验证：|E| == hypot(Ex, Ey)"),
    120: FieldSpec(120, "Electric field X component", "V/cm", "verified",
                   note="本机验证：|E| == hypot(Ex, Ey)"),
    121: FieldSpec(121, "Electric field Y component", "V/cm", "verified",
                   note="本机验证：|E| == hypot(Ex, Ey)"),
    106: FieldSpec(106, "Electron concentration", "cm^-3", "reported"),
    107: FieldSpec(107, "Hole concentration", "cm^-3", "reported"),
    111: FieldSpec(111, "Electron quasi-Fermi level", "eV", "reported"),
    112: FieldSpec(112, "Hole quasi-Fermi level", "eV", "reported"),
    118: FieldSpec(118, "Recombination rate", "cm^-3 s^-1", "reported"),
    101: FieldSpec(101, "Electron mobility", "cm^2/(V s)", "reported"),
    102: FieldSpec(102, "Hole mobility", "cm^2/(V s)", "reported"),
    127: FieldSpec(127, "Electron velocity", "cm/s", "reported"),
    128: FieldSpec(128, "Hole velocity", "cm/s", "reported"),
    210: FieldSpec(210, "Hole current density |J|", "A/cm^2", "verified",
                   note="本机验证：|Jh| == hypot(Jhx, Jhy)"),
    211: FieldSpec(211, "Electron current density |J|", "A/cm^2", "verified",
                   note="本机验证：|Je| == hypot(Jex, Jey)"),
    220: FieldSpec(220, "Electron current density X", "A/cm^2", "verified",
                   note="本机验证：|Je| == hypot(Jex, Jey)"),
    221: FieldSpec(221, "Hole current density X", "A/cm^2", "verified",
                   note="本机验证：|Jh| == hypot(Jhx, Jhy)"),
    224: FieldSpec(224, "Electron current density Y", "A/cm^2", "verified",
                   note="本机验证：|Je| == hypot(Jex, Jey)"),
    225: FieldSpec(225, "Hole current density Y", "A/cm^2", "verified",
                   note="本机验证：|Jh| == hypot(Jhx, Jhy)"),
    108: FieldSpec(108, "Conduction current density |J|", "A/cm^2", "verified",
                   note="本机验证：|Jc| == hypot(Jcx, Jcy)"),
    524: FieldSpec(524, "Conduction current density X", "A/cm^2", "verified",
                   note="本机验证：|Jc| == hypot(Jcx, Jcy)"),
    525: FieldSpec(525, "Conduction current density Y", "A/cm^2", "verified",
                   note="本机验证：|Jc| == hypot(Jcx, Jcy)"),
    215: FieldSpec(215, "Total current density |J|", "A/cm^2", "verified",
                   note="本机验证：|Jt| == hypot(Jtx, Jty)"),
    222: FieldSpec(222, "Total current density X", "A/cm^2", "verified",
                   note="本机验证：|Jt| == hypot(Jtx, Jty)"),
    226: FieldSpec(226, "Total current density Y", "A/cm^2", "verified",
                   note="本机验证：|Jt| == hypot(Jtx, Jty)"),
    419: FieldSpec(419, "Electron SRH lifetime Tn0", "s", "reported",
                   note="本机样本观测到 1e-7 恒定值，与 Atlas 默认一致"),
    420: FieldSpec(420, "Hole SRH lifetime Tp0", "s", "reported",
                   note="本机样本观测到 1e-7 恒定值，与 Atlas 默认一致"),
    124: FieldSpec(124, "Lattice temperature", "K", "reported",
                   note="本机样本恒为 300 K，与 z 300 设置一致"),
}

#: 用于一致性自检的 (幅值码, X 分量码, Y 分量码)
MAGNITUDE_TRIPLETS: tuple[tuple[int, int, int], ...] = (
    (211, 220, 224),
    (210, 221, 225),
    (108, 524, 525),
    (215, 222, 226),
)


def _electrode_name(index: int, electrodes: tuple[str, ...]) -> str:
    if 0 <= index < len(electrodes):
        return electrodes[index]
    return f"Electrode {index + 1}"


def _builtin_log_spec(code: int, electrodes: tuple[str, ...]) -> FieldSpec | None:
    exact = LOG_EXACT.get(code)
    if exact is not None:
        return exact

    count = len(electrodes) or _DEFAULT_ELECTRODE_COUNT
    offset = code - ELECTRODE_VOLTAGE_BASE
    if 0 <= offset < count:
        return FieldSpec(code, f"{_electrode_name(offset, electrodes)} voltage",
                         _UNIT_VOLTAGE, "inferred",
                         note="与 601+i 内部电压同值，推断为端电压")
    offset = code - ELECTRODE_INTERNAL_VOLTAGE_BASE
    if 0 <= offset < count:
        return FieldSpec(code, f"{_electrode_name(offset, electrodes)} internal voltage",
                         _UNIT_VOLTAGE, "verified",
                         note="Q 记录 Int. Voltage #0x")
    offset = code - ELECTRODE_CURRENT_BASE
    if 0 <= offset < count:
        return FieldSpec(code, f"{_electrode_name(offset, electrodes)} current",
                         _UNIT_CURRENT, "verified",
                         note="Q 记录 Current #0x")
    return None


def describe_log_code(
    code: int,
    *,
    electrodes: tuple[str, ...] = (),
    q_labels: dict[int, str] | None = None,
    o_labels: dict[int, str] | None = None,
) -> FieldSpec:
    """按"文件元数据 → 内置表 → 原始通道"的顺序解析 ``.log`` 的码。

    文件内标签优先用于**名称**，但单位仍从内置表补齐——
    ``Q``/``o`` 记录只描述名称，不带单位。
    """
    q_labels = q_labels or {}
    o_labels = o_labels or {}
    base = _builtin_log_spec(code, electrodes)
    unit = base.unit if base else None

    if code in q_labels:
        return FieldSpec(code, q_labels[code], unit, "verified",
                         note="来自文件内的 Q 记录")
    if code in o_labels:
        return FieldSpec(code, o_labels[code], unit, "verified",
                         note="来自文件内的 o 记录")
    if base is not None:
        return base

    return FieldSpec(code, f"code:{code}", None, None, note="未识别的码")


def describe_structure_code(code: int) -> FieldSpec:
    """解析 ``.str`` 的字段码；未知码保留为原始通道。"""
    spec = STRUCTURE_FIELDS.get(code)
    if spec is not None:
        return spec
    return FieldSpec(code, f"code:{code}", None, None, note="未识别的码")


def known_structure_codes() -> tuple[int, ...]:
    return tuple(sorted(STRUCTURE_FIELDS))


def describe_code(code: int, meta: SsfMeta | None = None) -> FieldSpec:
    """按文件类型无关的方式描述一个码（先查 .str 表，再退回原始通道）。"""
    return describe_structure_code(code)
