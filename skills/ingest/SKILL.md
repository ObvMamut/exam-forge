---
name: ingest
description: Use when the user wants to ingest, import or add a course to exam-forge - lecture notes, revision sheets, lecture slides, past exam papers (annales, sujets, corrigés) with their corrections, or lab notebooks - or to refresh an existing course pack after new sheets, slides or past papers arrive.
---

# Ingest a course

## Overview

`/ingest` turns a course's PDFs and notebooks into a **course pack**: the directory that
`/exam`, `/lecture` and `/video` read. The `forge` CLI does the exact parts (page
extraction, splitting, validation, rendering). You do the judgment: where each document
starts and ends, what each exam item tests, which items test the same skill, and what
the slides teach that the papers do not ask, and which skills the TD exercise sheets
practise.

The blueprint is the product. Exam generation samples exercise themes and question
patterns by how often they occur in the past papers, so a blueprint that misses items or
splits one skill into five patterns produces exams that do not look like the real ones.

**Arguments:** `<pdf | notebook folder>... [--lectures <dir|file>]... [--exams <dir|file>]...
[--td <dir|file>]... [--course <dir>]`. The course pack is `course/` in the current directory
unless `--course` names another directory. With no inputs, use the PDFs in the current
directory and say which ones you took.

**Folders by role.** `--lectures` holds the lecture notes, slides and lab notebooks,
`--exams` the past papers and their corrections, `--td` the TD exercise sheets and their
corrections; each may be absent, and each may be given several times, naming a folder or a
single file (`--lectures slides --lectures notes.pdf --exams papers.pdf`: notes and papers
share a folder). An option may come as one word, `--lectures=<dir>` (the terminal app writes
them so, as a path may start with `-`): pass it on in that form. A file found under one of them has a **role**, a strong
hint of its kind (table in step 2): lectures give `chapter`, `slides`, `lab` or `refcard`;
exams give `exam_subject` or `exam_correction`; td gives `td` or `td_correction`. Read the
file anyway: a mismatch (a correction in the lectures folder) is yours to settle and
to report. With none of the three options the skill works on the files given as
arguments, as always, and steps 0b and 10 do not apply.

**Headless runs** (`forge run ingest --lectures notes --exams annales --td tds`, or
`forge run ingest notes.pdf annales.pdf`) allow only the `forge`
commands below and `pdftoppm`, plus the Read, Write, Edit, Glob and Grep tools.
Everything below uses only those: Glob lists files, Grep searches them, the Write tool
creates directories; no `python3`, `find`, `grep` or chained shell commands.

## Hard rules

- **Never modify an input file.** PDFs and notebooks are read-only. Never write inside a
  notebook folder (no `jupyter`, no `nbconvert --inplace`, no saving).
- **Everything you write goes inside the course dir**, except working files such as the
  item inventory, which go in a scratch directory (`<scratch>`: your scratchpad or a
  temporary directory). The pack holds private course material: never copy any of it
  into the engine repository or any other git repository.
- Use `forge` for extraction and splitting. Do not hand-roll `pdftotext` page cuts.
- **Never name a teacher** in anything you write: blueprint, transcripts, report. Slides
  print the teacher's name on the title page and in footers; the pack feeds exams and
  lectures that get shared. Cite a deck by its doc id.

## Course pack layout

```
<course>/
  course.yaml               # name, code, language, exam formats, difficulty, sources
  sources/manifest.yaml     # every document: id, kind, pdf+pages or notebook, meta
  sources/inputs.json       # forge sources record: each input file's role and sha256, for the next run
  sources/pages/<stem>/     # forge pages output: pNNN.txt + index.md per PDF
  sources/docs/<id>.txt     # forge split output, one text file per document
  sources/transcripts/<id>/pNNN.tex  # your LaTeX transcription of a slide that is a picture
  refcard.pdf               # only if the papers come with a reference card
  blueprint.json            # chapters, exercise themes, question patterns
  blueprint.md              # forge blueprint md output, the human revision list
  blueprint.prev.json       # previous blueprint, only after a re-run
```

## Procedure

### 0. Re-run? Save the old blueprint first

If `<course>/blueprint.json` exists, Read it and Write its content, unchanged, as
`<course>/blueprint.prev.json` **before anything else** (no shell copy: a headless run has
none). Keep the existing pattern ids for skills that are unchanged, so exam
history and lectures that cite them stay valid. Re-run every step below: new papers
change frequencies (with folders by role, step 0b says which files you read again).

### 0b. Folders by role: what is new?

Only with `--lectures`, `--exams` or `--td`. List what the folders hold and what changed
since the last run, giving exactly the options you were given (each as many times, with
the same folders and files):

```bash
forge sources scan --course <course> --lectures=<dir> --exams=<dir> --td=<dir>
```

Each PDF and notebook comes with its role and a status against `<course>/sources/inputs.json`:
`new`, `changed` (its content or its role differs from the last run), `unchanged`, or
`removed` (recorded, gone from the folder). The first run has everything `new`. Then:

- **Only `new` and `changed` files are read** in steps 1 to 4b and for the blueprint's items
  (6a, 6h); the manifest keeps the entry of every `unchanged` file as it is, and the ids of
  a `changed` file's docs stay (re-check its page ranges). Say in the report what you read
  and what you left alone.
- A `removed` file: tell the user, drop its docs from the manifest and from every
  `doc_ids`, and take its occurrences and `td_refs` out of the blueprint, keeping a pattern
  that other papers or sheets still support. `forge split` fails on a doc whose file is gone.
- Nothing `new`, `changed` or `removed`: say so and stop; do not rewrite anything.

### 1. Extract every PDF page by page

```bash
forge pages <file.pdf> <course>/sources/pages/<stem>
```

One directory per PDF (`<stem>` = the file name without `.pdf`, lower-case, no spaces).
Each holds `p001.txt`, `p002.txt`, ... and `index.md` (one line per page: its first
non-empty lines). Two flags end a line when they apply; they matter for slide decks:

- `| overlay_of: pMMM`: the page is an earlier build of page MMM (same first line, every
  line of it also on MMM), as Beamer `\pause` produces. `forge split` drops it from a
  `slides` doc: page MMM repeats it. A page flagged `needs_transcription` is never an
  overlay: two picture slides can share their title and show different pictures.
- `| needs_transcription`: fewer than 200 characters of text besides the running header
  and footer, and one image covering at least 40 % of the page. Usually a proof pasted
  as a picture, which `pdftotext` cannot read: step 4b transcribes it.

### 2. Classify page ranges and write `sources/manifest.yaml`

Read each `index.md`, then **open the page files on both sides of every boundary** you
pick. Index lines are only the first lines of a page; a blank paper and its correction
usually have identical title pages.

| kind | what it is | required meta |
|---|---|---|
| `exam_subject` | a blank past paper | `exam_kind`, `year` |
| `exam_correction` | the same paper with solutions | `exam_kind`, `year` |
| `chapter` | one lecture-notes or revision-sheet chapter | `chapter` (its number) |
| `slides` | one lecture slide deck, the whole file | `chapter` (its number), or `recap: "true"` for a deck that reviews the whole course |
| `refcard` | a reference card / formula sheet handed out with the exam | none |
| `lab` | a lab notebook (step 3) | `variant`; `chapter` when the match is obvious |
| `td` | one TD exercise sheet (a PDF, or a notebook) | `chapter` (the chapter it practises, a number) |
| `td_correction` | the solutions of a sheet | `chapter`, `sheet` (the id of its `td` doc) |
| `other` | anything else worth keeping | none |

How to decide:

- **A document starts at a title page** (course line, year, exam title, duration). Exercise
  headings inside a paper are not boundaries.
- **Correction vs subject:** the correction gives a worked solution for *every* item
  (look for "Solution", "Corrigé", "Correction", code answers, filled-in values). Check
  the body pages, not the title page. A blank paper can still show a few answers (e.g.
  the code items): when the same paper appears twice, the copy with a solution under
  every item is the correction.
- **`exam_kind`:** a short lower-case word per kind of paper, taken from the titles, e.g.
  `final` and `midterm`. Use the same word everywhere: it keys `course.yaml` formats and
  every frequency count.
- **`year`:** the academic year printed on the paper, as written (e.g. `"2024-2025"`).
  Subject and correction of one paper share `exam_kind` and `year`: that is how they are
  paired.
- **A paper marked on a different scale** than the others (e.g. out of 40): add
  `total: "40"` to its meta.
- **TD sheets and their corrections** are told apart as papers are: the correction gives a
  worked solution for every exercise. A file may hold the sheet, then its solutions: two docs
  by page range. One doc per sheet (not per exercise); `chapter` is the chapter whose
  skills the sheet practises, read from its content, which need not be the sheet's own
  number. A correction names its sheet in `meta.sheet`; `forge course check` refuses a
  `td` or `td_correction` without a numeric `chapter`, or a `sheet` that is not a `td` doc.
  A sheet with no correction is fine.
- **A reference card is one `refcard` doc** spanning all its pages, even when its pages
  have different titles. At most one refcard per course.
- **A slide deck is one `slides` doc: the whole file, no `pages`.** A deck is one
  lecture: a page range only risks leaving slides out, and refs and transcripts use the
  PDF's own page numbers anyway. A deck that teaches two chapters takes the first as
  `chapter` and goes into both chapters' `doc_ids` (6d).
- Page ranges are inclusive and 1-based, and must not overlap within a PDF. Cover every
  page that belongs to a document; leave out only blank or cover pages.

**Ids** must match `^[A-Za-z0-9][A-Za-z0-9._-]*$` (they become file names). Use
`<year>-<exam_kind>-subject` / `<year>-<exam_kind>-correction` with `<year>` = the second
year of the academic year (`2024-final-correction` for 2023-2024), `ch01`...`chNN`,
`ch01-slides`...`chNN-slides` and `recap-slides` for decks, `refcard`, `td01`...`tdNN` and
`td01-correction` for sheets and their solutions (numbered as the sheets are), and
`lab01-solution` / `lab01-student` for notebooks.

**Paths** (`pdf`, `notebook`) are resolved against the course dir, not the current
directory: write `../notes.pdf` for a PDF next to `course/`, or an absolute path.

```yaml
docs:
  - id: ch01
    kind: chapter
    pdf: ../notes.pdf
    pages: [1, 6]
    meta: {chapter: 1}
  - id: 2024-final-subject
    kind: exam_subject
    pdf: ../past-papers.pdf
    pages: [12, 17]
    meta: {exam_kind: final, year: "2023-2024"}
  - id: 2024-final-correction
    kind: exam_correction
    pdf: ../past-papers.pdf
    pages: [18, 23]
    meta: {exam_kind: final, year: "2023-2024"}
  - id: refcard
    kind: refcard
    pdf: ../past-papers.pdf
    pages: [60, 61]
  - id: ch01-slides
    kind: slides
    pdf: ../slides/lecture1.pdf
    meta: {chapter: 1}
  - id: lab01-solution
    kind: lab
    notebook: /abs/path/labs/lab1/lab1-solution.ipynb
    meta: {chapter: 1, variant: solution}
  - id: td01
    kind: td
    pdf: ../td/td1.pdf
    meta: {chapter: 1}
  - id: td01-correction
    kind: td_correction
    pdf: ../td/td1-correction.pdf
    meta: {chapter: 1, sheet: td01}
```

### 3. Add notebook docs

For each notebook folder given (or, with folders by role, each notebook
that `forge sources scan` listed under `--lectures`; a notebook under `--td` is a `td` doc,
not a `lab`), list the notebooks with Glob (`**/*.ipynb` in the
folder), leaving out those under `.ipynb_checkpoints/` and the `Untitled*` ones.

- Drop scratch duplicates of another notebook (names containing `copy`, `copie`,
  `Copy of`, `-backup`...). Keep everything else.
- **One doc per notebook**, kind `lab`. A solution or "expected" version and the
  student's own version are separate docs, with ids built from the file names.
- **`meta.variant` comes from the content, not the file name.** Read each notebook with
  `forge nb2txt <nb.ipynb>` (markdown and code, **outputs dropped**: a statement
  notebook's expected outputs do not reach `sources/docs`) and count its code cells,
  each a block fenced as `python`, and the empty ones; a file named "expected" or
  "solution" can hold only the statement and its saved outputs, and a student file can
  be untouched.

  | variant | content |
  |---|---|
  | `statement` | the exercise text, code cells (nearly) empty |
  | `student` | the student's own attempt, code cells filled in |
  | `solution` | complete reference code |
  | `other` | not course material (a generic tool tutorial): no `chapter`, and keep it out of `chapters[].doc_ids` |
- Set `meta.chapter` when the lab clearly matches one chapter (same topic as the sheet).
- Use the absolute path: notebook folders usually live outside the workspace.

### 4. Split

```bash
forge split <course>
```

It writes `sources/docs/<id>.txt` for every doc and `refcard.pdf` for the refcard, and
fails on overlapping ranges or out-of-range pages. Fix the manifest and re-run until it
is clean. Then open the first and last lines of each exam doc to confirm the boundaries.

A `slides` doc is written page by page: each page kept starts with a line
`--- page N ---` (N = the PDF page), pages marked `overlay_of` are left out, and a
page's transcript, when there is one, follows its text under a line
`[transcribed from the image on this page]`. Other kinds are one plain text.

### 4b. Transcribe the slides that are pictures

`pdftotext` returns almost nothing for a slide whose content is one image, so whatever
it teaches is missing from `sources/docs` until you write it down. For each `slides`
doc, list the pages to transcribe: the lines of `<course>/sources/pages/<stem>/index.md`
that say `needs_transcription` (Grep).

For each page N it lists:

1. Render it, then read the PNG:

   ```bash
   pdftoppm -r 110 -png -f N -l N <deck.pdf> <scratch>/<doc-id>
   ```

   pdftoppm appends the page number, zero-padded to the width of the page count
   (`<doc-id>-07.png` for page 7 of a 45-page deck).
2. Write what the slide shows, as LaTeX, to
   `<course>/sources/transcripts/<doc-id>/pNNN.tex` (NNN = N on three digits):
   sentences as text, formulas in `\[ ... \]` or `align*`, in the slide's language and
   order, nothing added. A plot or a photo rather than text or formulas gets one comment
   line saying what it shows (`% figure: histogram of the waiting times`), so every
   flagged page has a file.
3. **Re-derive every equation line before trusting it.** Reading a picture loses bars,
   hats, primes, indices and signs, and the transcript is read later as if it were the
   slide. Check that each line follows from the previous ones and the slide's
   hypotheses. When one does not, render the page again at `-r 200` and re-read that
   spot. If the slide itself is wrong, keep what it prints and add a comment
   `% slide error: <the correct line>`; never fix it silently.

Then run `forge split <course>` again, and check that each deck's text has one
`[transcribed from the image on this page]` line per transcript file: Grep counts the
lines matching `^\[transcribed from the image on this page\]` in
`<course>/sources/docs/<doc-id>.txt` (count mode), Glob lists
`<course>/sources/transcripts/<doc-id>/*.tex`.

### 5. Write `course.yaml`

Read every exam doc. Then:

```yaml
name: <course title, as printed>
code: <course code, as printed>
language: <ISO code of the papers' language, e.g. fr, en>
formats:
  <exam_kind>:            # one per exam_kind in the manifest
    duration: <as printed on the most recent paper, e.g. 1h30>
    total_points: <total of the most recent paper>
    exercises: <number of exercises of the most recent paper>
    header:
      course_line: <verbatim>
      year_label: <verbatim, with the year replaced by {year}, e.g. "Année {year}">
      title: <verbatim, e.g. "Final examination">
      rules: <verbatim rules paragraph, joined into one line>
difficulty:
  1: "Everything given: one formula per question, results given (\"show that\"), code signature and skeleton given."
  2: "Direct application, heavy guidance, results given."
  3: "Direct application, light guidance, most intermediate results given."
  4: "Slightly easier than the real papers."
  5: "Like the real papers."
  6: "Slightly harder than the real papers: one multi-step question, fewer results given."
  7: "Several multi-step questions, results not given, less scaffolding, code with a loop or an edge case."
  8: "Multi-step derivations, results not given (\"compute\"), little scaffolding, harder code, one question from an adjacent chapter."
  9: "No guidance at all: derivations and code without signatures, one question mixing two of the tested chapters."
  10: "Challenge: longer chained problems, a short proof not done in class, edge-case code."
sources:
  - <every input PDF and notebook folder, relative to the course dir or absolute>
```

- **Header strings are copied verbatim** from the most recent paper of that kind,
  characters and punctuation included. If that paper misprints something every other
  paper prints correctly (e.g. a swapped letter in the course code), use the majority
  spelling and say so in your report.
- **Formats come from the papers, never from assumptions.** When the papers disagree
  (an older paper on another scale, a different number of exercises), the format follows
  the most recent paper and the older paper records its own value in its meta.
- **`difficulty`: ten levels, 1 to 10, written in the course's language** (translate the table above
  into it, keeping its meaning; 5 is "like the real papers"). `/exam` prints the chosen
  level's text before writing; `forge course check` warns about a course still on five levels. Quote a
  value that holds `: `.
- **`labels`: the words the exam paper prints.** forge has them for `fr` and `en`; for
  those, write `labels` only to match a word the papers print differently. For **any
  other language**, write every key, in the papers' language and wording: `question`,
  `code`, `exercise`, `points`, `solution`, `reference`, `correction` (the correction's
  title), `pages_line` (with `{n}`, e.g. "Diese Klausur hat {n} Seiten."),
  `corrige_pages_line` (the correction stating the paper's page count, with `{n}`, e.g.
  "Die Klausur hat {n} Seiten."), `duration_line` (with `{d}`). A missing key prints in English: `forge course check`
  warns about it.

### 6. Write `blueprint.json`

Work in this order. Each step feeds the next.

**a. Inventory every item.** For each `exam_correction` doc, list every numbered item
with its points and what it asks. Items are whatever the papers number: `Question 2.3
(1 pt.)`, `Code 1.4 (2 pt.)`, `Exercise 3(b) [4 marks]`... Find them with Grep and a regex
adapted to the papers (for `Question n.m (k pt.)` / `Code n.m (k pt.)` labels:
`(Question|Code) \d+\.\d+ \(\d+(?:[.,]\d+)? pts?\.?\)` over
`<course>/sources/docs/*-correction.txt`), then read the text around each one: the regex
finds labels, only reading tells you the skill. Write the inventory to
`<scratch>/inventory.tsv`, one row per item, tab-separated: `doc  item  points  kind`
(`doc` = the correction id, `item` = the label number such as `2.3`, `kind` = `question`
or `code`).

Check the inventory against the papers:

```bash
forge blueprint inventory <scratch>/inventory.tsv
```

It prints, per correction and exercise, the number of items, their points and the item
numbers missing from the sequence (`n.m` = item m of exercise n), and refuses a row given
twice. There must be no gap, and the points of each exercise must equal the total
printed in its heading. `pdftotext` can split a label across lines or drop it next to a
figure; find the missing ones by reading.

**b. Group items into patterns.** A pattern is one skill a student must have, stated
independently of the exercise's context:

- **Merge** items that test the same skill in different contexts and papers
  ("write a function returning the empirical error rate of a classifier" covers every
  such item whatever the dataset).
- **Split** items that test different skills even when they share a context or a
  function name (deriving a gradient vs coding its iteration).
- A pattern with only one occurrence is fine when the skill really appears once.
  Twenty one-occurrence patterns in a row means you are not merging.
- `kind` is `code` when the answer is code, `question` otherwise (derive, compute,
  interpret, read a figure). Never mix kinds in one pattern.

**c. Fill every field.**

| field | content |
|---|---|
| `id` | kebab-case, unique, stable across re-runs (`error-rate-function`) |
| `kind` | `question` or `code` |
| `chapter` | the chapter whose notes teach the skill (see `chapters` below) |
| `title`, `description` | the skill, in the course's language; the description says what a full answer contains |
| `examples` | 2-4 short paraphrases of real items, with their context |
| `occurrences` | one `{doc, item, points}` per inventory row: `doc` is the **correction** id, `item` the label number (`"2.3"`), `points` as printed on the label |
| `pitfalls` | the traps: what the corrections warn about, stress or explicitly rule out, and the classic errors on this skill. Concrete, one line each. When an official solution is itself wrong (a typo, an uninitialised variable, a wrong count), record the trap and never copy the bug |
| `refs` | where the skill is taught, in the notes' own numbering: `"Sheet 3, eq. (12)"`, `"Chapter 5, §2.1"`, lab ids like `lab04-solution`, or slides as `"ch05-slides p. 14"` (N of the `--- page N ---` marker) |
| `source` | `exams` (the default) for a skill the papers ask; `slides` for one only the slides teach (6g) |
| `in_slides` | `true` (the default); `false` when no slide of this year's decks teaches the skill (6g) |
| `out_of_scope` | `false` (the default); `true` when the slides put the skill outside the syllabus (6g) |

**d. Chapters.** One `{n, title, doc_ids}` per chapter of the notes, numbered as the
notes number them, `doc_ids` = its `chapter` doc plus matching `slides` and `lab` docs
(a `recap: "true"` deck goes into none). A topic the
exams test but the notes do not cover gets its own chapter after the last one, with
`doc_ids` = the lab and correction docs it is learned from. Mention it in the report.

**e. Exercise themes.** One theme per recurring kind of exercise (an exercise = a
numbered top-level part of a paper): `{id, title, kinds, points_range, chapters,
occurrences}`. `occurrences` are the correction doc ids where the theme appears,
`kinds` the exam kinds it appears in, `chapters` every chapter whose patterns occur in
those exercises. `points_range` is the [min, max] exercise total seen, **on the format's
scale**: rescale exercises from a paper marked on another total (an 18-point exercise of
a paper out of 40 counts as 9 for a format out of 20). Every exercise of every correction
belongs to exactly one theme.

**f. Check coverage mechanically.** Before validating, compare the inventory with the
blueprint: every inventory row must be exactly one occurrence of a pattern of the same
kind, and nothing else.

```bash
forge blueprint inventory <scratch>/inventory.tsv --course <course>
```

It lists the items missing from the blueprint, the occurrences not in the inventory,
those in more than one occurrence and those of another kind than the inventory's, and
exits 1 until all four are empty (`coverage OK`).

**g. Read the slides against the blueprint.** Only when the course has `slides` docs.
Read each deck in `sources/docs/<doc-id>.txt`, transcripts included, next to the
patterns of its chapter. A re-run keeps every pattern id, `slides` patterns included
(step 0).

- **`notation`** (on the chapter): the symbols and conventions the slides use, one
  string each, e.g. `"$\\hat\\beta_1$: least-squares slope"`. Lectures and exams then
  write the course's notation, not another textbook's.
- **`out_of_scope`** (on the chapter): topics the slides explicitly put outside the
  syllabus, with a marker such as "out of syllabus", "not examinable" or "if time
  allows", one short phrase each. A topic merely absent from the
  slides is not out of scope: only an explicit marker counts. Set `out_of_scope: true`
  on a pattern whose skill falls under such a marker.
- **`slides` patterns:** a skill the slides teach with a worked example or an algorithm
  that no past paper asks. Same fields as the other patterns, plus `source: "slides"`
  and no `occurrences`; `examples` paraphrase the slides' worked examples and `refs`
  give their pages. A definition alone is not a pattern: only something a student could
  be asked to do. When a new paper asks a `slides` pattern, it becomes an exam pattern
  with the same id: `source: "exams"` and its occurrences.
- **`in_slides: false`** on an exam pattern when no slide teaches its content: the
  papers ask it, this year's slides do not show it. Keep the pattern and its
  occurrences; they are real.
- **Slide refs on exam patterns:** add `"<doc-id> p. N"` to the `refs` of every exam
  pattern a slide teaches, so a student can go from a past question to the slide.

**h. TD sheets.** Only when the manifest has `td` docs. Read each sheet
(`sources/docs/<id>.txt`) with its `td_correction` when it has one, and list its exercises
**as the sheet numbers them** (`1`, `2`, `4b` when 4a and 4b practise different skills).
For each one decide which skill it practises, then:

- **An existing pattern covers it** (an exam pattern, or a `slides` one): add
  `"<sheet id>#<exercise number>"` to that pattern's `td_refs`, e.g. `"td03#2"`. Always the
  sheet's id (not its correction's), the number only, no word "Exercice", no space.
- **No pattern covers it** (no paper asks it, no slide shows it as an example) and it is
  something a student could be asked to do: a new pattern with `source: "td"`, at least one
  `td_ref`, no `occurrences`; `examples` paraphrase the exercise, `refs` give the sheet.
  Never a pattern for a reminder or a definition alone.
- One exercise may practise several skills: its ref goes on each pattern. A `td` pattern
  that a new paper asks becomes an exam pattern (same id, `source: "exams"`, its
  occurrences, its `td_refs` kept).
- Add the sheet and its correction to the `doc_ids` of their chapter (6d).

A TD never counts in a frequency (`k/n`) and its exercises are not items of the inventory.
Keep the pitfalls the correction stresses on the patterns they belong to.

### 7. Validate until clean

```bash
forge course check <course>
```

It checks the format headers, unknown doc ids, kinds, undefined chapters, duplicate or
non-kebab ids, corrections with no occurrence, missing `exam_kind`, and `slides`
patterns that list occurrences, a `td` pattern with no `td_ref` or with occurrences, and a
`td_ref` that does not read `<doc id>#<number>` with a `td` or `td_correction` doc. Fix and
re-run until it prints `course OK` and exits 0.

### 8. Render and read the blueprint

```bash
forge blueprint md <course>
```

Read `blueprint.md`. Each chapter lists its patterns, most frequent in finals first, then,
when the slides gave any, "Notation", "Taught, never asked" (the `slides` patterns) and
"Out of scope"; a pattern no slide teaches is tagged "not in this year's slides", a pattern
a sheet practises ends with `TD: n` (its number of sheet exercises) and a `td` pattern is
listed with the `slides` ones, tagged `td`. Sanity
check: the patterns at the top of each chapter should be the ones a student of this
course would call "always asked". If a skill you saw in every paper shows as 1/n, its
items are split across several patterns: merge them and re-run steps 6f-8.

### 9. Report

Tell the user: the documents found (papers per kind and year, chapters, slide decks,
labs, refcard), the slides transcribed and any `% slide error`, the formats written, the
number of patterns and occurrences, the themes with their frequencies, the ten most
frequent patterns, any chapter added for an uncovered topic, any header misprint you
corrected, the `slides` patterns, `in_slides: false` patterns and out-of-scope topics
per chapter, the TD sheets (and which have a correction), how many exercises map to an
existing pattern and the `td` patterns created, the exercises left unmapped and why, and
on a re-run what changed against `blueprint.prev.json`, with the files read, left alone
and removed.

### 10. Record the inputs

Only with `--lectures`, `--exams` or `--td`, as the very last step, once `course OK`
and the report are done: record the folders so the next run reads only what changes.

```bash
forge sources record --course <course> --lectures=<dir> --exams=<dir> --td=<dir>
```

Give exactly the options you were given, as in step 0b. It writes
`<course>/sources/inputs.json`; a run that stopped before this step leaves the old record,
and the next run starts again from it.

## Common mistakes

| Mistake | Fix |
|---|---|
| Boundaries taken from `index.md` alone | Open the pages around every boundary; subject and correction title pages look identical |
| An exam split at its exercise headings | A document starts at a title page only |
| Occurrences pointing at subject docs | Occurrences and theme occurrences cite `exam_correction` ids only |
| One pattern per item | Merge by skill; check the top of `blueprint.md` |
| Items silently missing | Inventory + `forge blueprint inventory --course` in 6f |
| `year_label: "Année 2024-2025"` | Replace the year with `{year}` |
| `pdf: notes.pdf` resolved from the wrong directory | Paths are relative to the course dir: `../notes.pdf` |
| Format guessed ("finals are 3 h") | Read it off the most recent paper |
| Refcard split into two docs | One `refcard` doc, all its pages |
| Lab variant read off the file name | Count non-empty code cells: "expected" files can be statements |
| Theme points from a paper on another scale used as printed | Rescale to the format's total |
| Old blueprint overwritten on a re-run | Step 0 first |
| A deck cut into one doc per section | One `slides` doc per deck, the whole file |
| A transcribed equation trusted as read | Re-derive every line; re-read at `-r 200` where one does not follow |
| An exam pattern made `source: "slides"` because this year's slides skip it | It stays an exam pattern, with `in_slides: false` |
| A topic missing from the slides listed as out of scope | Only explicit markers ("out of syllabus", "if time allows") |
| A teacher's name in a ref or a transcript | Cite the deck id and page |
| A TD exercise counted as a past-paper item | TD exercises are `td_refs` and `source: "td"` patterns, never occurrences or inventory rows |
| `td_refs: ["td03#Exercice 2"]` | `"td03#2"`: the doc id, `#`, the number as printed, no space |
| Every file read again on a re-run with folders | `forge sources scan`: read `new` and `changed` only, keep the ids of the rest |
| `forge sources record` before the checks are clean | It is the last step: a failed run keeps the old record |
