"""``forge index build`` and ``forge search``: chunks by page, item and block, their chapters,
BM25 ranking with filters, and the stale-index refusal. Fixtures: invented docs and the toy course."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from forge.cli import main
from forge.course import load_course
from forge.index import STALE, build, chunk_course, load_index, search, tokens

ROOT = Path(__file__).parent.parent
TOY = ROOT / "examples" / "toy-course" / "course"

SLIDES = """\
--- page 5 ---
Sampling distributions
A statistic varies from one sample to the next.

--- page 6 ---
The standard error
The standard error of the mean is sigma over the square root of n.
--- page 7 ---
Confidence interval for a proportion
p_hat plus or minus z times the standard error of a proportion.
"""

PAPER = """\
                      STAT101 - Final examination
Calculator allowed.

Exercice 1 : Estimation                                   8 pt.
A factory weighs bags of flour. This intro gives the data.

Question 1.1 (1 pt.) : Compute the mean weight of the bags.
Solution. The mean is the sum divided by n.
Question 1.1 shows that the line below is no heading.
Code 1.2 (1 pt.) : Write a function mean_weight(w) returning the mean.
def mean_weight(w):
    return sum(w) / len(w)
Exercise 2 (10 pts) – Regression
Two variables are measured on ten days.
Question 2.1 (2 pts). Compute the slope of the least-squares line.
Q 2.2 : Predict y at x = 3.
"""

TD = """\
Sheet 2 - practice
Exercice 1 : Warm-up
Compute a median.
Exercice 3 Residuals of a fit
Plot the residuals against the fitted values.
"""


def make_pack(root: Path, docs: dict[str, tuple[str, dict, str]], patterns: list[dict], chapters=(1, 2, 3, 4)) -> Path:
    """A course pack with the toy course's course.yaml, the ``docs`` (id: kind, meta, text) and
    a blueprint of ``patterns`` over ``chapters``."""
    course = root / "course"
    (course / "sources" / "docs").mkdir(parents=True)
    shutil.copy(TOY / "course.yaml", course / "course.yaml")
    manifest = [{"id": doc, "kind": kind, "pdf": "x.pdf", "meta": meta} for doc, (kind, meta, _) in docs.items()]
    (course / "sources" / "manifest.yaml").write_text(yaml.safe_dump({"docs": manifest}), encoding="utf-8")
    for doc, (_, _, text) in docs.items():
        (course / "sources" / "docs" / f"{doc}.txt").write_text(text, encoding="utf-8")
    blueprint = {
        "course": "STAT101",
        "chapters": [{"n": n, "title": f"Chapter {n}"} for n in chapters],
        "patterns": [{"kind": "question", "title": "T", "description": "D", **p} for p in patterns],
    }
    (course / "blueprint.json").write_text(json.dumps(blueprint), encoding="utf-8")
    return course


def chunks_of(course: Path, doc: str) -> list:
    chunks, _ = chunk_course(load_course(course))
    return [c for c in chunks if c.doc == doc]


@pytest.fixture
def pack(tmp_path: Path) -> Path:
    paper_meta = {"exam_kind": "final", "year": "2024-2025"}
    docs = {
        "slides02": ("slides", {"chapter": 2}, SLIDES),
        "2025-final-subject": ("exam_subject", paper_meta, PAPER),
        "2025-final-correction": ("exam_correction", paper_meta, PAPER),
        "td-02": ("td", {"chapter": 2}, TD),
        "td-02-corr": ("td_correction", {"chapter": 2, "sheet": "td-02"}, TD),
        "lab1": ("lab", {"variant": "solution"}, "```python\ndef mean_weight(w):\n\n    return sum(w) / len(w)\n```\n"),
    }
    patterns = [
        {"id": "mean", "chapter": 1, "occurrences": [{"doc": "2025-final-correction", "item": "1.1", "points": 1}]},
        {"id": "code-mean", "kind": "code", "chapter": 3,
         "occurrences": [{"doc": "2025-final-correction", "item": "1.2", "points": 1}]},
        {"id": "slope", "chapter": 2, "occurrences": [{"doc": "2025-final-correction", "item": "2.1", "points": 2}]},
        {"id": "residuals", "chapter": 4, "source": "td", "td_refs": ["td-02#3"]},
    ]
    return make_pack(tmp_path, docs, patterns)


# --- chunks -----------------------------------------------------------------------------------


def test_chunk_slides_by_page(pack):
    chunks = chunks_of(pack, "slides02")
    assert [c.loc for c in chunks] == ["p. 5", "p. 6", "p. 7"]
    assert [c.id for c in chunks] == ["slides02#0001", "slides02#0002", "slides02#0003"]
    assert chunks[1].text == ("The standard error\n"
                              "The standard error of the mean is sigma over the square root of n.")
    assert all("--- page" not in c.text for c in chunks)
    assert {(c.kind, tuple(c.chapters)) for c in chunks} == {("slides", (2,))}


def test_chunk_paper_by_item_with_intro(pack):
    chunks = chunks_of(pack, "2025-final-correction")
    assert [c.loc for c in chunks] == [
        "header", "Exercice 1", "Question 1.1", "Code 1.2", "Exercise 2", "Question 2.1", "Q 2.2"]
    header, intro, q11, code, *_ = chunks
    assert header.text == " " * 22 + "STAT101 - Final examination\nCalculator allowed."  # indents kept
    assert intro.text.startswith("Exercice 1 : Estimation  8 pt.\nA factory")  # the column gap shortened
    assert "Question 1.1" not in intro.text
    assert "is no heading" in q11.text  # a sentence starting "Question 1.1 shows" stays in the item
    assert code.text.endswith("def mean_weight(w):\n    return sum(w) / len(w)")  # indent kept


NESTED = """\
          def count_positive(rows):
              n = 0
              for row in rows:
                  for x in row:
                      if x > 0:
                          n += 1
                  print(n)
              return n
"""


@pytest.mark.parametrize("kind", ["slides", "td_correction", "exam_correction", "lab"])
def test_chunk_keeps_code_indentation(tmp_path, kind):
    """Code nested four levels deep, then lines back at outer levels, comes back as printed: only
    the indent all its lines share is removed (a cap on indents would rewrite the Python)."""
    head = {"slides": "--- page 3 ---\nCounting\n", "lab": "Counting\n\n"}.get(kind, "Code 1.1 (1 pt.) : Count.\n")
    meta = {"chapter": 1, "sheet": "td-01"} if kind == "td_correction" else {"chapter": 1}
    docs = {"doc": (kind, meta, head + NESTED)}
    if kind == "td_correction":
        docs["td-01"] = ("td", {"chapter": 1}, "Exercice 1 : Count.\n")
    course = make_pack(tmp_path, docs, [])
    [chunk] = chunks_of(course, "doc")
    lines = chunk.text.splitlines()
    code = lines[next(i for i, line in enumerate(lines) if "def count_positive" in line):]
    base = len(code[0]) - len(code[0].lstrip())
    assert all(line.startswith(" " * base) for line in code)
    assert [line[base:] for line in code] == [line[10:] for line in NESTED.splitlines()]
    assert [len(line) - len(line.lstrip()) - base for line in code] == [0, 4, 4, 8, 12, 16, 8, 4]


def test_chunk_long_text_windows(tmp_path):
    words = [f"w{i:03d}" for i in range(700)]
    lab = "Intro line.\n\n" + "\n".join(" ".join(words[i:i + 10]) for i in range(0, 700, 10)) + "\n"
    item = "Question 1.1 (1 pt.) : " + " ".join(words[:450]) + "\n"
    course = make_pack(tmp_path, {
        "lab1": ("lab", {}, lab),
        "paper": ("exam_correction", {"exam_kind": "final"}, item),
    }, [{"id": "p", "chapter": 1, "occurrences": [{"doc": "paper", "item": "1.1", "points": 1}]}])
    chunks = chunks_of(course, "lab1")
    # The 2-word block and the 700-word block: one over WINDOW, so not joined.
    assert [c.loc for c in chunks] == ["l. 1", "l. 3", "l. 28", "l. 53"]
    windows = [c.text.split() for c in chunks[1:]]
    assert [(w[0], w[-1], len(w)) for w in windows] == [("w000", "w299", 300), ("w250", "w549", 300),
                                                        ("w500", "w699", 200)]
    assert windows[0][-50:] == windows[1][:50]  # 50 words shared
    paper = chunks_of(course, "paper")
    assert [c.loc for c in paper] == ["Question 1.1", "Question 1.1"]  # an item keeps its loc
    assert [c.chapters for c in paper] == [[1], [1]]


def test_item_chapters_from_occurrences(pack):
    def chapters(doc):
        return {c.loc: c.chapters for c in chunks_of(pack, doc)}

    paper = chapters("2025-final-correction")
    assert paper == {"header": [1, 2, 3], "Exercice 1": [1, 3], "Question 1.1": [1], "Code 1.2": [3],
                     "Exercise 2": [2], "Question 2.1": [2], "Q 2.2": [1, 2, 3]}
    assert chapters("2025-final-subject") == paper  # the subject of the same kind and year
    # A sheet: its meta chapter, plus the chapter of a pattern whose td_ref names the exercise.
    sheet = {"header": [2], "Exercice 1": [2], "Exercice 3": [2, 4]}
    assert chapters("td-02") == sheet
    assert chapters("td-02-corr") == sheet  # its correction (meta.sheet) too
    assert chapters("lab1") == {"l. 1": []}  # no meta chapter, no pattern, in no chapter's doc_ids


# --- search -----------------------------------------------------------------------------------


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_search_ranks_exact_topic_first(pack, capsys):
    assert run(capsys, "index", "build", "--course", str(pack))[0] == 0
    code, out, _ = run(capsys, "search", "confidence interval for a proportion", "--course", str(pack))
    assert code == 0
    assert out.splitlines()[0] == "== slides02 p. 7 (slides, ch. 2) score 8.92"
    assert out.splitlines()[1] == "Confidence interval for a proportion"
    _, out, _ = run(capsys, "search", "least-squares slope", "--course", str(pack), "-k", "1")
    assert out.splitlines()[0].startswith("== 2025-final-correction Question 2.1 (exam_correction, ch. 2) score ")


def test_search_filters_chapters_and_kinds(pack, capsys):
    build(pack)
    meta, chunks = load_index(pack)
    hits = search(meta, chunks, "mean", kinds={"exam_correction"}, k=50)
    assert hits and {c.kind for _, c in hits} == {"exam_correction"}
    hits = search(meta, chunks, "mean", chapters=[3], k=50)
    assert hits and all(3 in c.chapters for _, c in hits)
    assert "lab1#0001" not in {c.id for _, c in hits}
    # exams: both paper kinds; td: a sheet and its correction.
    _, out, _ = run(capsys, "search", "mean", "--course", str(pack), "--kinds", "exams", "-k", "50")
    heads = [line for line in out.splitlines() if line.startswith("== ")]
    assert {h.split()[1] for h in heads} == {"2025-final-subject", "2025-final-correction"}
    _, out, _ = run(capsys, "search", "residuals", "--course", str(pack), "--kinds", "td", "--chapters", "4")
    assert [line.split()[1] for line in out.splitlines() if line.startswith("== ")] == ["td-02", "td-02-corr"]
    # Errors: one line, exit 1, nothing on stdout.
    for argv, message in [
        (["--chapters", "9"], "error: chapter 9 is not in the blueprint (chapters: 1, 2, 3, 4)"),
        (["--kinds", "slide"], "error: unknown kind 'slide' (kinds: chapter, "),
    ]:
        code, out, err = run(capsys, "search", "mean", "--course", str(pack), *argv)
        assert (code, out) == (1, "") and err.startswith(message) and len(err.splitlines()) == 1


def test_search_max_chars_cuts_the_output(pack, capsys):
    build(pack)
    _, full, _ = run(capsys, "search", "standard error", "--course", str(pack))
    _, out, _ = run(capsys, "search", "standard error", "--course", str(pack), "--max-chars", "120")
    assert len(out) <= 120 and out.endswith("[cut at --max-chars 120]\n")
    assert full.startswith(out.splitlines()[0])


def test_search_is_deterministic(tmp_path, capsys):
    same = "Bootstrap resampling draws samples with replacement.\n"
    course = make_pack(tmp_path, {
        "b-notes": ("other", {}, same), "a-notes": ("other", {}, same), "c-notes": ("other", {}, "Unrelated text.\n"),
    }, [])
    build(course)
    first = run(capsys, "search", "bootstrap samples", "--course", str(course))
    (course / "index" / "meta.json").unlink()
    build(course)
    assert run(capsys, "search", "bootstrap samples", "--course", str(course)) == first
    heads = [line for line in first[1].splitlines() if line.startswith("== ")]
    assert [h.split()[1] for h in heads] == ["a-notes", "b-notes"]  # a tie: the smaller chunk id first
    assert heads[0].split()[-1] == heads[1].split()[-1]


@pytest.mark.parametrize("change", ["edit a doc", "add a doc", "remove a doc", "edit the blueprint", "no index"])
def test_stale_index_exits_1(pack, capsys, change):
    build(pack)
    docs = pack / "sources" / "docs"
    if change == "edit a doc":
        (docs / "slides02.txt").write_text(SLIDES + "--- page 8 ---\nA new page.\n", encoding="utf-8")
    elif change == "add a doc":
        (docs / "extra.txt").write_text("Extra.\n", encoding="utf-8")
    elif change == "remove a doc":
        (docs / "lab1.txt").unlink()
    elif change == "edit the blueprint":
        path = pack / "blueprint.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"chapter": 4', '"chapter": 3'), encoding="utf-8")
    else:
        shutil.rmtree(pack / "index")
    code, out, err = run(capsys, "search", "standard error", "--course", str(pack))
    assert (code, out, err) == (1, "", f"error: {STALE}\n")
    assert STALE == "index missing or stale: run forge index build"
    assert run(capsys, "index", "build", "--course", str(pack))[0] == 0
    assert run(capsys, "search", "standard error", "--course", str(pack))[0] == 0


def test_tokens_fold_accents_and_drop_stop_words():
    assert tokens("L'estimateur des moindres carrés de la variance, and the σ of X") == [
        "estimateur", "moindres", "carres", "variance", "σ"]


# --- the toy course ---------------------------------------------------------------------------


def test_index_build_on_toy_course(tmp_path, capsys):
    shutil.copytree(TOY.parent, tmp_path / "toy")
    course = tmp_path / "toy" / "course"
    code, out, _ = run(capsys, "index", "build", "--course", str(course))
    assert code == 0 and out.startswith(f"{course / 'index'}: 51 chunks in ")
    meta = json.loads((course / "index" / "meta.json").read_text(encoding="utf-8"))
    assert meta["version"] == 2 and meta["chunks"] == 51 and meta["chapters"] == [1, 2, 3]
    assert set(meta["sha256"]) == {f"sources/docs/{p.name}" for p in (course / "sources" / "docs").glob("*.txt")} | {
        "blueprint.json", "sources/manifest.yaml"}
    assert meta["avgdl"] > 0 and meta["df"]["variance"] >= 2
    rows = [json.loads(line) for line in (course / "index" / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 51 and set(rows[0]) == {"id", "doc", "kind", "chapters", "loc", "text"}
    assert {(r["doc"], r["loc"]) for r in rows} >= {("2024-final-correction", "Exercise 1"),
                                                    ("2025-final-subject", "Question 1.4")}
    # Up to date: nothing written.
    stamp = (course / "index" / "chunks.jsonl").stat().st_mtime_ns
    code, out, _ = run(capsys, "index", "build", "--course", str(course))
    assert (code, out) == (0, f"{course / 'index'}: up to date\n")
    assert (course / "index" / "chunks.jsonl").stat().st_mtime_ns == stamp
    _, out, _ = run(capsys, "search", "margin of error surveyed", "--course", str(course), "-k", "1")
    assert out.startswith("== 2025-final-subject Question 1.4 (exam_subject, ch. 3) score 9.60\nQuestion 1.4 (3 pts).")
    # The index is generated output: course check ignores it, git ignores it in the toy course.
    assert run(capsys, "course", "check", str(course))[:2] == (0, "course OK\n")
    ignored = subprocess.run(["git", "check-ignore", "-q", "examples/toy-course/course/index/chunks.jsonl"],
                             cwd=ROOT, check=False)
    assert ignored.returncode == 0
