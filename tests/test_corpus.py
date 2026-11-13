"""真实语料回归。

需要本机 Silvaco 安装的示例库：

    SILVACO_EXAMPLES=C:/sedatools/examples pytest -m corpus

语料只读，不改动安装目录；仓库不包含任何 Silvaco 生成文件。
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from silvaco_mcp.errors import EmptyDataError, NotCurveFile
from silvaco_mcp.log import read_curves
from silvaco_mcp.structure import read_structure

pytestmark = pytest.mark.corpus

#: 数据行上限：超过则只校验前若干行的对齐情况
_MAX_ROWS_CHECKED = 200_000


def _corpus_root() -> Path | None:
    raw = os.environ.get("SILVACO_EXAMPLES")
    if not raw:
        return None
    root = Path(raw)
    return root if root.is_dir() else None


@pytest.fixture(scope="module")
def corpus() -> Path:
    root = _corpus_root()
    if root is None:
        pytest.skip("未设置 SILVACO_EXAMPLES 或目录不存在")
    return root


def _has_p_record(path: Path) -> bool:
    try:
        with path.open("r", encoding="latin-1", errors="replace") as source:
            for line in source:
                if line.startswith("p "):
                    return True
    except OSError:
        return False
    return False


def test_every_log_is_classified(corpus: Path) -> None:
    total = parsed = rejected = 0
    unusable: list[str] = []
    mismatches: list[str] = []
    with_diagnostics = 0
    for path in sorted(corpus.rglob("*.log")):
        total += 1
        expects_curve = _has_p_record(path)
        try:
            curve_set = read_curves(path)
        except NotCurveFile:
            rejected += 1
            if expects_curve:
                mismatches.append(f"有 p 记录却被拒绝: {path}")
            continue
        except EmptyDataError as error:
            # 声明与数据列数不一致的破损样本：拒绝猜测，单独归类
            unusable.append(f"{path}: {error}")
            continue
        parsed += 1
        if curve_set.diagnostics:
            with_diagnostics += 1
        if not expects_curve:
            mismatches.append(f"无 p 记录却被解析: {path}")
            continue

        assert curve_set.points > 0
        assert len(curve_set.codes) == len(curve_set.signals)
        assert all(
            signal.values.size == curve_set.points for signal in curve_set.signals
        )

    detail = "\n".join(unusable[:5])
    assert not mismatches, "分类不一致:\n" + "\n".join(mismatches[:10])
    assert parsed + rejected + len(unusable) == total
    assert total > 0
    # 语料中绝大多数是曲线日志；若比例明显异常说明解析器退化了
    assert parsed / total > 0.95, f"仅 {parsed}/{total} 个日志被识别为曲线文件\n{detail}"
    # 声明与数据不一致的破损样本应当极少
    assert len(unusable) <= total * 0.01, f"{len(unusable)} 个不可用样本:\n{detail}"
    # 声明列数写错的旧版本文件也应极少
    assert with_diagnostics <= total * 0.02, f"{with_diagnostics} 个文件列数声明异常"


def test_curve_values_are_finite(corpus: Path) -> None:
    checked = 0
    for path in sorted(corpus.rglob("*.log")):
        if not _has_p_record(path):
            continue
        curve_set = read_curves(path)
        for signal in curve_set.signals:
            values = signal.values[:_MAX_ROWS_CHECKED]
            if not np.any(np.isfinite(values)):
                pytest.fail(f"{path} 的码 {signal.code} 全为非有限值")
        checked += 1
        if checked >= 50:
            break
    assert checked > 0


def test_probe_structure_if_present() -> None:
    """本机实跑产出的 .str（位于 runs/，不入库）。"""
    path = Path(__file__).resolve().parents[1] / "runs/probe/diode01/diodeex01_0.str"
    if not path.is_file():
        pytest.skip("未找到本机 .str 样本")

    structure = read_structure(path)
    assert structure.node_count == 1260
    assert structure.triangle_count == 2376
    assert structure.region_materials == {1: 3, 2: 91, 3: 91}
    assert set(structure.electrodes) == {"anode", "cathode"}
    assert structure.field_codes == (513, 115, 149, 71, 72, 69, 70)

    # 掺杂自洽：净掺杂 = 施主 - 受主，总掺杂 = 施主 + 受主
    net = structure.field(115)
    total = structure.field(149)
    donor = structure.field(71)
    acceptor = structure.field(72)
    np.testing.assert_allclose(net, donor - acceptor, rtol=1e-6, atol=1.0)
    np.testing.assert_allclose(total, donor + acceptor, rtol=1e-6, atol=1.0)
