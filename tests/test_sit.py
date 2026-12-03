"""``forge exam sit``: the solver's folder, the claude call, and the scoring (from ``--reply``)."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import matplotlib
import pytest
import yaml

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from forge.cli import main
from forge.course import load_course
from forge.exam import sit
from forge.exam.render import verified_build
from forge.exam.sit import PROMPT, parse_reply, prepare_paper
from forge.exam.spec import Question, load_spec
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


def items_of(exam: Path) -> dict[str, dict]:
    return {item["item"]: item for item in sit_json(exam)["items"]}


def sit_with(exam: Path, course_dir: Path, tmp_path: Path, answers: dict) -> int:
    return main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply",
                 str(reply_file(tmp_path, json.dumps(answers)))])


def fake_claude(monkeypatch, reply: str) -> None:
    """``claude -p`` answers ``reply``; every other command (pdftoppm, pdftotext) runs."""
    real_run = subprocess.run

    def fake_run(argv, **kwargs):
        if argv[0] != "claude":
            return real_run(argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout=reply, stderr="")

    monkeypatch.setattr(sit.subprocess, "run", fake_run)


def strip_new_keys(spec: dict) -> None:
    """The spec as written before marking, hint and answer existed."""
    for ex in spec["exercises"]:
        for item in ex["body"]:
            for key in ("marking", "hint", "answer"):
                item.pop(key, None)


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


def test_an_unparsable_reply_file_is_refused(exam, course_dir, tmp_path, capsys):
    (exam / "sit.json").write_text("{}", encoding="utf-8")  # from an earlier sit
    text = "Je ne peux pas répondre {sans calculatrice}."
    reply = reply_file(tmp_path, text)
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 1
    assert f"no JSON object of answers in {reply}" in capsys.readouterr().err
    assert (exam / "sit.json").read_text(encoding="utf-8") == "{}"
    assert not (exam / "sit.reply.txt").exists() and not list(exam.glob("sit-*"))


def test_a_solver_reply_without_answers_is_kept_and_the_last_sit_stays(exam, course_dir, tmp_path, monkeypatch,
                                                                        capsys):
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0
    before = snapshot(exam)
    fake_claude(monkeypatch, "Je ne peux pas répondre {sans calculatrice}.")
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 1
    assert "no JSON object of answers in the solver's reply (saved in" in capsys.readouterr().err
    after = snapshot(exam)
    assert (exam / "sit-2.reply.txt").read_text(encoding="utf-8") == "Je ne peux pas répondre {sans calculatrice}."
    assert {k: v for k, v in after.items() if k != "sit-2.reply.txt"} == before


def test_sit_is_bound_to_what_the_solver_saw(exam, course_dir, monkeypatch):
    fake_claude(monkeypatch, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 0
    hashes = load_state(exam)["hashes"]
    assert sit_json(exam)["source"] == "claude"
    assert sit_json(exam)["hashes"] == hashes
    assert len(sit_json(exam)["fingerprint"]) == 64
    assert f"spec.yaml sha256 {hashes['spec.yaml']}" in (exam / "sit.log").read_text(encoding="utf-8")
    assert sit.sit_matches(exam, course_dir)


def old_format_sit(exam: Path) -> None:
    """A sit by the solver as the engine wrote it before fingerprints: bound to the verify hashes."""
    old = {"source": "claude", "hashes": load_state(exam)["hashes"], "counts": {}, "items": []}
    (exam / "sit.json").write_text(json.dumps(old), encoding="utf-8")


def no_fingerprint(data: dict) -> None:
    del data["fingerprint"], data["fingerprint_version"]


def previous_scheme(data: dict) -> None:
    """The first fingerprint scheme's record: no version, a fingerprint the current scheme never gives."""
    del data["fingerprint_version"]
    data["fingerprint"] = "ab" * 32


@pytest.mark.parametrize("record", [no_fingerprint, previous_scheme, lambda data: None],
                         ids=["no-fingerprint", "previous-scheme", "current-scheme"])
def test_a_sit_of_any_scheme_holds_until_the_exam_changes(exam, course_dir, monkeypatch, record):
    fake_claude(monkeypatch, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 0
    data = sit_json(exam)
    assert data["fingerprint_version"] == sit.FINGERPRINT_VERSION
    record(data)
    (exam / "sit.json").write_text(json.dumps(data), encoding="utf-8")
    assert sit.sit_matches(exam, course_dir)  # unchanged: the same verify hashes
    edit_spec(exam, lambda s: s["exercises"][0]["body"][1].update(prompt="Calculer la moyenne, puis l'écart-type."))
    reverify(exam, course_dir)
    assert not sit.sit_matches(exam, course_dir)


def test_a_sit_without_a_fingerprint_is_bound_to_the_verify_hashes(exam, course_dir):
    old_format_sit(exam)
    assert sit.sit_matches(exam, course_dir)
    edit_spec(exam, lambda s: s["exercises"][0]["body"][1].update(solution="Une autre solution."))
    reverify(exam, course_dir)
    assert not sit.sit_matches(exam, course_dir)


def test_only_a_current_fingerprint_survives_an_edit_the_solver_could_not_see(exam, course_dir, monkeypatch):
    fake_claude(monkeypatch, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 0
    current = sit_json(exam)
    edit_spec(exam, lambda s: s["exercises"][0]["body"][1].update(solution="Une autre solution."))
    reverify(exam, course_dir)
    assert sit.sit_matches(exam, course_dir)
    previous_scheme(current)
    (exam / "sit.json").write_text(json.dumps(current), encoding="utf-8")
    assert not sit.sit_matches(exam, course_dir)  # another scheme: judged by its hashes alone


def test_history_add_counts_an_unchanged_exam_with_an_old_sit_as_sat(exam, course_dir, tmp_path):
    old_format_sit(exam)
    history = tmp_path / "history.json"
    assert main(["history", "add", str(exam), "--history", str(history)]) == 0
    assert json.loads(history.read_text(encoding="utf-8"))[0]["sat"] is True


def test_a_reply_file_is_not_a_sit_by_the_solver(exam, course_dir, tmp_path):
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0
    hashes = load_state(exam)["hashes"]
    assert sit_json(exam)["source"] == "reply" and sit_json(exam)["hashes"] == hashes
    assert sit_json(exam)["fingerprint"] is None
    assert not sit.sit_matches(exam, course_dir)


@pytest.mark.parametrize("content", [None, b'{"source": "claude", "hashes"', b"\xff\xfe{}", b"[]"],
                         ids=["missing", "truncated", "not-utf8", "not-an-object"])
def test_a_missing_or_corrupt_sit_json_is_no_sit(exam, course_dir, content):
    if content is not None:
        (exam / "sit.json").write_bytes(content)
    assert sit.sit_matches(exam, course_dir) is False


def test_the_saved_reply_can_be_scored_again(exam, course_dir, tmp_path):
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0
    first = sit_json(exam)
    saved = exam / "sit.reply.txt"
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(saved)]) == 0
    assert sit_json(exam) == first | {"run": 2}
    assert saved.read_text(encoding="utf-8") == json.dumps(ANSWERS)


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
    for name in ("sit.json", "sit.log", "sit.reply.txt"):  # from an earlier sit
        (exam / name).write_text("{}", encoding="utf-8")
    with (exam / "spec.yaml").open("a", encoding="utf-8") as f:
        f.write("\n# edited after verify\n")
    reply = reply_file(tmp_path, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 1
    err = capsys.readouterr().err
    assert "spec.yaml changed after verify.log" in err and "run forge verify first" in err
    assert [(exam / n).read_text(encoding="utf-8") for n in ("sit.json", "sit.log", "sit.reply.txt")] == ["{}"] * 3


def test_exam_written_before_marking_and_hints_cannot_be_sat(exam, course_dir, tmp_path, capsys):
    edit_spec(exam, strip_new_keys)
    assert verify_exam(exam, load_course(course_dir)).ok
    (exam / "sit.reply.txt").write_text("{}", encoding="utf-8")  # from an earlier sit
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 1
    err = capsys.readouterr().err
    assert "spec.yaml was written before marking schemes and hints" in err
    assert "add them to every item, run forge verify" in err
    assert (exam / "sit.reply.txt").read_text(encoding="utf-8") == "{}"
    assert [n for n in ("sit.json", "sit.log") if (exam / n).exists()] == []


def snapshot(folder: Path) -> dict[str, str]:
    """Every file under ``folder``: its path and the sha256 of its bytes."""
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def refuse_missing_reply(exam, course_dir, tmp_path, monkeypatch):
    return ["--reply", str(tmp_path / "no-such-reply.txt")]


def refuse_unparsable_reply(exam, course_dir, tmp_path, monkeypatch):
    return ["--reply", str(reply_file(tmp_path, "pas de JSON"))]


def refuse_stale_verify(exam, course_dir, tmp_path, monkeypatch):
    with (exam / "spec.yaml").open("a", encoding="utf-8") as f:
        f.write("\n# edited after verify\n")
    return ["--reply", str(reply_file(tmp_path, json.dumps(ANSWERS)))]


def refuse_other_course(exam, course_dir, tmp_path, monkeypatch):
    other = tmp_path / "other-course"
    shutil.copytree(course_dir, other)
    with (other / "course.yaml").open("a", encoding="utf-8") as f:
        f.write("\n# another course\n")
    return ["--course", str(other), "--reply", str(reply_file(tmp_path, json.dumps(ANSWERS)))]


def refuse_no_solver(exam, course_dir, tmp_path, monkeypatch):
    real_run = subprocess.run

    def no_claude(argv, **kwargs):
        if argv[0] == "claude":
            raise FileNotFoundError("claude")
        return real_run(argv, **kwargs)

    monkeypatch.setattr(sit.subprocess, "run", no_claude)
    # The build runs before the solver is called: a figure must come out as it was, even
    # a second later (matplotlib dates a PDF figure unless SOURCE_DATE_EPOCH is set).
    import datetime

    import matplotlib.backends.backend_pdf as backend_pdf

    class Later(datetime.datetime):
        @classmethod
        def today(cls):
            return datetime.datetime(2031, 1, 1)

    monkeypatch.setattr(backend_pdf, "datetime", Later)
    return []


@pytest.mark.parametrize(
    "refusal", [refuse_missing_reply, refuse_unparsable_reply, refuse_stale_verify, refuse_other_course,
                refuse_no_solver],
    ids=["missing-reply-file", "unparsable-reply-file", "stale-verify", "other-course", "no-solver"],
)
def test_a_refused_sit_leaves_the_exam_folder_as_it_was(exam, course_dir, tmp_path, monkeypatch, capsys, refusal):
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0  # an earlier sit: sit.*, sit-1.*
    extra = refusal(exam, course_dir, tmp_path, monkeypatch)
    before = snapshot(exam)
    args = ["exam", "sit", str(exam), "--course", str(course_dir), *extra]
    if "--course" in extra:
        args = ["exam", "sit", str(exam), *extra]
    assert main(args) == 1
    assert capsys.readouterr().err.startswith("error: ")
    assert snapshot(exam) == before


def test_unverified_exam_refuses(tmp_path, course_dir, capsys):
    exam = tmp_path / "exams" / "x"
    shutil.copytree(FIXTURES / "exam_ok", exam)
    reply = reply_file(tmp_path, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 1
    assert "run forge verify first" in capsys.readouterr().err


# --- the solver's folder and the claude call ----------------------------------------------


def add_refcard(course_dir: Path) -> None:
    """The course's refcard.pdf (``forge split`` writes it): render appends it to the paper."""
    with PdfPages(course_dir / "refcard.pdf") as pdf:
        for page in (1, 2):
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.5, 0.5, f"ZZCARD page {page}")
            pdf.savefig(fig)
            plt.close(fig)


def add_refcard_doc_text(course_dir: Path) -> None:
    """A refcard doc's extracted text in the course pack, without refcard.pdf."""
    path = course_dir / "sources" / "manifest.yaml"
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    manifest["docs"].append({"id": "card", "kind": "refcard", "pdf": "sources/card.pdf"})
    path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    (course_dir / "sources" / "docs").mkdir(parents=True)
    (course_dir / "sources" / "docs" / "card.txt").write_text("ZZDOCTEXT", encoding="utf-8")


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
    # The card the students get: the text of the course's refcard.pdf, page after page.
    assert " ".join(files["refcard.txt"].decode("utf-8").split()) == "ZZCARD page 1 ZZCARD page 2"
    answer_format = files["ANSWER_FORMAT.md"].decode("utf-8")
    assert "- `1.2`: code to write" in answer_format and "- `2.2`: question" in answer_format


def test_the_solver_gets_no_card_when_the_students_get_none(exam, course_dir, tmp_path):
    """A refcard doc's text but no refcard.pdf: render appends no card, and the solver gets none."""
    add_refcard_doc_text(course_dir)
    _, course, values = verified_build(exam, course_dir)
    folder = tmp_path / "folder"
    folder.mkdir()
    prepare_paper(exam, course, load_spec(exam / "spec.yaml"), values, folder)
    assert set(files_in(folder)) == {"paper.md", "ANSWER_FORMAT.md", "figures/fig1.png"}
    assert sit.refcard_text(course) is None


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


# --- the solver's code -------------------------------------------------------------------

REDUIRE = "def reduire(x):\n    return centrer(x) / np.std(x, ddof=1)\n"


def export_centrer(exam: Path, course_dir: Path) -> None:
    """build() also returns a centrer, and a later Code 2.3 calls it (the reference one)."""
    path = exam / "exam.py"
    text = path.read_text(encoding="utf-8").replace(
        '        "ic_haut": moyenne + marge,\n', '        "ic_haut": moyenne + marge,\n        "centrer": centrer,\n'
    )
    path.write_text(text + "\n\ndef centrer(x):\n    return x - np.mean(x)\n", encoding="utf-8")

    def add_code(spec: dict) -> None:
        body = spec["exercises"][1]["body"]
        body[1]["points"] = 8
        body[1]["marking"][2]["points"] = 1
        body.append({
            "kind": "code",
            "points": 1,
            "pattern": "histogram-code",
            "prompt": "Écrire une fonction \\texttt{reduire(x)} qui divise \\texttt{centrer(x)} par "
                      "l'écart-type corrigé de \\texttt{x}.",
            "solution": "On divise la série centrée par son écart-type corrigé.",
            "code": REDUIRE,
            "checks": [
                {"expr": "reduire(duree)", "expect": "(duree - moyenne) / ecart_type"},
                {"expr": "reduire(np.array([1.0, 2.0, 6.0]))", "expect": "[-2 / 7 ** 0.5, -1 / 7 ** 0.5, 3 / 7 ** 0.5]"},
            ],
            "ref": "TEST101 ch1",
            "trap": "Diviser par l'écart-type non corrigé.",
            "space": "M",
            "marking": [{"points": 1, "for": "la division par l'écart-type corrigé"}],
            "hint": "Reprendre la fonction de l'exercice 1.",
        })

    edit_spec(exam, add_code)
    report = verify_exam(exam, load_course(course_dir))
    assert report.ok, report.text()


def test_misnamed_function_is_a_mismatch_though_build_exports_the_name(exam, course_dir, tmp_path):
    export_centrer(exam, course_dir)
    centre = "def centre(x):\n    return x - np.mean(x)\n\nplt.hist(centre(duree), bins=8)\n"
    answers = ANSWERS | {"1.2": {"value": None, "text": "", "code": centre},
                         "2.3": {"value": None, "text": "", "code": REDUIRE}}
    assert sit_with(exam, course_dir, tmp_path, answers) == 0
    items = items_of(exam)
    assert (items["1.2"]["status"], items["1.2"]["detail"]) == ("mismatch", "Code 1.2: function centrer not defined")
    assert items["2.3"]["status"] == "match"


def test_correct_function_matches_though_build_exports_the_name(exam, course_dir, tmp_path):
    export_centrer(exam, course_dir)
    answers = ANSWERS | {"1.2": {"value": None, "text": "", "code": "def centrer(x):\n    return x - x.mean()\n"},
                         "2.3": {"value": None, "text": "", "code": REDUIRE}}
    assert sit_with(exam, course_dir, tmp_path, answers) == 0
    items = items_of(exam)
    assert (items["1.2"]["status"], items["1.2"]["detail"]) == ("match", "all 4 checks pass")
    assert (items["2.3"]["status"], items["2.3"]["detail"]) == ("match", "all 2 checks pass")


def test_later_item_calls_the_reference_function_not_the_solvers(exam, course_dir, tmp_path):
    """The solver's centrer (np.median: wrong) fails 1.2 only: 2.3 calls the reference one."""
    export_centrer(exam, course_dir)
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"2.3": {"value": None, "text": "", "code": REDUIRE}}) == 0
    assert statuses(exam) == {"1.1": "match", "1.2": "mismatch", "2.1": "mismatch", "2.2": "review", "2.3": "match"}


def test_solver_code_writes_nothing_into_the_workspace(exam, course_dir, tmp_path, monkeypatch):
    """Relative paths land in a temporary working directory; the cwd is restored, even after an error."""
    monkeypatch.chdir(tmp_path)
    writes = (
        "def centrer(x):\n    return x - x.mean()\n\nplt.hist(centrer(duree))\nplt.savefig('fig.png')\n"
        "with open('notes.txt', 'w') as f:\n    f.write('z')\n"
    )
    reply = reply_file(tmp_path, json.dumps(ANSWERS | {"1.2": {"value": None, "text": "", "code": writes}}))
    before = set(files_in(tmp_path))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(reply)]) == 0
    assert statuses(exam)["1.2"] == "match"
    sat_files = {f"exams/{exam.name}/{name}" for name in ("sit.json", "sit.log", "sit.reply.txt",
                                                            "sit-1.json", "sit-1.log", "sit-1.reply.txt")}
    assert set(files_in(tmp_path)) - before == sat_files
    assert Path.cwd() == tmp_path

    moves = "import os\nos.chdir(os.path.expanduser('~'))\nraise ValueError('boom')\n"
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.2": {"value": None, "text": "", "code": moves}}) == 0
    assert "ValueError: boom" in items_of(exam)["1.2"]["detail"]
    assert Path.cwd() == tmp_path and os.getcwd() == str(tmp_path)


# --- named answers, percentages --------------------------------------------------------------


def two_values(spec: dict) -> None:
    """Question 1.1 asks for the mean and the standard deviation: one key per value."""
    q = spec["exercises"][0]["body"][1]
    del q["answer"]
    q["answers"] = [{"label": "moyenne", "expr": "moyenne"}, {"label": "écart-type corrigé", "expr": "ecart_type"}]


def reverify(exam: Path, course_dir: Path) -> None:
    report = verify_exam(exam, load_course(course_dir))
    assert report.ok, report.text()


def test_each_named_value_is_asked_and_scored(exam, course_dir, tmp_path):
    edit_spec(exam, two_values)
    reverify(exam, course_dir)
    _, course, values = verified_build(exam, course_dir)
    assert "- `1.1`: question; give `values`: `moyenne`, `écart-type corrigé`" in sit.answer_format(load_spec(exam / "spec.yaml"))

    good = {"value": None, "values": {"Moyenne": 21.63, "écart-type  corrigé": 4.92}, "text": "", "code": None}
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.1": good}) == 0
    item = items_of(exam)["1.1"]
    assert item["status"] == "match"
    assert item["expected"] == {"moyenne": pytest.approx(21.6275), "écart-type corrigé": pytest.approx(4.92284, rel=1e-5)}
    log = (exam / "sit.log").read_text(encoding="utf-8")
    assert log.split("\n\n")[1].splitlines()[1].split()[:5] == ["1.1", "question", "1", "match", "21.63;"]

    one_wrong = {"value": 4.92, "values": {"moyenne": 21.63, "écart-type corrigé": 5.4}, "text": "", "code": None}
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.1": one_wrong}) == 0
    item = items_of(exam)["1.1"]
    assert item["status"] == "mismatch"
    assert item["detail"] == ("moyenne: 21.63 against 21.6275; écart-type corrigé: 5.4, expected 4.92284 "
                              "(rel 0.02, abs 0.006)")
    missing = {"value": 4.92, "text": "", "code": None}
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.1": missing}) == 0
    assert items_of(exam)["1.1"]["detail"].startswith("moyenne: no value given, expected 21.6275")


@pytest.mark.parametrize("label", ["écart-type corrigé", "ecart-type corrige", "Écart-type, corrigé.", "ÉCART-TYPE  CORRIGÉ",
                                   "« écart−type corrigé »"])
def test_a_named_value_is_found_whatever_its_accents_case_or_punctuation(exam, course_dir, tmp_path, label):
    edit_spec(exam, two_values)
    reverify(exam, course_dir)
    answer = {"value": None, "values": {"moyenne": 21.63, label: 4.92}, "text": "", "code": None}
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.1": answer}) == 0
    assert items_of(exam)["1.1"]["status"] == "match"


def named(*labels: str) -> Question:
    return Question.model_validate({"kind": "question", "points": 1, "pattern": "p", "prompt": "p", "solution": "s",
                                    "ref": "r", "answers": [{"label": label, "expr": "a"} for label in labels]})


def test_two_labels_that_differ_only_by_accents_are_one_label():
    with pytest.raises(ValueError, match="answers labels must differ .*: `écart` and `Ecart !` are one label"):
        named("écart", "Ecart !")


@pytest.mark.parametrize(("first", "second"), [("biais de T", "biais de T'"), ("T'", "T''"), ("n-1", "n+1"),
                                               ("x", "-x"), ("x*y", "x/y"), ("s_1", "s1"), ("x^2", "x2")])
def test_labels_that_differ_by_a_sign_are_two_labels(first, second):
    # Before: every punctuation mark was dropped, and these pairs collided at spec load.
    assert sit.same_label(first) != sit.same_label(second)
    assert [a.label for a in named(first, second).answers] == [first, second]


def test_a_prime_is_kept_and_a_quote_is_not():
    assert sit.same_label("biais de T’") == sit.same_label("Biais de T'") == "biaisdet'"
    assert sit.same_label("« moyenne »") == sit.same_label("“moyenne”") == sit.same_label("(moyenne)") == "moyenne"


def percent_key(spec: dict, prompt_says: str = "", unit: str | None = None, answer: str = "ecart_type / 100") -> None:
    q = spec["exercises"][0]["body"][1]
    q["prompt"] += prompt_says
    q["answer"] = answer
    if unit:
        q["answer_unit"] = unit


@pytest.mark.parametrize(
    ("prompt_says", "unit", "answer", "value", "status", "note"),
    [
        (r" Exprimer $s$ en \% de cent minutes.", "fraction", "ecart_type / 100", 4.92, "match", "same value as a percentage"),
        (" Exprimer ce pourcentage.", "percent", "ecart_type", 0.0492, "match", "same value as a fraction"),
        ("", "either", "ecart_type / 100", 4.92, "match", "same value as a percentage"),
        ("", None, "ecart_type / 100", 4.92, "mismatch", None),
        ("", None, "ecart_type / 100", 0.0492, "match", None),
    ],
    ids=["prompt-says-percent", "percent-key-fraction-given", "either", "fraction-strict", "same-form"],
)
def test_a_percentage_and_its_fraction_are_the_same_value(exam, course_dir, tmp_path, prompt_says, unit, answer,
                                                          value, status, note):
    edit_spec(exam, lambda spec: percent_key(spec, prompt_says, unit, answer))
    reverify(exam, course_dir)
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.1": {"value": value, "text": "", "code": None}}) == 0
    item = items_of(exam)["1.1"]
    assert item["status"] == status
    if note:
        assert item["detail"].endswith(note)
        assert note in (exam / "sit.log").read_text(encoding="utf-8")
    elif status == "match":
        assert "same value" not in item["detail"]


def scored(prompt: str, key: float, value: float, unit: str | None = None) -> str:
    """The status of ``value`` against a Question whose answer key is ``key``."""
    item = Question.model_validate({"kind": "question", "points": 1, "pattern": "p", "prompt": prompt,
                                    "solution": "s", "ref": "r", "answer": "k",
                                    **({"answer_unit": unit} if unit else {})})
    return sit._score_question(item, {"value": value}, {None: (key, None)})[0]


RATE = "Sur 40 trajets, 5 sont en retard. Quel est le taux de retard ?"
PERCENT = "Donner la part des trajets en retard, en %."


@pytest.mark.parametrize(
    ("prompt", "unit", "key", "value", "status"),
    [
        # measured: a value read in the wrong direction, or within an absolute margin, matched
        (PERCENT, None, 0.9, 0.009, "mismatch"),
        (PERCENT, None, 1, 0.01, "mismatch"),
        (PERCENT, None, 0, 0.5, "mismatch"),
        (PERCENT, None, 0, -0.6, "mismatch"),
        (PERCENT, None, 0.003, 0.5, "mismatch"),
        ("Au niveau 95 %, donner le quantile z.", None, 1.96, 196, "mismatch"),
        ("Au niveau 95 %, donner le quantile z.", None, 1.96, 0.0196, "mismatch"),
        (PERCENT, "fraction", 0.9, 0.009, "mismatch"),
        (PERCENT, "percent", 90, 9000, "mismatch"),
        # the readings that hold
        (RATE, None, 0.125, 0.125, "match"),
        (RATE, None, 0.125, 12.5, "match"),
        (RATE, None, 0.125, 12.49, "match"),
        (RATE, None, 0.125, 1.25, "mismatch"),
        (PERCENT, None, 0.125, 12.5, "match"),
        (PERCENT, "fraction", -0.2, -20, "match"),
        (PERCENT, "percent", 12.5, 0.125, "match"),
        (PERCENT, "percent", 12.5, 0.00125, "mismatch"),
        (PERCENT, "either", 0.125, 12.5, "match"),
        (PERCENT, "either", 12.5, 0.125, "match"),
        (PERCENT, None, 0, 0.004, "match"),  # as given: within the absolute margin of 0
        # « % » that does not qualify what is asked: no other reading
        ("Au niveau 95 %, donner l'intervalle : sa borne basse.", None, 0.4, 40, "mismatch"),
        ("Le taux est de 12 %. Calculer la moyenne.", None, 0.5, 50, "mismatch"),
        ("Donner le 90e percentile.", None, 0.9, 90, "mismatch"),
    ],
)
def test_a_proportion_is_read_in_its_other_form_only_in_the_declared_direction(prompt, unit, key, value, status):
    assert scored(prompt, key, value, unit) == status


def test_data_checks_are_not_run_with_the_solvers_code(exam, course_dir, tmp_path):
    def change(spec):
        code = spec["exercises"][0]["body"][2]
        code["checks"] = [c for c in code["checks"] if "moyenne" not in c["expr"]]
        code["data_checks"] = [{"expr": "moyenne", "expect": "np.sum(duree) / len(duree)"}]

    edit_spec(exam, change)
    reverify(exam, course_dir)
    answers = ANSWERS | {"1.2": {"value": None, "text": "", "code": "def centrer(x):\n    return x - x.mean()\n"}}
    assert sit_with(exam, course_dir, tmp_path, answers) == 0
    assert items_of(exam)["1.2"]["detail"] == "all 3 checks pass"


# --- runs kept, layout-proof binding ------------------------------------------------------


def test_every_run_is_kept(exam, course_dir, tmp_path):
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0
    first = (exam / "sit.log").read_text(encoding="utf-8")
    fixed = ANSWERS | {"2.1": {"value": 20.1, "text": "", "code": None}}
    assert sit_with(exam, course_dir, tmp_path, fixed) == 0
    assert (exam / "sit-1.log").read_text(encoding="utf-8") == first
    assert (exam / "sit-2.log").read_text(encoding="utf-8") == (exam / "sit.log").read_text(encoding="utf-8")
    assert json.loads((exam / "sit-1.reply.txt").read_text(encoding="utf-8")) == ANSWERS
    assert json.loads((exam / "sit-1.json").read_text(encoding="utf-8"))["counts"]["mismatch"] == 2
    assert sit_json(exam)["run"] == 2 and sit_json(exam)["counts"]["mismatch"] == 1
    assert "run 2" in (exam / "sit.log").read_text(encoding="utf-8").splitlines()[0]

    bad = reply_file(tmp_path, "pas de JSON")
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(bad)]) == 1
    assert not (exam / "sit-3.reply.txt").exists() and sit_json(exam)["run"] == 2


@pytest.mark.parametrize(
    "text",
    [
        "Calculer la moyenne.\\newpage",
        "Calculer \\vspace{1cm}la moyenne.",
        "Calculer la moyenne.\n\\medskip\n",
        "\\clearpage\nCalculer la moyenne.",
        "Calculer \\corrNeed{11.5cm}la moyenne.",  # an author's own macro of a length
        "\\noindent\\rule{0pt}{2cm}\nCalculer la moyenne.\\hspace*{1em}",
        "Calculer la moyenne.\n\\Needspace{5\\baselineskip}",
    ],
)
def test_layout_commands_never_reach_the_paper(text):
    assert sit.strip_layout(text).strip() in ("Calculer la moyenne.", "Calculer la moyenne.")


# --- a controlled random draw: the function takes rng ------------------------------------

TIRER = "def tirer(n, rng):\n    return rng.integers(1, 7, size=n)\n"
STUB = 'type("Zero", (), {"integers": lambda self, lo, hi, size: np.full(size, lo)})()'


def add_draw_item(spec: dict, code: str = TIRER) -> None:
    """Code 2.3: tirer(n, rng) draws n dice from the generator it is given."""
    body = spec["exercises"][1]["body"]
    body[1]["points"] = 8
    body[1]["marking"][2]["points"] = 1
    body.append({
        "kind": "code", "points": 1, "pattern": "histogram-code",
        "prompt": "Écrire \\texttt{tirer(n, rng)} qui tire n lancers d'un dé avec le générateur \\texttt{rng}.",
        "solution": "Un appel à \\texttt{rng.integers}.",
        "code": code,
        "checks": [
            {"expr": "tirer(n, np.random.default_rng(5))", "expect": "np.random.default_rng(5).integers(1, 7, size=40)"},
            {"expr": f"tirer(3, {STUB})", "expect": "[1, 1, 1]"},  # the draw is controlled: always the low end
        ],
        "ref": "TEST101 ch1", "trap": "Tirer avec np.random au lieu du générateur reçu.", "space": "S",
        "marking": [{"points": 1, "for": "le tirage avec rng"}], "hint": "Un générateur a une méthode integers.",
    })


IGNORES_RNG = "def tirer(n, rng):\n    return np.random.randint(1, 7, size=n)\n"


@pytest.mark.parametrize(("code", "ok"), [(TIRER, True), (IGNORES_RNG, False)], ids=["uses-rng", "ignores-rng"])
def test_a_seeded_generator_or_a_stub_checks_a_draw_the_same_way_in_verify_and_sit(exam, course_dir, tmp_path,
                                                                                code, ok):
    """verify runs the reference code and sit the solver's through the same runner: same verdict."""
    edit_spec(exam, lambda spec: add_draw_item(spec, code))
    report = verify_exam(exam, load_course(course_dir))
    assert report.ok is ok, report.text()
    edit_spec(exam, lambda spec: spec["exercises"][1]["body"][-1].update(code=TIRER))
    reverify(exam, course_dir)
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"2.3": {"value": None, "text": "", "code": code}}) == 0
    assert items_of(exam)["2.3"]["status"] == ("match" if ok else "mismatch")


@pytest.mark.parametrize("name", ["sit.json", "sit.log"])
def test_a_reply_kept_under_a_result_name_is_read_before_the_old_result_goes(exam, course_dir, name):
    (exam / name).write_text(json.dumps(ANSWERS), encoding="utf-8")
    assert main(["exam", "sit", str(exam), "--course", str(course_dir), "--reply", str(exam / name)]) == 0
    assert sit_json(exam)["source"] == "reply"
    assert (exam / "sit.reply.txt").read_text(encoding="utf-8") == json.dumps(ANSWERS)


def test_a_build_value_the_reference_code_also_binds_stays_visible_to_the_solver(exam, course_dir, tmp_path):
    """Only the functions the checks call are taken out of the solver's namespace."""
    reference = ("n = len(duree)\n\ndef centrer(x):\n    return x - np.mean(x)\n\n"
                 "plt.hist(centrer(duree), bins=n // 5)\nplt.xlabel(\"écart (min)\")\nplt.ylabel(\"effectif\")\n")
    edit_spec(exam, lambda spec: spec["exercises"][0]["body"][2].update(code=reference))
    reverify(exam, course_dir)
    solver = "def centrer(x):\n    return x - np.mean(x)\n\nplt.hist(centrer(duree), bins=n // 5)\n"
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"1.2": {"value": None, "text": "", "code": solver}}) == 0
    assert (items_of(exam)["1.2"]["status"], items_of(exam)["1.2"]["detail"]) == ("match", "all 4 checks pass")


def test_a_name_the_checks_read_must_come_from_the_solvers_code(exam, course_dir, tmp_path):
    """A one-line Code item computing a name that build() also returns: the solver's code
    must define it, the build value does not stand in for it."""
    path = exam / "exam.py"
    path.write_text(path.read_text(encoding="utf-8").replace(
        '        "ic_haut": moyenne + marge,\n', '        "ic_haut": moyenne + marge,\n        "ecarts": duree - moyenne,\n'
    ), encoding="utf-8")

    def add_code(spec: dict) -> None:
        body = spec["exercises"][1]["body"]
        body[1]["points"] = 8
        body[1]["marking"][2]["points"] = 1
        body.append({
            "kind": "code", "points": 1, "pattern": "histogram-code",
            "prompt": "Calculer dans \\texttt{ecarts} les écarts des durées à leur moyenne.",
            "solution": "On soustrait la moyenne.",
            "code": "ecarts = duree - np.mean(duree)\n",
            "checks": [{"expr": "ecarts", "expect": "np.array([x - duree.sum() / len(duree) for x in duree])"},
                       {"expr": "ecarts.mean()", "expect": "0.0"}],
            "ref": "TEST101 ch1", "trap": "Oublier de soustraire la moyenne.", "space": "S",
            "marking": [{"points": 1, "for": "les écarts"}], "hint": "Un écart est une différence.",
        })

    edit_spec(exam, add_code)
    reverify(exam, course_dir)
    for code, status in (("centres = duree - np.mean(duree)\n", "mismatch"), ("ecarts = duree - duree.mean()\n", "match")):
        assert sit_with(exam, course_dir, tmp_path, ANSWERS | {"2.3": {"value": None, "text": "", "code": code}}) == 0
        assert items_of(exam)["2.3"]["status"] == status, items_of(exam)["2.3"]["detail"]
    assert sit_with(exam, course_dir, tmp_path, ANSWERS | {
        "2.3": {"value": None, "text": "", "code": "centres = duree - np.mean(duree)\n"}}) == 0
    assert items_of(exam)["2.3"]["detail"] == "Code 2.3: ecarts not defined"


def test_a_sit_of_the_old_engine_is_kept_as_run_0(exam, course_dir, tmp_path):
    """Before runs were numbered, a sit wrote only sit.json, sit.log and sit.reply.txt."""
    old = {"source": "claude", "hashes": {}, "counts": {"match": 1, "mismatch": 3, "review": 0}, "items": []}
    (exam / "sit.json").write_text(json.dumps(old), encoding="utf-8")
    (exam / "sit.log").write_text("forge exam sit (old engine)\n", encoding="utf-8")
    (exam / "sit.reply.txt").write_text('{"1.1": {"value": 1}}', encoding="utf-8")
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0
    assert json.loads((exam / "sit-0.json").read_text(encoding="utf-8")) == old
    assert (exam / "sit-0.log").read_text(encoding="utf-8") == "forge exam sit (old engine)\n"
    assert (exam / "sit-0.reply.txt").read_text(encoding="utf-8") == '{"1.1": {"value": 1}}'
    assert sit_json(exam)["run"] == 1 and (exam / "sit-1.json").exists()
    assert sit_with(exam, course_dir, tmp_path, ANSWERS) == 0  # a numbered run is not copied again
    assert sit_json(exam)["run"] == 2
    assert json.loads((exam / "sit-0.json").read_text(encoding="utf-8")) == old


def test_a_review_item_shows_the_solvers_text_and_no_value(exam, course_dir, tmp_path):
    answers = ANSWERS | {"2.2": {"value": 0, "text": "ZZSOLVER une proportion d'intervalles", "code": None}}
    assert sit_with(exam, course_dir, tmp_path, answers) == 0
    log = (exam / "sit.log").read_text(encoding="utf-8")
    row = next(line for line in log.splitlines() if line.startswith("2.2 "))
    assert row.split()[:5] == ["2.2", "question", "1", "review", "-"]
    section = log[log.index("=== Question 2.2"):]
    assert "ZZSOLVER une proportion d'intervalles" in section
    assert "solver's value" not in section
    assert "--- solver's value: 21.5" in log  # a numeric item still shows its value


def test_a_text_kept_with_a_question_that_another_item_follows_can_be_sat(exam, course_dir, tmp_path, monkeypatch):
    # Exercise 2: a text kept with Question 2.1, then Question 2.2: the paper used to fail
    # to build (KeyError 'keep_with_next'), for the sit and for history add alike.
    edit_spec(exam, lambda s: s["exercises"][1]["body"][0].update(keep_with_next=True))
    reverify(exam, course_dir)
    fake_claude(monkeypatch, json.dumps(ANSWERS))
    assert main(["exam", "sit", str(exam), "--course", str(course_dir)]) == 0
    assert "**Question 2.2" in sit.paper_markdown(load_spec(exam / "spec.yaml"), load_course(course_dir),
                                                  verified_build(exam, course_dir)[2])[0]
    history = tmp_path / "history.json"
    assert main(["history", "add", str(exam), "--history", str(history)]) == 0
    assert json.loads(history.read_text(encoding="utf-8"))[0]["sat"] is True
