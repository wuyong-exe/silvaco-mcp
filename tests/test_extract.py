from __future__ import annotations

from pathlib import Path

import pytest

from silvaco_mcp.exec.extract import (
    read_dat_curve,
    read_extract,
    read_results_final,
    read_stdout_scalars,
)

from helpers import write_sample


def test_results_final_last_value_wins(tmp_path: Path) -> None:
    path = write_sample(
        tmp_path, "results.final",
        "Jsc=1.0 \n\nVoc=0.5 \n\nJsc=2.0 \n",
    )
    scalars, notes = read_results_final(path)
    assert not notes
    assert {s.name: s.value for s in scalars} == {"Jsc": 2.0, "Voc": 0.5}
    assert [s.name for s in scalars] == ["Jsc", "Voc"]


def test_results_final_skips_garbage(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "results.final", "Jsc=abc\nnoise line\n")
    scalars, notes = read_results_final(path)
    assert scalars == []
    assert notes


def test_dat_with_header(tmp_path: Path) -> None:
    path = write_sample(
        tmp_path, "iv.dat",
        "anode current vs anode bias\n"
        "2 2 2\n"
        "anode bias\n"
        "anode current\n"
        "0.0 1e-12\n"
        "0.1 2e-12\n",
    )
    curve, notes = read_dat_curve(path)
    assert not notes
    assert curve is not None
    assert curve.name == "anode current vs anode bias"
    assert curve.x_label == "anode bias"
    assert curve.y_label == "anode current"
    assert list(curve.x) == [0.0, 0.1]


def test_dat_without_header(tmp_path: Path) -> None:
    path = write_sample(tmp_path, "plain.dat", "1e-13 2e-10\n3e-13 2.1e-10\n")
    curve, _ = read_dat_curve(path)
    assert curve is not None
    assert curve.x_label == "x"
    assert list(curve.y) == [2e-10, 2.1e-10]


def test_dat_skips_malformed_rows(tmp_path: Path) -> None:
    path = write_sample(
        tmp_path, "bad.dat",
        "t vs v\n1 2 2\nv\nt\n0 1\nbad row\n2 3\n",
    )
    curve, notes = read_dat_curve(path)
    assert curve is not None
    assert list(curve.x) == [0.0, 2.0]
    assert any("非数值" in note for note in notes)


def test_stdout_scalars_only_accepts_expected_names(tmp_path: Path) -> None:
    path = write_sample(
        tmp_path, "run.out",
        "noise=1\nJsc=1.5 \nother=2\nJsc=1.7\n",
    )
    scalars, _ = read_stdout_scalars(path, {"Jsc"})
    assert {s.name: s.value for s in scalars} == {"Jsc": 1.7}


def test_read_extract_combines_sources(tmp_path: Path) -> None:
    case = tmp_path / "case"
    case.mkdir()
    write_sample(case, "results.final", "Jsc=1.0\n")
    write_sample(case, "iv.dat", "a vs b\n2 2 2\nb\na\n0 1\n1 2\n")
    deck = write_sample(
        case, "d.in",
        'go atlas\nextract name="Jsc" max(i."anode")\n',
    )
    stdout = write_sample(case, "run.out", "Jsc=9.0 \n")

    result = read_extract(case, deck_path=deck, stdout_path=stdout)
    assert [s.name for s in result.scalars] == ["Jsc"]
    assert result.scalars[0].source == "results.final"   # results.final 优先
    assert len(result.curves) == 1
    assert result.curves[0].name == "a vs b"


def test_read_extract_notes_missing_results_final(tmp_path: Path) -> None:
    case = tmp_path / "empty"
    case.mkdir()
    result = read_extract(case)
    assert result.scalars == []
    assert any("results.final" in note for note in result.notes)


def test_exp_curve_is_read_like_dat(tmp_path: Path, fixtures: Path) -> None:
    """实验数据 .exp 与 .dat 同构：复用 read_dat_curve，不另写解析器。"""
    case = tmp_path / "case"
    case.mkdir()
    (case / "curve.exp").write_bytes((fixtures / "curve.exp").read_bytes())

    result = read_extract(case)

    curves = [curve for curve in result.curves if curve.source == "curve.exp"]
    assert len(curves) == 1
    curve = curves[0]
    assert curve.name == "Boron vs Depth"
    assert curve.x_label == "Depth"
    assert curve.y_label == "Boron"
    assert list(curve.x) == [0.1, 0.2, 0.3]
    assert list(curve.y) == [1.0e17, 2.0e17, 1.5e17]


def test_dat_and_exp_are_both_scanned(tmp_path: Path, fixtures: Path) -> None:
    case = tmp_path / "case"
    case.mkdir()
    (case / "a.dat").write_bytes((fixtures / "curve.exp").read_bytes())
    (case / "b.exp").write_bytes((fixtures / "curve.exp").read_bytes())

    result = read_extract(case)

    assert sorted(curve.source for curve in result.curves) == ["a.dat", "b.exp"]
