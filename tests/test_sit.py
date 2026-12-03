"""``forge exam sit``: the solver's folder, the claude call, and the scoring (from ``--reply``)."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.exam import sit
from forge.exam.render import verified_build
from forge.exam.sit import PROMPT, parse_reply, prepare_paper
from forge.exam.spec import load_spec
from forge.exam.verify import load_state, verify_exam

FIXTURES = Path(__file__).parent / "fixtures"

# Every string below appears only in the correction side of the fixture (solution, code,
# ref, trap, marking, hint, answer, pattern): none may reach the solver.
FORBIDDEN = [
    "en divisant par",  # solution 1.1
    "série centrée",  # solution 1.2
    "n'appartient pas",  # solution 2.1
    "return x - np.mean(x)",  # code 1.2
    "TEST101 ch",  # refs
    "Diviser par",  # trap 1.1
    "Oublier les étiquettes",  # trap 1.2
    "les étiquettes des deux axes",  # marking 1.2
    "la conclusion, justifiée",  # marking 2.1
    "Calculer d'abord la moyenne",  # hint 1.1
    "Soustraire à chaque durée",  # hint 1.2
    "ecart_type",  # answer 1.1
    "ic_bas",  # answer 2.1
    "mean-variance",  # patterns
    "histogram-code",
    "confidence-interval",
    "ZZSOLUTION",  # solution 2.2
    "ZZHINT",  # hint 2.2
]


def edit_spec(exam_dir: Path, change) -> None:
    path = exam_dir / "spec.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, allow_unicode=True, sort_keys=False), encoding="utf-8")


def add_review_item(spec: dict) -> None:
    """Exercise 2 gets an interpretive Question 2.2 (no answer to compare with)."""
    ci = spec["exercises"][1]["body"][1]
    ci["points"] = 9
    ci["marking"][2]["points"] = 2
    spec["exercises"][1]["body"].append({
        "kind": "question",
        "points": 1,
        "pattern": "confidence-interval",
        "prompt": "Que signifie le niveau de confiance de cet intervalle ?",
        "solution": "ZZSOLUTION Sur de nombreux échantillons, la proportion d'intervalles contenant la moyenne.",
        "ref": "TEST101 ch2",
        "trap": "Dire que la moyenne a une probabilité d'être dans cet intervalle-ci.",
        "space": "S",
        "marking": [{"points": 1, "for": "l'interprétation sur de nombreux échantillons"}],
        "hint": "ZZHINT Imaginer de nombreux échantillons.",
    })


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "course"
    shutil.copytree(FIXTURES / "course_min", dest)
    return dest


@pytest.fixture
def exam(tmp_path: Path, course_dir: Path) -> Path:
    """A verified exam (the fixture plus a review item) in a workspace's exams/ folder."""
    dest = tmp_path / "exams" / "2026-12-03_final_d3"
    shutil.copytree(FIXTURES / "exam_ok", dest)
    edit_spec(dest, add_review_item)
    report = verify_exam(dest, load_course(course_dir))
    assert report.ok, report.text()
    return dest


def reply_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "reply.txt"
    path.write_text(text, encoding="utf-8")
    return path


ANSWERS = {
    "1.1": {"value": 4.92, "text": "s = 4,92 min", "code": None},  # ecart_type = 4.9228: match
    "1.2": {"value": None, "text": "On centre.", "code": "def centrer(x):\n    return x - np.median(x)\n"},
    "2.1": {"value": 21.5, "text": "I = [21,5 ; 23,2]", "code": None},  # ic_bas = 20.10: mismatch
    "2.2": {"value": None, "text": "ZZSOLVER la fréquence des intervalles qui contiennent la moyenne", "code": None},
}


def sit_json(exam: Path) -> dict:
    return json.loads((exam / "sit.json").read_text(encoding="utf-8"))


def statuses(exam: Path) -> dict[str, str]:
    return {item["item"]: item["status"] for item in sit_json(exam)["items"]}


# --- scoring from --reply ----------------------------------------------------------------


def test_scores_each_kind_of_item(exam, course_dir, tmp_path, capsys):
    text = "Voici mes réponses.\n```json\n" + json.dumps(ANSWERS, ensure_ascii=False) + "\n```\nBon courage !"
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply_file(tmp_path, text))]) == 0

    assert statuses(exam) == {"1.1": "match", "1.2": "mismatch", "2.1": "mismatch", "2.2": "review"}
    items = {item["item"]: item for item in sit_json(exam)["items"]}
    assert items["1.1"]["expected"] == pytest.approx(4.922839888123781)
    assert items["2.1"]["expected"] == pytest.approx(20.101896112925637)
    assert "21.5, expected 20.1019" in items["2.1"]["detail"]
    assert items["1.2"]["detail"].startswith("Code 1.2: centrer(duree) = ")  # the first failing check
    assert items["1.2"]["answer"]["code"] == ANSWERS["1.2"]["code"]
    assert items["2.2"]["expected"] is None
    assert sit_json(exam)["counts"] == {"match": 1, "mismatch": 2, "review": 1}

    log = (exam / "sit.log").read_text(encoding="utf-8")
    assert capsys.readouterr().out == log
    assert "4 items: 1 match, 2 mismatch, 1 review" in log
    table = log.split("\n\n")[1].splitlines()
    assert table[0].split()[:6] == ["item", "kind", "points", "status", "value", "expected"]
    assert table[1].split()[:6] == ["1.1", "question", "1", "match", "4.92", "4.92284"]
    # Each mismatch and review item: the solver's full answer next to the solution.
    assert "=== Question 1.1" not in log
    code = log.split("=== Code 1.2")[1].split("===")[0]
    assert "return x - np.median(x)" in code and "return x - np.mean(x)" in code
    review = log.split("=== Question 2.2")[1]
    assert "ZZSOLVER" in review and "ZZSOLUTION" in review
    numeric = log.split("=== Question 2.1")[1].split("===")[0]
    assert "I = [21,5 ; 23,2]" in numeric and "20.10" in numeric  # the solution, values filled in
    assert (exam / "sit.reply.txt").read_text(encoding="utf-8") == text


def test_correct_code_matches(exam, course_dir, tmp_path):
    answers = ANSWERS | {"1.2": {"value": None, "text": "", "code": "def centrer(x):\n    return x - x.mean()\n"}}
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(answers)))]) == 0
    item = next(i for i in sit_json(exam)["items"] if i["item"] == "1.2")
    assert (item["status"], item["detail"]) == ("match", "all 4 checks pass")


def test_solver_code_runs_under_verify_limits(exam, course_dir, tmp_path):
    """The solver's code goes through verify's runner: a loop that never ends times out."""
    edit_spec(exam, lambda s: [c.update(timeout=1) for c in s["exercises"][0]["body"][2]["checks"]])
    assert verify_exam(exam, load_course(course_dir)).ok
    answers = ANSWERS | {"1.2": {"value": None, "text": "", "code": "while True:\n    pass\n"}}
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(answers)))]) == 0
    item = next(i for i in sit_json(exam)["items"] if i["item"] == "1.2")
    assert item["status"] == "mismatch" and item["detail"] == "Code 1.2: code timeout after 1s"


def test_missing_answers_are_mismatches(exam, course_dir, tmp_path):
    answers = {"2.2": ANSWERS["2.2"], "1.1": {"value": "4.92", "text": ""}}
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(answers)))]) == 0
    items = {item["item"]: item for item in sit_json(exam)["items"]}
    assert items["1.1"]["status"] == "mismatch" and "is not a number" in items["1.1"]["detail"]
    assert (items["1.2"]["status"], items["1.2"]["detail"]) == ("mismatch", "no code given")
    assert items["2.1"]["status"] == "mismatch" and items["2.1"]["detail"].startswith("no value given")
    assert items["2.2"]["status"] == "review"


def test_unparsable_reply_fails_and_keeps_it(exam, course_dir, tmp_path, capsys):
    (exam / "sit.json").write_text("{}", encoding="utf-8")  # from an earlier sit
    text = "Je ne peux pas répondre {sans calculatrice}."
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply_file(tmp_path, text))]) == 1
    assert "no JSON object of answers" in capsys.readouterr().err
    assert (exam / "sit.reply.txt").read_text(encoding="utf-8") == text
    assert not (exam / "sit.json").exists() and not (exam / "sit.log").exists()


def test_sit_is_bound_to_the_verified_spec(exam, course_dir, tmp_path):
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(ANSWERS)))]) == 0
    hashes = load_state(exam)["hashes"]
    assert sit_json(exam)["hashes"] == hashes
    assert f"spec.yaml sha256 {hashes['spec.yaml']}" in (exam / "sit.log").read_text(encoding="utf-8")
    assert sit.sit_matches(exam, hashes)
    assert not sit.sit_matches(exam, hashes | {"spec.yaml": "0" * 64})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"1.1": {"value": 1}}', {"1.1": {"value": 1}}),
        ('Réponses :\n```json\n{"1.1": {"value": 1}, "9.9": {}}\n```\nFin.', {"1.1": {"value": 1}}),
        ('Brouillon {"1.1": {"value": 0}} puis {"1.1": {"value": 1}, "1.2": {"code": "f = {}"}}',
         {"1.1": {"value": 1}, "1.2": {"code": "f = {}"}}),
        ('{"1.1": {"value": 0}} {"1.1": {"value": 2}}', {"1.1": {"value": 2}}),  # a tie: the last
        ('{"1.1": 3}', None),
        ('{"answers": {"1.1": {"value": 1}}}', {"1.1": {"value": 1}}),  # the inner object
        ("no object", None),
        ('{"1.1": {"value": 1}', None),
    ],
    ids=["bare", "fenced", "most-items", "tie", "not-objects", "nested", "none", "truncated"],
)
def test_parse_reply(text, expected):
    assert parse_reply(text, ["1.1", "1.2"]) == expected


# --- the gate ---------------------------------------------------------------------------


def test_stale_verify_refuses(exam, course_dir, tmp_path, capsys):
    with (exam / "spec.yaml").open("a", encoding="utf-8") as f:
        f.write("\n# edited after verify\n")
    reply = reply_file(tmp_path, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 1
    err = capsys.readouterr().err
    assert "spec.yaml changed after verify.log" in err and "run forge verify first" in err
    assert not (exam / "sit.json").exists() and not (exam / "sit.reply.txt").exists()


def test_unverified_exam_refuses(tmp_path, course_dir, capsys):
    exam = tmp_path / "exams" / "x"
    shutil.copytree(FIXTURES / "exam_ok", exam)
    reply = reply_file(tmp_path, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 1
    assert "run forge verify first" in capsys.readouterr().err


# --- the solver's folder and the claude call ----------------------------------------------


def add_refcard(course_dir: Path) -> None:
    path = course_dir / "sources" / "manifest.yaml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    manifest["docs"].append({"id": "card", "kind": "refcard", "pdf": "sources/card.pdf"})
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    (course_dir / "sources" / "docs").mkdir(parents=True)
    (course_dir / "sources" / "docs" / "card.txt").write_text("ZZCARD $z_{0.975}$", encoding="utf-8")


def files_in(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def assert_nothing_forbidden(files: dict[str, bytes], exam: Path) -> None:
    assert set(files) == {"paper.md", "ANSWER_FORMAT.md", "figures/fig1.png", "refcard.txt"}
    assert files["figures/fig1.png"].startswith(b"\x89PNG")
    for name in ("paper.md", "ANSWER_FORMAT.md", "refcard.txt"):
        text = files[name].decode("utf-8")
        found = [s for s in FORBIDDEN + [str(exam), exam.name, "spec.yaml", "exam.py", "corrige"] if s in text]
        assert found == [], (name, found)


def test_the_sit_folder_holds_only_the_paper(exam, course_dir, tmp_path):
    add_refcard(course_dir)
    _, course, values = verified_build(exam, course_dir)
    folder = tmp_path / "folder"
    folder.mkdir()
    prepare_paper(exam, course, load_spec(exam / "spec.yaml"), values, folder)
    files = files_in(folder)
    assert_nothing_forbidden(files, exam)
    paper = files["paper.md"].decode("utf-8")
    # What the student reads, values filled in.
    assert "## Exercice 1 : Durées de trajet (10 pt.)" in paper
    assert "de 40 étudiants" in " ".join(paper.split())
    assert "**Question 1.1 (1 pt.) :** Calculer la moyenne" in paper
    assert "**Code 1.2 (9 pt.) :** Écrire une fonction" in paper
    assert "intervalle de confiance à 95 \\%" in paper
    assert "$z = 1.96$" in paper
    assert "![Histogramme des durées de trajet.](figures/fig1.png)" in paper
    assert files["refcard.txt"].decode("utf-8") == "ZZCARD $z_{0.975}$"
    answer_format = files["ANSWER_FORMAT.md"].decode("utf-8")
    assert "- `1.2`: code to write" in answer_format and "- `2.2`: question" in answer_format


def test_sit_runs_claude_in_a_bare_folder(exam, course_dir, monkeypatch, capsys):
    add_refcard(course_dir)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("OLDPWD", str(exam))
    seen = []
    real_run = subprocess.run

    def fake_run(argv, **kwargs):
        if argv[0] != "claude":
            return real_run(argv, **kwargs)  # pdftoppm
        cwd = Path(kwargs["cwd"])
        seen.append((argv, kwargs, cwd, files_in(cwd)))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(ANSWERS), stderr="")

    monkeypatch.setattr(sit.subprocess, "run", fake_run)
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 0

    [(argv, kwargs, cwd, files)] = seen
    assert argv[:3] == ["claude", "-p", PROMPT]
    assert "--restricted" in argv and "--strict-mcp-config" in argv and "--mcp-config" not in argv
    assert "--disable-slash-commands" in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--tools") + 1] == "Read,Glob"
    assert argv[argv.index("--allowedTools") + 1 :] == ["Read", "Glob"]  # variadic: last
    assert not [a for a in argv[3:] if any(t in a for t in ("Bash", "Write", "Edit", "Web", "--add-dir"))]
    # The folder: fresh, outside the exam, the exams folder and the course workspace, then gone.
    workspace = course_dir.parent
    assert not cwd.is_relative_to(workspace) and not cwd.is_relative_to(exam)
    assert not cwd.exists()
    assert_nothing_forbidden(files, exam)
    env = kwargs["env"]
    assert not [k for k in env if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_API_KEY_"))]
    assert env["PWD"] == str(cwd) and "OLDPWD" not in env
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert statuses(exam)["1.1"] == "match"
    assert (exam / "sit.reply.txt").read_text(encoding="utf-8") == json.dumps(ANSWERS)


def test_reply_file_never_calls_claude(exam, course_dir, tmp_path, monkeypatch):
    def no_run(argv, **kwargs):
        raise AssertionError(f"ran {argv[0]}")

    monkeypatch.setattr(sit.subprocess, "run", no_run)
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(ANSWERS)))]) == 0


def test_claude_failure_is_reported(exam, course_dir, monkeypatch, capsys):
    real_run = subprocess.run

    def failing(argv, **kwargs):
        if argv[0] != "claude":
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Not logged in")

    monkeypatch.setattr(sit.subprocess, "run", failing)
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 1
    err = capsys.readouterr().err
    assert "claude exited with code 1" in err and "Not logged in" in err
    assert not (exam / "sit.json").exists()


def test_temporary_folder_inside_the_workspace_is_refused(exam, course_dir, monkeypatch, capsys):
    inside = exam.parent / "tmp"
    inside.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(inside))

    def no_run(argv, **kwargs):
        raise AssertionError(f"ran {argv[0]}")

    monkeypatch.setattr(sit.subprocess, "run", no_run)
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 1
    assert "set TMPDIR to a folder outside it" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("value", "detail"),
    [
        (10**400, "value inf is not finite"),
        (True, "value True is not a number"),
        ("x" * 50, "value 'xxxxxxxxxxxxxxxxxxxxxx… is not a number"),
    ],
    ids=["huge-int", "bool", "long-string"],
)
def test_odd_values_are_mismatches(exam, course_dir, tmp_path, value, detail):
    answers = ANSWERS | {"1.1": {"value": value, "text": "", "code": None}}
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(answers)))]) == 0
    item = next(i for i in sit_json(exam)["items"] if i["item"] == "1.1")
    assert item["status"] == "mismatch" and item["detail"].startswith(detail)
