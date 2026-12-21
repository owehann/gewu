"""Determinism and parity tests for Gewu parallel execution & batched Rscript AST."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import gewu_cli  # noqa: E402
import r_forensics  # noqa: E402


def test_rscript_batch_exact_token_and_error_parity(tmp_path: Path) -> None:
    if not shutil.which("Rscript"):
        pytest.skip("Rscript not installed")

    f_clean = tmp_path / "a_clean.R"
    f_clean.write_text(
        "# UNIT_OF_INFERENCE: subject_id\n"
        "x <- df[[1]]\n"
        "msg <- \"line1\\nline2\\t\\\\end\"\n"
        "res <- coxph(Surv(t, ev) ~ a + b, data = df)\n",
        encoding="utf-8",
    )
    f_empty = tmp_path / "b_empty.R"
    f_empty.write_text("# comment only\n", encoding="utf-8")
    f_err = tmp_path / "c_syntax_err.R"
    f_err.write_text("x <- function(a, {\n  1 +\n", encoding="utf-8")
    f_multi = tmp_path / "d_pipe.R"
    f_multi.write_text(
        "# UNIT_OF_INFERENCE: mouse_id\n"
        "out <- tbl |> dplyr::mutate(z = a + b)\n",
        encoding="utf-8",
    )

    files = [f_clean, f_empty, f_err, f_multi]
    batched = r_forensics.tokenize_rscript_batch(files, chunk_size=2)
    assert set(batched.keys()) == set(files)

    for fp in files:
        single_toks, single_err = r_forensics._tokenize_rscript(fp)
        batch_toks, batch_err = batched[fp]
        assert batch_err == single_err, f"Error mismatch for {fp.name}: {batch_err!r} vs {single_err!r}"
        assert batch_toks == single_toks, f"Token mismatch for {fp.name}"


def test_audit_code_parallel_equals_serial_verbatim(tmp_path: Path) -> None:
    code_dir = tmp_path / "pipeline"
    code_dir.mkdir()
    for i in range(6):
        (code_dir / f"step_{i:02d}.R").write_text(
            f"# UNIT_OF_INFERENCE: patient_id\n"
            f"val_{i} <- mean(c(1, 2, 3))\n"
            + ("median_os <- median(df$OS_Mo)\n" if i in {1, 4} else ""),
            encoding="utf-8",
        )
        (code_dir / f"py_{i:02d}.py").write_text(
            "# UNIT_OF_INFERENCE: patient_id\n"
            + ("try:\n    x = 1\nexcept Exception:\n    pass\n" if i in {2, 5} else "x = 1\n"),
            encoding="utf-8",
        )

    out_par = tmp_path / "par_code.json"
    out_ser = tmp_path / "ser_code.json"
    rc_par = gewu_cli.main([
        "audit-code", "--target-dir", str(code_dir), "--strict", "--with-bio-oracles", "--output", str(out_par),
    ])
    rc_ser = gewu_cli.main([
        "audit-code", "--target-dir", str(code_dir), "--strict", "--with-bio-oracles", "--serial", "--output", str(out_ser),
    ])
    assert rc_par == rc_ser
    rep_par = json.loads(out_par.read_text(encoding="utf-8"))
    rep_ser = json.loads(out_ser.read_text(encoding="utf-8"))
    assert rep_par == rep_ser
    assert rep_par["files_scanned"] == 12
    assert len(rep_par["findings"]) >= 2


def test_audit_tables_parallel_equals_serial_verbatim(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    res_dir.mkdir()
    for i in range(6):
        if i % 2 == 0:
            (res_dir / f"tbl_{i:02d}.tsv").write_text(
                "Feature\tN_Patients\tP_Value\tBH_FDR\n"
                "A\t25\t0.01\t0.03\n"
                "B\t25\t0.04\t0.06\n"
                "C\t25\t0.20\t0.20\n",
                encoding="utf-8",
            )
        else:
            (res_dir / f"tbl_{i:02d}.tsv").write_text(
                "Feature\tN\tP_Value\n"
                "X\t3\t0.0\n"
                "Y\t3\t0.02\n"
                "Z\t3\t0.50\n",
                encoding="utf-8",
            )

    out_par = tmp_path / "par_tbl.json"
    out_ser = tmp_path / "ser_tbl.json"
    rc_par = gewu_cli.main([
        "audit-tables", "--results-dir", str(res_dir), "--require-fdr", "--with-bio-oracles", "--output", str(out_par),
    ])
    rc_ser = gewu_cli.main([
        "audit-tables", "--results-dir", str(res_dir), "--require-fdr", "--with-bio-oracles", "--serial", "--output", str(out_ser),
    ])
    assert rc_par == rc_ser == 1
    assert json.loads(out_par.read_text(encoding="utf-8")) == json.loads(out_ser.read_text(encoding="utf-8"))


def test_freeze_and_audit_privacy_parallel_equals_serial(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    data_dir = proj / "data"
    data_dir.mkdir(parents=True)
    leak_path = "/" + "Users" + "/someone/secret.txt"
    for i in range(6):
        (data_dir / f"f_{i:02d}.txt").write_text(
            f"row {i}\n" + (f"{leak_path}\n" if i == 3 else "clean metric\n"),
            encoding="utf-8",
        )

    m_par = proj / "00_governance" / "M_PAR.tsv"
    m_ser = proj / "00_governance" / "M_SER.tsv"
    assert gewu_cli.main(["freeze", "--mode", "create", "--manifest", str(m_par), "--root", str(proj), "--paths", "data"]) == 0
    assert gewu_cli.main(["freeze", "--mode", "create", "--manifest", str(m_ser), "--root", str(proj), "--paths", "data", "--serial"]) == 0

    rows_par = [ln.split("\t")[:3] for ln in m_par.read_text(encoding="utf-8").splitlines()]
    rows_ser = [ln.split("\t")[:3] for ln in m_ser.read_text(encoding="utf-8").splitlines()]
    assert rows_par == rows_ser

    v_par = tmp_path / "v_par.json"
    v_ser = tmp_path / "v_ser.json"
    assert gewu_cli.main(["freeze", "--mode", "verify", "--manifest", str(m_par), "--root", str(proj), "--output", str(v_par)]) == 0
    assert gewu_cli.main(["freeze", "--mode", "verify", "--manifest", str(m_par), "--root", str(proj), "--serial", "--output", str(v_ser)]) == 0
    assert json.loads(v_par.read_text(encoding="utf-8")) == json.loads(v_ser.read_text(encoding="utf-8"))

    p_par = tmp_path / "p_par.json"
    p_ser = tmp_path / "p_ser.json"
    rc_pp = gewu_cli.main(["audit-privacy", "--target-dir", str(data_dir), "--check-public-jargon", "--output", str(p_par)])
    rc_ps = gewu_cli.main(["audit-privacy", "--target-dir", str(data_dir), "--check-public-jargon", "--serial", "--output", str(p_ser)])
    assert rc_pp == rc_ps == 1
    assert json.loads(p_par.read_text(encoding="utf-8")) == json.loads(p_ser.read_text(encoding="utf-8"))


def test_gate_project_parallel_equals_serial(tmp_path: Path) -> None:
    proj = tmp_path / "proj_gp"
    (proj / "00_governance").mkdir(parents=True)
    (proj / "scripts").mkdir()
    (proj / "results").mkdir()
    (proj / "scripts" / "s1.py").write_text("# UNIT_OF_INFERENCE: patient_id\nOUT_FILE = 'r1.tsv'\n", encoding="utf-8")
    (proj / "results" / "r1.tsv").write_text("Gene\tP_Value\tBH_FDR\nA\t0.01\t0.02\nB\t0.2\t0.2\n", encoding="utf-8")

    out_par = tmp_path / "gp_par.json"
    out_ser = tmp_path / "gp_ser.json"
    rc_p = gewu_cli.main(["gate-project", "--project-dir", str(proj), "--results-dir", str(proj / "results"), "--output", str(out_par)])
    rc_s = gewu_cli.main(["gate-project", "--project-dir", str(proj), "--results-dir", str(proj / "results"), "--serial", "--output", str(out_ser)])
    assert rc_p == rc_s == 0
    assert json.loads(out_par.read_text(encoding="utf-8")) == json.loads(out_ser.read_text(encoding="utf-8"))


def test_gewu_doc_budgets() -> None:
    assert (REPO_ROOT / "rules" / "AGENTS.md").stat().st_size <= 3500
    assert (REPO_ROOT / "skills" / "gewu-core" / "SKILL.md").stat().st_size <= 3500
