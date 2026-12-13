"""AC 小信号：S 参数直读与 Y 矩阵原语。

实测（mesfetex02，2026-12-13，见 ``docs/FORMAT.md`` §2.7）：

- ``811/911 … 822/922`` 是 **S11…S22 的实部/虚部**，Atlas 直接写在 ``.log`` 里
- ``3iij`` / ``2iij`` 是 Y 矩阵元素的电导 / 电容，``i``/``j`` 对应 ``f``
  记录的电极序（0 起）；复导纳 ``Y = G + jωC``
- 日志的 Q 标签带 ``/um`` 时，Y 是每 µm 值，换算绝对导纳要乘器件宽度
- **日志的端口电流约定与器件导纳反号**：``y_parameters`` 返回的已是
  翻正后的器件导纳；它与日志 S 满足教科书式
  ``S = (I - Z0·Y)(I + Z0·Y)^-1``（mesfetex02 实测 5e-11）

这些是数学原语。派生量（幅值/相位、稳定性等）要进证据链时，
只能走 ``record_values``（强制 ``unverified``）。
"""

from __future__ import annotations

import numpy as np

from ..fields import AC_FREQUENCY_CODE, AC_S_PARAMETER_CODES
from ..models import CurveSet


def frequency(curve_set: CurveSet) -> np.ndarray:
    """频点（Hz，码 40）。"""
    if AC_FREQUENCY_CODE not in curve_set.codes:
        raise ValueError(f"没有频点码 {AC_FREQUENCY_CODE}，不是 AC 小信号日志")
    return curve_set.signal(AC_FREQUENCY_CODE).values


def s_parameters(curve_set: CurveSet) -> dict[str, np.ndarray]:
    """直接读 S 参数（复数），不换算、不派生。

    日志里缺哪个 S 参数就报哪个；不会用 Y 参数补。
    """
    codes = set(curve_set.codes)
    missing = [
        name
        for name, (real, imag) in AC_S_PARAMETER_CODES.items()
        if real not in codes or imag not in codes
    ]
    if missing:
        raise ValueError(f"日志缺少 S 参数码：{', '.join(missing)}")
    return {
        name: curve_set.signal(real).values + 1j * curve_set.signal(imag).values
        for name, (real, imag) in AC_S_PARAMETER_CODES.items()
    }


def s_magnitude(curve_set: CurveSet) -> dict[str, np.ndarray]:
    """|Sij|（派生量，入库时只能 unverified）。"""
    return {name: np.abs(values) for name, values in s_parameters(curve_set).items()}


def s_phase_deg(curve_set: CurveSet) -> dict[str, np.ndarray]:
    """Sij 的相位（度，``arctan2`` 派生量，入库时只能 unverified）。"""
    return {
        name: np.degrees(np.angle(values))
        for name, values in s_parameters(curve_set).items()
    }


def _split_y_code(code: int) -> tuple[int, int] | None:
    """``3iij`` / ``2iij`` → (i, j)；不是 Y 码返回 None。"""
    if not 2_000_000 <= code <= 3_002_002:
        return None
    i, j = (code // 1000) % 1000, code % 1000
    if i in (0, 1, 2) and j in (0, 1, 2):
        return i, j
    return None


def y_parameters(
    curve_set: CurveSet,
    *,
    width_um: float = 1.0,
) -> np.ndarray:
    """组装复数 Y 矩阵，形状 ``(points, m, m)``，单位 S。

    ``Y = (G + jωC)``；日志 Q 标签带 ``/um`` 时值是每 µm，
    ``width_um`` 给器件宽度（mesfetex02 的 deck 是 ``width=100``）。
    标签不带 ``/um``（绝对 Mhos）时保持 ``width_um=1``。

    **返回的是器件导纳**：日志把端口电流定义为流出，码里的 G/C 与器件
    导纳反号，这里已翻正（见模块 docstring）。

    电极序来自 ``f`` 记录：mesfetex02 是 source/drain/gate → 0/1/2。
    """
    real_codes: dict[tuple[int, int], int] = {}
    imag_codes: dict[tuple[int, int], int] = {}
    for code in curve_set.codes:
        pair = _split_y_code(code)
        if pair is None:
            continue
        if code >= 3_000_000:
            real_codes[pair] = code
        else:
            imag_codes[pair] = code
    if not real_codes:
        raise ValueError("日志里没有 Y 矩阵码（3iij / 2iij）")
    if real_codes.keys() != imag_codes.keys():
        raise ValueError("Y 矩阵的电导/电容码不成对，拒绝拼矩阵")

    size = max(max(i, j) for i, j in real_codes) + 1
    omega = 2.0 * np.pi * frequency(curve_set)
    y = np.zeros((curve_set.points, size, size), dtype=complex)
    for (i, j), real in real_codes.items():
        conductance = curve_set.signal(real).values
        susceptance = omega * curve_set.signal(imag_codes[(i, j)]).values
        y[:, i, j] = -(conductance + 1j * susceptance) * width_um
    return y


def select_ports(y: np.ndarray, ports: tuple[int, int]) -> np.ndarray:
    """从 m×m Y 里取二端口子矩阵（端口号是 f 记录的 0-based 下标）。"""
    index = list(ports)
    return y[:, index, :][:, :, index]


def y_to_s(y: np.ndarray, *, z0: float = 50.0) -> np.ndarray:
    """器件 Y → S，逐频点（教科书式，与 Atlas 日志实测吻合到 5e-11）。

    ``S = (I - Z0 Y)(I + Z0 Y)^-1``，``y`` 必须是
    :func:`y_parameters` 返回的器件导纳（不是日志原始 G/C）。
    """
    size = y.shape[-1]
    identity = np.eye(size, dtype=complex)
    a = z0 * y
    return np.linalg.solve(identity + a, identity - a)


def passivity_margin(y: np.ndarray) -> np.ndarray:
    """逐频点的无源裕量：``min eig(Re(Y))``，≥0 为无源。

    有源器件（如 MESFET）本来就可能为负——这是物理结果，不是数据错误。
    """
    hermitian = (y + np.conj(np.swapaxes(y, -1, -2))) / 2.0
    return np.linalg.eigvalsh(hermitian)[:, 0]


def reciprocity_error(y: np.ndarray) -> np.ndarray:
    """逐频点的互易误差：``max |Yij - Yji|``（S）；互易网络应为 0。"""
    difference = np.abs(y - np.swapaxes(y, -1, -2))
    axes = tuple(range(1, difference.ndim))
    return difference.max(axis=axes)
