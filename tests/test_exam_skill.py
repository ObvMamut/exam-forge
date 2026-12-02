"""The exam skill's helper scripts: course statistics and the pre-verify self-check."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
SCRIPTS = ROOT / "skills" / "exam" / "scripts"
FIXTURES = Path(__file__).parent / "fixtures"
TOY = ROOT / "examples" / "toy-course" / "course"


def run(script: str, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=60,
    )


# --- stats.py -------------------------------------------------------------------


def test_stats_reports_frequencies_and_mix():
    proc = run("stats.py", TOY, "final")
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "2 final papers" in out
    # 2024: 3 code items out of 8; 2025: 2 out of 8.
    assert re.search(r"code share.*0\.38.*0\.25.*mean 0\.31", out)
    assert re.search(r"regression-bike-share\s+2/2", out)
    assert re.search(r"describe-a-sample\s+1/2", out)
    assert re.search(r"2/2\s+question\s+ch2\s+least-squares-coefficients", out)
    assert re.search(r"1/2\s+code\s+ch1\s+code-groupby-statistics", out)


def test_stats_unknown_kind_fails():
    proc = run("stats.py", TOY, "midterm")
    assert proc.returncode == 1
    assert "no exam_correction" in proc.stderr


# --- selfcheck.py ---------------------------------------------------------------


@pytest.fixture
def exam(tmp_path: Path) -> Path:
    dest = tmp_path / "exam"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    return dest


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def item(spec, ex: int, pos: int):
    return spec["exercises"][ex]["body"][pos]


def make_clean(spec) -> None:
    """Bring the fixture up to the skill's rules (it predates them)."""
    ex1 = spec["exercises"][0]
    ex1["intro"] = ex1["intro"].replace("<< v.n >>", "<< v.n | int >>")
    q = item(spec, 0, 1)
    q["solution"] = q["solution"].replace("<< v.n - 1 >>", "<< (v.n - 1) | int >>")
    q["checks"].append({"expr": "n", "expect": "len(df)"})
    code = item(spec, 0, 2)
    code["checks"].append({"expr": "centrer(np.array([1.0, 2.0, 6.0]))", "expect": "[-2.0, -1.0, 3.0]"})
    ci = item(spec, 1, 1)
    ci["numeric"] = True
    ci["trap"] = "Prendre l'écart-type en 1/n."
    ci["checks"] += [
        {"expr": "ic_bas", "expect": "np.mean(duree) - z * np.std(duree, ddof=1) / len(duree) ** 0.5"},
        {"expr": "ic_haut", "expect": "np.mean(duree) + z * np.std(duree, ddof=1) / len(duree) ** 0.5"},
    ]


def problems(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in proc.stdout.splitlines() if not line.startswith("selfcheck")]


def test_selfcheck_clean_exam_passes(exam):
    edit_spec(exam, make_clean)
    proc = run("selfcheck.py", exam)
    assert problems(proc) == []
    assert proc.returncode == 0
    assert proc.stdout.startswith("selfcheck OK")


def test_selfcheck_flags_fixture_gaps(exam):
    proc = run("selfcheck.py", exam)
    out = problems(proc)
    assert proc.returncode == 1
    assert "Exercise 1 intro: << v.n >> has no | num(d), | int or | tex filter" in out
    assert "Question 2.1: prints v.ic_bas, v.ic_haut but numeric is not true" in out
    assert "Question 2.1: printed v.ic_bas, v.ic_haut not covered by its checks" in out
    assert "Code 1.2: no hand-made edge case (a check calling the code on literal inputs only)" in out
    assert "Question 2.1: no trap" in out


def test_selfcheck_seed_mismatch(exam):
    edit_spec(exam, make_clean)
    path = exam / "exam.py"
    path.write_text(path.read_text(encoding="utf-8").replace("SEED = 7", "SEED = 8"), encoding="utf-8")
    assert "exam.py: SEED = 8 but spec.yaml seed = 7" in problems(run("selfcheck.py", exam))


def test_selfcheck_unseeded_randomness(exam):
    edit_spec(exam, make_clean)
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace(
        "    n = len(duree)", "    np.random.seed(3)\n    n = len(duree)"
    )
    path.write_text(text, encoding="utf-8")
    out = problems(run("selfcheck.py", exam))
    assert any(p.startswith("exam.py line") and "np.random.seed" in p for p in out), out


def test_selfcheck_expect_must_be_independent(exam):
    def change(spec):
        make_clean(spec)
        checks = item(spec, 0, 2)["checks"]
        checks[0]["expect"] = "centrer(duree)"
        checks[1]["expect"] = checks[1]["expr"]

    edit_spec(exam, change)
    out = problems(run("selfcheck.py", exam))
    assert "Code 1.2 check 1: expect uses centrer, which the code defines" in out
    assert "Code 1.2 check 2: expr and expect are identical" in out


def test_selfcheck_check_must_call_the_code(exam):
    def change(spec):
        make_clean(spec)
        item(spec, 0, 2)["checks"][0]["expr"] = "duree - np.mean(duree)"

    edit_spec(exam, change)
    out = problems(run("selfcheck.py", exam))
    assert "Code 1.2 check 1: expr uses nothing the code defines (centrer)" in out


def test_selfcheck_needs_exam_data_check(exam):
    def change(spec):
        make_clean(spec)
        code = item(spec, 0, 2)
        code["checks"] = [c for c in code["checks"] if "np.array" in c["expr"]]

    edit_spec(exam, change)
    out = problems(run("selfcheck.py", exam))
    assert "Code 1.2: no check on the exam data (a check calling the code on build values)" in out
