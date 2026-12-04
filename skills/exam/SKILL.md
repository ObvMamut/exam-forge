---
name: exam
description: Use when the user wants a new exam paper generated from an exam-forge course pack - a final, midterm, practice or mock exam in the style of the past papers (annales), with its correction (corrigé), at a difficulty from 1 to 10 or with a given seed - or invokes /exam.
---

# Generate an exam

## Overview

`/exam` writes a new exam paper and its correction in the style of a course's past
papers: `sujet.pdf` (the blank paper), `corrige.pdf` (a solution box and a marking scheme
under every item) and `indices.pdf` (one hint per item). The `forge` CLI does the exact
parts: it runs your code, recomputes and cross-checks every answer, has a fresh Claude sit
the blank paper without the correction, and typesets. You do the judgment: the structure,
a fresh context, the questions, the checks that prove each answer, and what to make of
every answer the sitter got wrong.

**A wrong correction is the worst possible outcome**, worse than no exam: students learn
from it. Each hard rule below blocks one way of getting there: a number computed by hand,
a check that compares the solution with itself, a printed value that is not the value
the code computed, a claim about a figure that nothing tested.

**Arguments:** `<kind> [-d 1..10] [--seed N] [--course <dir>] [--no-sit] [--chapters 1,2]
[--sources exams,slides,td] [--instructions "..."]`

- `kind`: a key of `formats` in `course.yaml` (e.g. `final`, `midterm`). Required.
- `-d`: difficulty, 1 to 10, default `5` (5 = like the real papers). Papers made before the
  ten levels have `difficulty` 1 to 5 and no `scale`: they stay on that scale.
- `--seed`: the data seed, default random (step 4).
- `--course`: the course pack, default `course/`. Pass it on to `forge index build`,
  `forge exam brief`, every `forge search`, `forge exam selfcheck`, `forge exam sit` and
  every `forge verify` and `forge render` (`--course <dir>`).
- `--no-sit`: skip the sit (step 9). The report says it was skipped.
- `--chapters 1,2`: only these chapters of the blueprint. Absent or empty: all of them.
- `--sources exams,slides,td`: only the patterns from these sources (`exams`: asked by the
  past papers; `slides`: taught this year, never asked; `td`: the patterns practised in the
  TD sheets, asked by a paper or not). Absent or empty: all of them. A source with no
  pattern in the blueprint simply gives nothing.
- `--instructions "..."`: free text from the user, in quotes: what to stress, avoid or add
  ("more code", "no figure in exercise 2"). Follow each instruction unless it breaks a hard
  rule below (an unverified number, a pattern marked `out_of_scope`, personal data, a
  wording copied from a past paper, a structure that is not the kind's); then do not follow
  it, and say why in the report (step 11).

With a chapter or source argument the exam is **scoped**: step 5 writes the three values
under `scope:` in `spec.yaml`, and `forge verify` and `forge exam selfcheck --course` refuse
an item whose pattern is outside it.

**Headless runs** (`forge run exam final -d 5`) allow only `forge` and `pdftoppm`
commands plus the Read, Write, Edit, Glob and Grep tools, and deny `forge run`.
Everything below uses only those: the Write tool creates directories, Glob lists files.

```
<course>/                        # the course pack, written by /ingest: read only
  course.yaml  blueprint.json  blueprint.md  refcard.pdf
  sources/manifest.yaml  sources/docs/<id>.txt
  index/                         # the search index: forge index build (step 2)
exams/                           # in the current directory
  history.json                   # forge history reserve, then forge history add
  <YYYY-MM-DD>_<kind>_d<N>[_k]/
    exam.py  spec.yaml  sit.notes                    # you write these
    figures/  verify.log  verify.state               # forge writes these
    sit.json  sit.log  sit.reply.txt                 # the last sit
    sit-<k>.json  sit-<k>.log  sit-<k>.reply.txt     # every sit, k = 1, 2...
    build/  sujet.pdf  corrige.pdf  indices.pdf
```

## Hard rules

1. **Every number comes out of `build()`.** Print data-derived floats with
   `<< v.x | num(d) >>`, integers with `<< v.k | int >>`, strings with `<< v.s | tex >>`.
   Never type a computed number into the text: not a mean, not a count, not a sample size,
   not a table cell.
2. **Every printed value is cross-checked by an independent route** (5d). A Question that
   prints a value is `numeric: true`, and every value it prints is the target of one of
   its checks.
3. **Every Code item is tested on the exam data and on a hand-made edge case**, through the
   item's own function. `expect` never reuses the solution, never reads the value under
   check, and is never the same expression as `expr`.
4. **`SEED` in `exam.py` equals `seed` in `spec.yaml`**, and all randomness in `build()`
   comes from `np.random.default_rng(SEED)`. Another function of `exam.py` that draws is
   passed a generator (`rng`) or a seed, or seeds itself (5a). selfcheck checks this
   statically; `forge render`, which runs `build()` again and refuses other values than
   verify's, is the backstop for any draw it cannot see.
5. **No exam leaves unverified.** Render only after `forge verify` prints `OK` with no
   warning left, except one for a constant the statement itself sets (5c). Any edit
   afterwards means verify again: `forge exam sit`, `forge render` and `forge history add`
   refuse a failing or stale `verify.log`. There is no way around the gate: render also
   needs the `verify.state` that only an OK verify writes, so never write either file
   yourself.
6. **Write only inside the new exam directory**, plus `exams/history.json` through
   `forge history reserve`, `forge history cancel` and `forge history add`. Never modify
   the course pack: its search index (`<course>/index/`) is the one exception, and only
   `forge index build` writes it.
7. **Never quote personal data** (names, student numbers, e-mails) from lab docs: student
   notebooks contain some. A past paper gives the pattern, never the wording, the names
   or the data: no context, dataset, question wording or function name of a past paper
   or of a recent exam (3f). Same skills, new material.
8. **All exam text is in `course.yaml` `language`** (the list's first line, 2.2): titles,
   prompts, solutions, refs, traps, captions, figure axis labels, and the Python names the
   statement introduces.

## Procedure

### 1. Read the history

```bash
forge history recent -n 5
```

A JSON list, newest first (`[]` on the first run): `dir` (relative to `exams/`), `kind`,
`difficulty` and `scale` (5 or 10: an entry without `scale` is on 5), `chapters`, `sources` and
`instructions` (the scope the exam was made under; empty: the whole course), `seed`, `context_summary`,
`patterns` (one pattern id per item),
`functions` (the Code items' function names), `sat`, and `planned: true` for an exam
another run is writing right now (step 4 reserves it; stderr also says `planned: <dir>`).
A plan older than 24 hours was abandoned: it is left out, with a line on stderr saying
so. For the **3 most recent** entries, also read `exams/<dir>/spec.yaml` when it exists
(a planned exam may have none yet). Their contexts, patterns, function names and
question wordings are off limits (step 3f).

### 2. Read the course pack

Read the pack through `forge`, never whole: not `course.yaml`, `blueprint.md`,
`blueprint.json` or the manifest, and no slide deck, TD sheet or lab in full. In order: the
brief's list, to plan; then, for the patterns the plan chose and only those, their details;
then a search per item for how it was taught. Each gives what the next decision needs, for
a fraction of the tokens.

1. **The search index**, first:

   ```bash
   forge index build --course <course>
   ```

   It prints `up to date` (nothing written) or rebuilds `<course>/index/` in a few seconds,
   the one part of the pack you may write (hard rule 6). Whenever `forge search` says
   `index missing or stale: run forge index build`, run this again, then the search.
2. **The list**, what the plan (step 3) is made from:

   ```bash
   forge exam brief <kind> --course <course> -d <N> [--chapters <1,2>] [--sources <exams,slides,td>]
   ```

   It prints, in this order:
   - `course <code> (<name>), language <language>`: the `course` of `spec.yaml`, and the
     language of every word of the exam (hard rule 8);
   - `difficulty N/10: <the course's definition of level N>`: the definition to apply in 3e.
     When `course.yaml` still holds the old 5-level map, the line gives the old level that
     stands for N (and, for 9 and 10, what goes beyond it); say so in the report, and that
     `forge course check` warns about the old map;
   - the real papers of this kind: the format (exercises, total points, duration), each
     paper's structure (items, points, Question/Code split and chapters per exercise), the
     **code share** to match with its accepted range, the items per paper;
   - the scope (`scope: chapters 1, 2; sources: exams, slides`, or `scope: the whole
     course`), then the themes with their frequency `k/n` (papers of this kind with it /
     papers of this kind), points range and chapters, then the titles of the chapters in
     scope (the `--chapters`, else the chapters of the kind's themes);
   - the **candidate patterns**, one line each: those of the chapters in scope and of the
     `--sources`, `out_of_scope` ones left out. A line gives the chapter, id, kind and title;
     the frequency per kind of paper, this kind first (`final 2/3, midterm 1/4`: papers with
     it / papers of the kind; `no paper` when no paper of a known kind has it), or `slides`
     or `td` for a pattern no paper asks; its items and mean points; `TD: n` when n sheet
     exercises practise it; `not in this year's slides` when no slide teaches it
     (`in_slides: false`); `used: <dir>` when one of the last 3 exams of
     `exams/history.json` uses it (`(planned)` for an exam being written);
   - `capacity: 4 candidate patterns (1 code) fill at most 8 items (2 Code); a final needs at
     least 6 items (2 Code)`: what the candidates can fill (one pattern fills at most two
     items, 3c) against the kind's fewest items (the real papers' mean - 2, 3a) and Code
     items (the code share's lower bound, 3d);
   - the docs to read: the latest paper of this kind (subject and correction), the reference
     card, the labs by `meta.variant`.

   When the candidates cannot fill the paper, the list ends with `error: scope too thin for
   a <kind>: ...` and exits 1: **stop here, before reserving** (nothing is written), and
   report that line, the scope and what the list holds. Never stretch a pattern past two
   items or bring in one outside the scope to make up for it.

   With `--chapters` or `--sources` (a scoped exam), the structure section and the code
   share are those of the kind, unchanged; the themes are only those that share a chapter
   with the scope, and the patterns those of the scoped chapters and sources **from the
   papers of every kind**, plus the `slides` and `td` patterns of those chapters. The source
   `td` takes every pattern the sheets practise: the `td` ones and the paper patterns with a
   `TD: n`. An unknown chapter or source is an error: stop and tell the user, nothing is
   written.
3. **The details of the plan's patterns.** Once the plan has chosen its patterns (step 3),
   read their details, every pattern of the plan in one call, with the scope options of the
   list:

   ```bash
   forge exam brief <kind> --course <course> --patterns <id>,<id>,... [--chapters <1,2>] [--sources <exams,slides,td>]
   ```

   For each pattern: its `description` (what a full answer contains), its first three
   `pitfalls`, its `refs` and its sheet exercises (`TD: td-03#2`: sheet `td-03`, exercise
   2). Then each of their chapters once: its `notation` (the symbols the slides use) and its
   `out of scope` list (topics the slides put outside the syllabus, then the patterns marked
   `out_of_scope`). An unknown id, a pattern marked `out_of_scope` or one outside the scope
   is an error: fix the plan, never plan around it. When the plan changes later, read the
   details of each new pattern the same way.
4. **How each item was taught**, before writing (step 5): search the slides and the TD
   sheets for each item, with the pattern's title or its topic, in the item's chapter:

   ```bash
   forge search "<pattern title or topic>" --course <course> --chapters <the item's chapter> --kinds slides,td -k 4
   ```

   Each hit is a line `== <doc> <loc> (<kind>, ch. N) score S`, then its text: a slide page
   (`p. 12`, transcripts included) or one exercise or item of a sheet. The slides are this
   year's teaching: its notation, its worked examples, what it leaves out. The papers show
   how a skill is asked; the slides show how it was taught. A `td` hit (`td_correction`:
   the sheet's solutions) is an exercise students trained on: keep each item at least as
   hard as the sheet's exercise on the same skill. A sheet's exercise is practice: never
   copy its wording or its numbers into the paper. When nothing relevant comes, search again
   with other words (the details' `TD:` exercises name the sheet and the exercise to look
   for); a pack with no slides and no sheets says `no match` every time: search its course
   notes, `--kinds chapter`. The output stops at 6000 characters (`--max-chars`): ask for
   fewer hits rather than reading a doc whole.
5. **The style example**: the latest paper of this kind, which the list names. Read
   **both** `sources/docs/<id>.txt`, its `exam_subject` and its `exam_correction`, in full:
   the one past paper you read whole. Note how an exercise opens (objective, reminders, data
   description), how prompts are worded and how long they are, how figures and data tables
   are introduced, how solutions are written.
6. **Code style**: the code in that paper's correction first; then, for each Code item, the
   labs:

   ```bash
   forge search "def <topic>" --course <course> --kinds lab -k 3
   ```

   Take the code style from the hits of labs whose variant (the list's labs line) is
   `solution` or `student`. A `statement` lab is an exercise statement: it shows how tasks
   are worded, not how code is written. The code in the real corrections comes first, the
   labs second.
7. **The reference card**, when the list names one: read its `sources/docs/<id>.txt`.
   Students have it during the exam, so questions may rely on it. `forge render` appends
   `<course>/refcard.pdf` to the paper and the correction: never write a card.

### 3. Plan

Write the plan in your reply before any code: one row per item with exercise, label,
points, kind, pattern id, its `k/n` (`slides` or `td` for a pattern no paper asks), the content in one
line, and the difficulty device. Then check it against a-g.

**Scope.** With a scope, the structure (exercises, points, duration, item count, code
share) still comes from the kind (a-d below), while the themes and the patterns come only
from the scoped chapters and sources: draw them from the papers of **every** kind and from
the slides and TD patterns that the list gives, weighting each by its
frequency in the kind being made (a pattern only a midterm asks is a rare draw for a final,
not an excluded one). When the scoped themes are fewer than the kind's exercises, build one
exercise per scoped chapter group (a group of neighbouring chapters), drawing its items
from the patterns of those chapters, so the exercise count stays the kind's. Never an item
from a chapter or source outside the scope: selfcheck refuses it. Read `--instructions` now
and let each shape the plan; list how in the plan.

**a. Structure.** Exactly `formats.<kind>.exercises` exercises, summing to `total_points`.
Item count within ±2 of the real papers' mean, points per item as in the real papers (if
every real item is worth 1 point, every item is worth 1 point), exercise order as in the
real papers.

**b. Themes.** One theme per exercise, drawn in proportion to `k/n` from the themes
the list gives: a theme found in every paper (`n/n`) is always there. Its
points stay within its `points_range`. The list's structure section maps
themes to exercises through their chapters.

**c. Patterns.** An exercise's candidates are the patterns of its theme's chapters that
occur in papers of this kind, weighted by `k/n`. Every `n/n` pattern of the theme is
asked: these skills define the paper. Fill the other items by weighted draw, not by
preference: a `1/3` pattern shows up about one exam in three. One pattern fills at most
two items. A `code` pattern is a Code item, a `question` pattern a Question item.

- **Slides patterns.** When the theme's chapters have `slides` patterns (`source:
  "slides"`, which the list marks `slides` in place of a frequency), each
  exercise takes one item from them at levels 1-5 and two at levels 6-10, in place of
  weighted-draw items (the item count does not change): the papers lag behind the
  teaching, and students are examined on this year's course.
- **TD patterns** (`source: "td"`: practised on an exercise sheet, never asked by a paper
  or taught by a slide as an example) count with the slides patterns: they share that
  quota (one item at levels 1-5, two at levels 6-10, slides and TD patterns together). The `TD: n` that
  the list prints for a pattern says n sheet exercises practise it: a skill
  with a TD is one students have trained, which is a reason to prefer it among equals,
  never a reason to drop a frequent one.
- **`in_slides: false` patterns** (marked `not in this year's slides`: the papers ask
  them, this year's slides do not teach them) stay out of the paper but for one sub-part of one exercise at most: students may
  never have seen them.
- **Never** an `out_of_scope` pattern, and nothing on a topic in a chapter's
  `out_of_scope` list: the course no longer teaches it. selfcheck (with `--course`) and
  verify refuse such a pattern; the topics are yours to keep out.

**d. Question/Code mix.** The code share (Code items / all items) lies in the range
the list prints (the real mean ±25%). Rebalance by swapping patterns.

**e. Difficulty.** The list's `difficulty N/10:` line is the definition of level
`N`, in the course's own words (`course.yaml` `difficulty.<N>`); the table makes it concrete.
Structure, item count, points and the Question/Code mix never change with the level. Only
the questions do. 5 is the level of the real papers; 1 to 4 are easier, 6 to 10 harder.

| | Level 1 | Level 5 | Level 8 |
|---|---|---|---|
| Wording | "Show that X = *result*" (fr: « Montrer que »): the result is in the prompt | the real papers' own mix | "Compute / Determine X" (fr: « Calculer », « Déterminer »): no result in the prompt |
| Scaffolding | a multi-step result stays one item: its prompt splits it into steps (a), (b)... each giving its intermediate result; the intro recalls the formulas needed | as the real papers | one question per derivation; no reminder beyond the real papers', no hint |
| Code | the prompt gives the signature, the return value and a skeleton (`def error_rate(predict, X, y):` returns a float); body of 1-3 lines with one NumPy call | as the real papers | only the behaviour is given; the body needs a loop or reuses earlier functions; the prompt names an edge case (empty class, ties at the threshold, `p = 0`) |
| Numbers | intermediate quantities are given | as the real papers | the student derives them from the data or a table |
| Extra | | | one item from an adjacent chapter (next to the theme's chapters, or a frequent pattern of another exam kind), in the same context; with a scope, from a scoped chapter and source only |

Levels 2 to 4 and 6 to 7 sit in between, as the definition words them. Level 9 goes past 8:
no guidance at all (derivations and code without signatures) and one question mixing two
of the tested chapters. Level 10 is a challenge: longer chained problems, a short proof
not done in class, edge-case code. A level-1 and a level-10 exam of the same kind have the
same skeleton and differ in every prompt: level 1 never adds items, its steps live inside
the prompt of the item they belong to.

**f. No repetition**, against the last 3 history entries and every real paper:
- the context: never the same domain or dataset, not just new numbers;
- function names, variable names, question wordings: never the same;
- patterns: `n/n` patterns stay, from a new angle (another data shape, another function,
  another question on the same skill). Any other pattern used in the last 3 exams
  (`used:` in the list, planned exams included) is replaced by an unused
  candidate of similar frequency when there is one.

**g. Context.** One fresh, plausible real-world context per exercise: a domain, units,
realistic magnitudes and sample sizes, synthetic data generated in `build()`. An exercise
whose real counterparts are theoretical (a probability model, an estimator) still gets a
light context saying what the variable measures. A data exercise shows a figure as the
real papers do: boxplots of each variable by class, a scatter plot with one marker per
class, a histogram. `context_summary` is one line naming each exercise's context and
figure.

With the plan checked, read the details of its patterns (2.3), then run the searches of 2.4
and 2.6 for its items. When a detail or a hit shows that an item cannot be asked as planned
(a topic its chapter puts out of scope, another notation, a method the slides never show),
change the plan now, against a-g again.

### 4. Create the exam directory

Today's date is in your context (Claude Code states it); use it, never guess. Unless
`--seed` was given, choose the seed: any integer from 1 to 999999 that no entry of
`forge history recent -n 1000` uses.

The directory is `exams/<YYYY-MM-DD>_<kind>_d<N>/`. If it exists (Glob), append `_2`,
`_3`... (`exams/2026-12-02_final_d5_2/`). Then reserve it, right away:

```bash
forge history reserve <exam_dir> --kind <kind> -d <N> --scale 10 --seed <seed> \
  --patterns <id of item 1> <id of item 2> ... --functions <each Code item's function> \
  --context "<one line: each exercise's context>" [--chapters <1,2>] [--sources <exams,td>]
```

It creates the directory and records a `planned` entry in `exams/history.json`, so that
exams written at the same time (a batch run in parallel) see each other's choices;
`forge history add` replaces it at the end. It refuses a directory that exists (another
run took it): reserve the next suffix. It prints what the plan shares with the last 3
other entries (`patterns also in ...`, `functions also in ...`, `seed also in ...`):
replace each such pattern that is not `n/n` by another candidate (3c), rename each such
function, choose another seed, then reserve again with the new plan. If the run stops
before the exam is written, `forge history cancel <exam_dir>` removes the plan (and the
directory while it is empty).

### 5. Write exam.py and spec.yaml

Start from the shape of the worked example (see Example at the end).

#### 5a. exam.py

- `SEED = <seed>` at module level, equal to `seed` in `spec.yaml`.
- `build(out: Path) -> dict` generates the data, writes the figures and returns the values
  `v`. Draw everything from one `rng = np.random.default_rng(SEED)`. No `np.random.seed`,
  no `np.random.rand`, no `random` module, no clock, no `uuid`, no files, and never
  iterate a set (`for x in set(...)`, `list({...})`): its order changes from run to run.
  `forge verify` and `forge render` each call `build()`, and render refuses values that
  differ from the ones verify checked.
- **Other functions that draw.** A helper of `exam.py` takes the generator as a parameter
  (`def simulate(n, rng)`, called from `build()` with its `rng`) or seeds itself
  (`np.random.default_rng(7)` inside). A function named like a Code item's function is
  its reference version (5a, last points): it may draw with `np.random` like the
  student's code, but `build()` never calls it unseeded. selfcheck refuses any other
  `np.random` call.
- Installed: NumPy, pandas, matplotlib and the standard library. No SciPy, no
  scikit-learn: fit with NumPy (`np.polyfit` or the normal equations, a few Newton steps
  for a logistic regression, `np.argmax` on a fine grid for a maximum likelihood).
- **Data that makes each question work.** Classes that overlap a little but stay mostly
  separable, ties exactly at a threshold when a `>`/`>=` trap is tested, comparisons whose
  answer does not hinge on the third decimal.
- **The student computes from what is printed.** Givens are rounded in `build()` to the
  precision the statement prints, and everything after them is computed from the rounded
  value: a coefficient printed with 2 decimals is `b = round(float(b_hat), 2)`, and the
  probability asked next uses `b`. The same holds for every intermediate result a
  solution prints and then reuses: a step that starts from a printed value must give the
  next printed value from it. Either compute the next step from the rounded value in
  `build()`, or write the step from exact quantities (counts, integer sums, fractions):
  the variance from Σx² − (Σx)²/n with the printed integers, not from a rounded mean.
  Check the chain (5d): `expr: 'round(sd, 2)'`,
  `expect: 'round(round(var, 2) ** 0.5, 2)'`.
- **Figures** go to `Path(out) / "figures" / "fig<k>.pdf"`, rewritten by every call
  (verify rejects a figure the build did not write). PDF, or PNG or JPEG if you must: the
  sit shows the solver a PDF figure as a PNG and a PNG or JPEG as it is; any other
  format would reach it unreadable. Sober style that survives
  black-and-white printing: black and grey, one marker shape per class (`"o"`, `"s"`,
  `"^"`), axis labels with units in the exam's language, a legend when there are classes,
  `figsize=(6, 3)` for one panel or `(9, 3)` for a row of small panels,
  `fig.tight_layout()`, `plt.close(fig)`.
- **Returned values** are named as the statement and the checks name them: data the
  statement calls `X_train` is returned as `"X_train"`. Scalars as `float(...)` or
  `int(...)`. Never the names `np`, `pd`, `plt`, `v`. Every value must survive
  `copy.deepcopy`: no open files, no generators.
- **Each Code item runs alone**: it sees the build values, `np`, `pd` and `plt`, not the
  functions of earlier Code items. When an item calls an earlier item's function (an error
  rate using the previous item's classifier), `build()` also returns a reference version
  of that function under the same name. Never use it in an `expect`.
- `build()` finishes well under 120 s.

#### 5b. spec.yaml

Unknown keys are errors: `numeric`, `answer`, `answers` and `answer_unit` exist on
Questions only, `code`, `data_checks` and `values` on Code items only, and
`keep_with_next` on text and figure items only.

| key | content |
|---|---|
| `course`, `kind`, `difficulty`, `scale`, `seed` | the course code from `course.yaml` (the list's first line), the exam kind, the level (1 to 10), `scale: 10` (always, in a new spec: without it the spec is read on the old 1-5 scale), `SEED` |
| `scope` | only for a scoped exam: `chapters: [1, 2]`, `sources: [exams, slides]`, `instructions: "..."` (each optional, an empty list means no restriction; leave the whole key out when none of the three arguments was given) |
| `context_summary` | one line: each exercise's context and figure (the history keeps it) |
| `exercises[]` | `title`, `points` (= the sum of its items), `intro`, `body` |
| body `text` | `body`, `keep_with_next` |
| body `figure` | `path` (`figures/fig<k>.pdf`), `caption`, `width` (fraction of the text width, default 0.9), `keep_with_next` |
| body `question` | `points`, `pattern`, `prompt`, `solution`, `numeric`, `checks`, `ref`, `trap`, `space`, `marking`, `hint`, and when `numeric`: `answer`, or `answers` for several values, and `answer_unit` for a proportion (5e) |
| body `code` | `points`, `pattern`, `prompt`, `solution`, `code`, `checks` (at least one), `ref`, `trap`, `space`, `marking`, `hint`, `data_checks`, `values` (5d) |

Where each part prints (the paper and the correction unless stated):

- **Header**: course line, year, title, duration, page count and rules come from
  `course.yaml`. Nothing to write. The page count is the sujet's, the reference card's
  pages included.
- **Exercise heading**: "*Exercise n*: *title* ... *points*", numbered automatically.
- **`intro`, `text` bodies**: in place, as written.
- **Figure**: centred, `width` times the text width, caption in italics below, never
  split from it by a page break. Figures are not numbered: start the caption with
  "Figure *k* -- " (in the exam language) so that prompts can refer to it.
- **`keep_with_next: true`** on a text or a figure: no page break between it and the next
  item (the whole run is kept on one page when it fits). Set it on a table or a figure
  that the next question reads, and on a run-in sub-heading. In the correction the run
  is kept with the next item's solution box too: all of it when the box is short, its
  first lines otherwise. On an exercise's last block it does nothing (selfcheck warns): an
  exercise never holds on to the next one.
- **Item head**: `Question n.m (k pt.) :` or `Code n.m (k pt.) :`, numbered from the order
  of the body, words from `course.yaml` `labels`. Never write the label yourself.
- **`prompt`**: right after the head.
- **`space`**, paper only: blank answer space after the prompt, `S` = 3 cm, `M` = 6 cm,
  `L` = 10 cm, sized to the expected answer (`L` for a derivation, `S` for one number).
- **Correction only**, in a box under the prompt: "Solution : *solution*", then `code` as a
  verbatim listing, then the marking scheme ("Barème :", one line per mark, its points
  on the right), then "Reference : *ref*" in italics, then "⚠ *trap*". The correction
  lays itself out: a prompt and a box under a third of a page stay on one page; a longer
  box breaks with three lines or more of it on each side (a display, a table or a listing
  counts by its height), never between the prompt and the box, and the marking, the
  reference and the trap stay with the solution's last lines.
- **Hints sheet only** (`indices.pdf`): the paper's header, then each item's head and its
  `hint`, under the exercise headings.
- `code` is printed **verbatim, never templated** (no `<< >>` inside) and is also the
  reference solution that verify executes.
- `pattern`, `numeric`, `checks`, `data_checks`, `values`, `answer`, `answers`,
  `answer_unit` and `keep_with_next` are never printed. The reference card is appended to
  the paper and the correction.

#### 5c. Text: LaTeX, YAML and templates

- **Every text field is LaTeX**: `$...$` and `\[...\]` for maths, `\texttt{share\_late}`
  for code names (escape `_` as `\_`, `%` as `\%`, `&` as `\&`, `#` as `\#`), `itemize`,
  `tabular`, `\textbf{...}` for a run-in sub-heading.
- **YAML**: prose in folded blocks `>-` (lines join with spaces, a blank line starts a
  paragraph), every line of a block at the same indentation (a deeper-indented line keeps
  its line break). `|-` for text with line structure (a table), `|` for `code`. Write
  `expr` and `expect` as single-quoted strings (`'...'`) with double quotes inside the
  Python. Never put LaTeX in a double-quoted YAML string: `"\t"` and `"\b"` are escapes.
- **Colons.** A one-line value holding " : " (French puts a space before the colon:
  `ref: Fiche 2 : éq. (4)`, `for: la valeur : 21`, `hint: Indice : ...`) is read by YAML as
  a new key. Quote every `ref`, `hint`, `for`, `trap`, `caption` and other one-line text
  that holds a colon (`'Fiche 2 : éq. (4)'`, each `'` inside doubled), or write it as a
  folded block `>-`. The loader names the key and its line: "quote this value".
- **Templates** (Jinja with `<< >>`, `<% %>`, `<# #>`): `v` holds the build values.
  - `<< v.x | num(2) >>` fixed decimals, `<< v.k | int >>`, `<< v.s | tex >>` for a string.
    A raw string containing `_ % & #` is an error, so every string goes through `tex`.
    `int` refuses a value with a fractional part (`0.4`): print it with `num(d)`.
  - Every `<< >>` ends with `num(d)`, `int` or `tex`. Expressions are fine:
    `<< (100 * v.p) | num(1) >>\,\%`, `<< (v.n - 1) | int >>`.
  - Never type a number inside `<< >>` (`<< 21.63 | num(2) >>`, `<< 37 | int >>`,
    `v.p > 0.5`): selfcheck refuses it. Only a filter's argument (`num(2)`), an index
    (`v.x[0]`) and an integer combined with a value (`v.n - 1`) are allowed.
  - A table from data: `<% for r in v.rows %><< r.name | tex >> & << r.x | num(1) >> \\ <% endfor %>`
    with `rows` a list of dicts (`df.iloc[...].to_dict("records")`).
  - An undefined name is an error.
- **Numbers typed by hand**: `forge verify` warns about every `d.d` or `d,d` in a prompt,
  solution, hint or marking line outside `<< >>` and `<# #>` (`<% %>` included), and about
  every integer of two digits or more outside templates, indices and TeX dimensions
  (`selfcheck:` warnings, also printed by `forge exam selfcheck`). An item number reads as
  a decimal: write "the previous question", not "question 1.2". Treat a warning as an
  error. The one exception is a constant the statement itself sets (a 95 % level, a 0.5
  threshold, a quantile 1.96, a year); even then, prefer returning it from `build()` and
  printing it, so the text and the checks share one value. Write integer lists with a
  space after each comma (`\{1, 2, 3\}`): `1,2` reads as a decimal.
- **Decimals shown**: as many as the real corrections show (2 or 3 significant digits).
  `num` rounds the binary value half-to-even (7.25 prints as 7.2 with `num(1)`): print one
  more decimal when a value ends in 5.

#### 5d. Checks

How `forge verify` runs them:

- `expr` and `expect` are Python **expressions**: no statements, no `=`, no `def`. To
  sequence, use a tuple: `(np.random.seed(1), simulate(10))[1]`.
- The namespace holds every build value by its bare name, plus `np`, `pd`, `plt` and `v`.
  In a check `v` is a dict: write `x` (or `v["x"]`), never `v.x`.
- For a **Code** item, each check starts afresh: the `code` runs in a fresh copy of the
  namespace and `expr` is evaluated there; `expect` is evaluated in another fresh copy
  that never saw the code. So `expect` cannot use anything the code defines, and nothing
  carries over from one check to the next.
- Comparison: numbers within `rel` (default `1e-6`) and `abs` (default `1e-9`), like
  `math.isclose`; an int against an int exactly; a bool only matches a bool
  (`expect: 'True'`); strings exactly; arrays need the same shape; a pandas Series or
  DataFrame against another needs the same index (and columns), in the same order; lists
  and tuples elementwise; nan and infinities never match. Cast with `int(...)` when an
  answer may come back as a bool or an int. Avoid dicts of floats (compared with `==`).
  `rel` is at most 0.5; both tolerances are finite.
- Both sides are pickled before the comparison, so they must give plain data (numbers,
  strings, arrays, lists, dicts, pandas objects): never a generator, a dict view
  (`d.keys()`) or an instance of a class defined in `exam.py`.
- `timeout` per check, default 10 s.

The rules:

1. **A Question that prints a value** (`<< v.... >>` in its prompt or solution) is
   `numeric: true`.
2. **Coverage.** Every value an item prints (prompt, solution, `ref`, `trap`, `hint`,
   `marking`) is the *target* of one of its own checks: it stands alone on one side, as
   `x`, `v["x"]` or an element of a list (`[x, y]`). A value used as an input (`x * n`)
   or inside a comparison (`x > y`) is not checked by it. Every value printed by an
   exercise's title, intro, text items or captions is the target of some check of that
   exercise. Group them: `expr: '[n, n_pos]'`, `expect: '[len(y), int(y.sum())]'`.
   On a **Code** item, never pad a check of the function with printed values
   (`[f(x), late, limit]`): check them in its `data_checks` (plain checks of the build
   values, run by verify only, never with the solver's code: they cannot use what the
   code defines), or list in `values` a value whose check is elsewhere in the exam.
3. **Independence.** `expect` reaches the value by another route than `build()` and the
   solution: the definition against the shortcut formula, a loop against a vectorised
   expression, pandas against NumPy, a count against the mean of a mask, a closed form
   against a simulation, a value worked out by hand for a small input. Never the same
   line as `build()` or the solution's code, never the same expression as `expr`, and
   never reading the target of the other side: `mean_a` against `float(mean_a)`,
   `v["mean_a"]` or `(mean_a)` checks nothing.
4. **Code items.** Every check's `expr` calls the item's function, or reads a name its
   code defines (an import is not a definition). A code that defines a function needs at least one check on the exam data
   (`error_rate(predict, X_test, y_test)`; for a function of the statement's parameters,
   those parameters returned by `build()`: `simulate(g, n)`) and at least one on a
   hand-made input, written as literals only, whose answer you worked out by hand and
   which springs the pattern's trap (ties at the threshold, an empty class, one element,
   a negative value). A one-line code that only
   computes a name from the exam data needs at least two checks by different routes, with
   the edge case planted in the data (values exactly at the threshold).
5. **Conclusions are checked too.** An interpretive solution that concludes "B is more
   spread out", "the estimator is biased" or "x3 separates the classes best" has a check
   stating exactly that: `expr: 'iqr_b > iqr_a'`, `expect: 'True'`.
6. **Closed forms are checked numerically.** Every formula a prompt asks to show or a
   solution derives is evaluated at concrete values against a numerical route: an integral
   with `np.trapezoid` on a fine grid, a derivative by finite differences, a maximum by
   brute force on a grid, an expectation or variance by a seeded simulation. For a
   simulation, set `abs` to about 5 standard errors and make sure the trap's wrong answer
   falls outside it.
7. **Random code: control the draw.** The function the student writes takes the
   generator as a parameter: "write `simulate(n, rng)` ... draw with `rng`". A check
   passes it a seeded generator, `simulate(1000, np.random.default_rng(3))`, against the
   exact value (`abs` about 5 standard errors), plus a structural check (length, range);
   or a small stub whose draws are known, to test the logic exactly:
   `type("Low", (), {"integers": lambda self, lo, hi, size: np.full(size, lo)})()`.
   Write the stub in the check (or return it from `build()`), never in the item's `code`.
   The sit runs the solver's code through the same runner and the same checks, so its
   `simulate` gets the same generator. Without an `rng` parameter, seed inside the
   expression: `expr: '(np.random.seed(3), np.mean([estimate(1000) for _ in range(400)]))[1]'`,
   `expect: '2 / 3'`, `abs: 0.01`.

Recipes: a plotting function, `expr: '(draw(x, y), len(plt.gca().collections))[1]'`;
bar heights, `[p.get_height() for p in plt.gca().patches]`; an axis label,
`plt.gca().get_xlabel() != ""` against `'True'`.

#### 5e. The correction

- **`solution`** gives the steps, not just the result: the formula, the values put in
  (templated), the result with its unit, at the real corrections' precision. A "show that"
  gets the derivation (display maths `\[ ... \]` is fine). An interpretive question gets
  the expected answer and the justification a full-mark answer contains. A Code item gets
  one or two sentences on the method (the listing follows by itself), plus the accepted
  alternatives when the real corrections list some.
- **`ref`**: where the skill is taught, from the pattern's `refs`, in the course's own
  numbering: a sheet and equation (`Fiche n, éq. (k)`, `Sheet n, eq. (k)`) or a lab doc id.
  The most specific one. When the `refs` cite a slide (`<doc-id> p. N`), cite the slide:
  it is where this year's students learnt the skill.
- **`trap`**: one line, the pattern's most relevant `pitfall`, rephrased for this item and
  this context: what the student will be tempted to do wrong. Every item has one.
- **`marking`**: the marking scheme, one line per thing a marker would tick, split as the
  real corrections award points: `points` and `for`, what earns them ("the formula with
  $n - 1$", "the value, with its unit", "the conclusion, justified"). The points add up
  to the item's `points` (verify checks). When the real corrections give one point per
  item, one line. Every item has one.
- **`hint`**: one sentence for a student who is stuck. It points to where to start: a
  formula of the reference card, a definition, what an object is ("`t > limite` is an
  array of booleans"). It never states the expression or the step that the marking
  scheme rewards, nor a result or a value the item asks for. It prints on `indices.pdf`,
  templated like the prompt. Every item has one.
- **`answer`**, on every `numeric: true` Question: a Python expression written like a
  check's, over the build values (`'sd_a'`), giving the **last value the question asks
  the student to give**. verify evaluates it (a finite number, or an error); the sit
  scores the sitter's value against it (step 9).
  - **Several values asked** ("compute the mean and the standard deviation"): `answers`
    in place of `answer`, one entry per value, `label` as the prompt names it and `expr`:
    `answers: [{label: moyenne, expr: 'mean_a'}, {label: écart-type corrigé, expr: 'sd_a'}]`.
    The sit asks the solver for each value by its label and scores each one. Labels are
    compared without case, accents, spacing and sentence punctuation; any other sign
    counts (`T` and `T'`, `n-1` and `n+1` are two labels).
  - **A yes/no question**: `answer: 'int(iqr_b > iqr_a)'` (1 for yes, 0 for no); a choice
    among classes: the class number. A question asking for no value is not `numeric`.
  - **A proportion**: say in the prompt which form is expected ("as a proportion,
    e.g. 0.125", "in %"), and set `answer_unit`: `fraction` (the key gives 0.125, the
    default), `percent` (12.5) or `either`. The sit also accepts the other form, within
    2 % of the key: a percentage (12.5) for a `fraction` key, a fraction (0.125) for a
    `percent` key, both for `either`. Without `answer_unit`, only a key in [0, 1] of a
    question whose last sentence asks for a rate, a proportion or a percentage is read
    so (a number followed by « % », as in « au niveau 95 % », is a datum, not what is
    asked). verify warns by the same rule: such a question, a key in [0, 1] and no
    `answer_unit`. When the warning is wrong (the key is no proportion), set `answer_unit:
    fraction` to say so: the warning goes.

#### 5f. Style

- Item labels come out as `Question n.m (k pt.)` and `Code n.m (k pt.)`: write items in
  that spirit, one skill each, as long as the real ones.
- Write the course's notation: each chapter's `notation` in the details (2.3), the
  slides' own symbols (2.4), not another textbook's.
- Open each exercise like the style example: a short objective, reminders (more at
  low levels), the data with the names of its Python variables, the figure introduced in the
  text. Sub-parts within an exercise get a run-in heading in a text item, as the real
  papers do.
- Only item types the real papers use: open questions and code to write. No multiple
  choice.
- Code as in the real corrections and the labs: short functions, `np.`, `pd.` and `plt.`
  prefixes, loops where the papers loop, names in the exam's language, no type hints, no
  docstrings, no classes, 4-space indents. pandas is version 3 (copy-on-write): assign with
  `df.loc[mask, "col"] = ...`, since chained assignment silently does nothing.
- **Taught tools only.** A Code item's reference code, solution, hint and marking use
  the library functions the course material shows (slides, labs, corrections, reference
  card). Any other one (`np.argsort`, `np.lexsort`) is named in the item's prompt, or
  replaced by a taught tool: students cannot use what they were never shown. The checks
  are verify's plumbing (`plt.close` there is fine): selfcheck does not read them.

### 6. Self-check, then verify until clean

```bash
forge exam selfcheck <exam_dir> --course <course>
```

It checks the mechanical part of the hard rules and of 5a-5e, without running anything:
`SEED` against `seed`, unseeded randomness (5a), the clock, `uuid` or set
iteration in `exam.py`, unfiltered `<< >>`, numbers typed inside `<< >>`,
Questions printing values without `numeric: true`, printed values that no check
targets, checks whose sides are the same expression or where one side reads the
other's target, an `expect` using what a Code item defines, an `expr` not calling the
code, missing exam-data or hand-made checks, `values` and `data_checks` misused, missing
traps, markings, hints, and answers of numeric Questions, out-of-scope patterns. Its
warnings (`warning:` lines) name what it can only suspect: an integer typed by hand
(5c), a `keep_with_next` on an exercise's last block, a Code function named like one of
another exam of the history, and, with
`--course`, a prompt, intro or text item mostly made of a past paper's wording (runs of
six words), a Code function named like one a past paper asks for, and a library
function the course's docs never name, in a Code item's reference code, solution, hint
or marking (5f). Fix everything it prints, warnings
included, until it says `selfcheck OK` with no warning. `forge verify` runs the same rules and reports each
problem as an error starting with `selfcheck:`, so an exam that skips this step cannot
verify.
Then go through what it cannot see, item by item:

- `expect` follows a genuinely different route, not the same formula with other names;
- the hand-made case springs the trap;
- no number typed by hand anywhere, integers and table cells included;
- every step of a solution, started from the printed (rounded) values, gives the next
  printed value;
- every closed form and every conclusion has its check.

Then:

```bash
forge verify <exam_dir> --course <course>
```

It runs `build()`, checks that items add up to their exercise and exercises to the
format's total, that each marking adds up to its item, that every `pattern` is in
`blueprint.json`, that every text renders, that the figures were written by this build,
that every `answer` is a finite number, and runs every check. It writes `verify.log` and
prints the status line (`OK`/`FAIL` and the counts), the errors, the warnings, every
check whose `rel` or `abs` is not the default (the reader sees each widened tolerance),
the values, then the status line again: read the first or the last line for the
verdict. Loop until it prints
`OK: 0 errors, 0 warnings`, or `OK` with only warnings about constants the statement
itself sets (5c).

- **Read the values**: they are what the student sees. Look for absurd magnitudes, a
  probability above 1, an `n` that disagrees with the statement.
- **A failing check means the correction or the check is wrong: find out which** before
  editing. Never copy the value from the error message into `expect`, never widen
  `rel`/`abs` to get through (a tolerance belongs to simulations only, sized by their
  standard error), never delete a failing check.

### 7. Render

```bash
forge render <exam_dir> --course <course>
```

XeLaTeX compiles the three PDFs (up to a minute). It refuses unless the last `forge verify`
passed on these very `exam.py` and `spec.yaml` and this course (`course.yaml`,
`blueprint.json`, the same `--course`): verify again (hard rule 5). It also refuses when
`build()` gives other values than at verify: remove the source of change (5a), then
verify again. On a
LaTeX error it prints the end of the log: fix the text (an unescaped `_ % & #`, an
unbalanced `$` or brace), then verify, then render.

### 8. Read every page, fix the layout

```bash
pdftoppm -r 80 -png <exam_dir>/sujet.pdf <exam_dir>/build/sujet
pdftoppm -r 80 -png <exam_dir>/corrige.pdf <exam_dir>/build/corrige
pdftoppm -r 80 -png <exam_dir>/indices.pdf <exam_dir>/build/indices
```

Read **every** page image of the three PDFs with the Read tool, before the sit. The last
pages of the paper and the correction are the reference card: check that the first of
them is the card, skip the rest. Also search `<exam_dir>/build/sujet.log`, `corrige.log`
and `indices.log` for `Overfull \\hbox` with the Grep tool.

| On the page | Fix |
|---|---|
| text running into the margin (a long `\texttt`, a long inline formula, a wide table) | move the formula to a display `\[ \]`, shorten the name, split the table |
| a figure over about a third of the page, or too small to read | change `width` (0.5 to 0.8) or the `figsize` ratio |
| an answer space too small or too large for the answer | change `space` |
| a table or a figure on one page, the question that reads it on the next | `keep_with_next: true` on the table's text item or the figure |
| a sub-heading or a short lead-in alone at the foot of a page | `keep_with_next: true` on it |
| an exercise better started on a fresh page | a text item `\newpage` before it |
| in the correction: a figure or a table on one page, the solution box of the question that reads it on the next | `keep_with_next: true` on the figure or the table's text item (it keeps the box too) |
| in the correction: a box split, a prompt or « Barème : » alone at the foot of a page | should not happen (the correction keeps them together): report it with the page |
| a wrong header (title, duration, page count) | comes from `course.yaml`: report it, do not edit the course |

After any fix: verify, render, read the changed pages again. Do this before the sit:
these fixes come after the last allowed sit otherwise, and a layout edit (a
`\newpage`, `keep_with_next`, `space`, `width`) leaves the sit valid anyway (step 9).

### 9. Sit the paper

Skip this step when `--no-sit` was given.

```bash
forge exam sit <exam_dir> --course <course>
```

A fresh Claude that never sees the correction sits the blank paper. `forge` writes the
paper as a student reads it (prompts with their values, figures as images, the reference
card) into a temporary folder outside the workspace, and runs `claude -p` there with the
Read and Glob tools only. Then it scores each answer against the verified exam: a numeric
Question's value against its `answer`, or each of its `answers` by label (within 2 % or
0.006; a proportion as a percentage or a fraction, 5e), a Code item's code against the
item's own checks, through verify's runner (never its `data_checks`); anything else is
left for review. It writes `sit.json` and prints `sit.log`: a table, then for each
`mismatch` and `review` item the sitter's full answer next to the solution. Every run is
also kept as `sit-<k>.json`, `sit-<k>.log` and `sit-<k>.reply.txt` (k = 1, 2...; a sit
of an older forge, which numbered no run, is kept as `sit-0.*`): a reviewer sees how the
first sit's mismatches were resolved. It takes a few minutes: give
the Bash call its longest timeout (600000 ms). It refuses a stale verify, as render does,
and checks every input before it writes anything: a refused sit leaves the folder as it
was. On `no JSON object of answers in the solver's reply`, the reply is kept as
`sit-<k>.reply.txt` and the last sit stays the last one: sit once more.
`--reply FILE` scores a saved reply again without calling claude; such a sit does not
count as sat in the history. An exam written before marking schemes and hints (no item has `marking`,
`hint` or `answer`) verifies with one warning but cannot be sat: give every item all
three, verify, then sit.

For every `mismatch` and `review` item, find out which side is wrong, then act:

| The sitter's answer | Action |
|---|---|
| fits another reading of the prompt, or needs a given the paper lacks | reword the prompt, or add the given (from `build()`) |
| is right, and the solution or the `answer` is wrong | fix them, and the check that let the error through |
| is wrong: an arithmetic slip, the item's trap, a figure misread | one line in `<exam_dir>/sit.notes`: the item and why the sitter is wrong |
| says what the solution says (a review item) | nothing |

Never copy the sitter's value into the exam without finding the error first: it is a
student's answer, not a reference. After any edit to `exam.py` or `spec.yaml`, run
selfcheck and verify again, then sit once more. Two sits at most: after the second, note
what remains in `sit.notes` and go on.

**The sit stays valid through edits the solver could not see.** `sit.json` records a
fingerprint of what the solver read (the paper as text, layout commands stripped, its
figures, the reference card) and of what it was scored on (the answer keys' values, the
checks, and for a Code item its function signatures and every name its reference code
binds at the top level, which the checks read). An edit to a solution, a marking, a
hint, a `ref`, a `trap`, a `data_checks`, the inside of a Code item's functions, an
`answer` rewritten with the same value, or the layout (`\newpage`, `\vspace`,
`keep_with_next`, `space`, `width`, a macro of your own whose arguments are lengths)
keeps it; a changed number, wording, key value, check, signature or top-level name does
not, and needs a new sit. Whatever forge wrote it, a sit stays valid while the sources
verify hashes (the exam's and the course's) are the ones it was sat on; when they
changed, its fingerprint decides, if this forge's scheme wrote it. When the paper changed after the sit (a reworded
prompt, a given added), verify, render and read the changed pages again; after an edit
to the correction only, verify and render. Otherwise nothing is re-rendered.

### 10. Record the exam

```bash
forge history add <exam_dir>
```

It refuses an exam whose `verify.log` is missing or failing, or whose sources changed
since, so record after the last verify. It appends the exam to `history.json` next
to the exam directory, in place of the `planned` entry step 4 reserved (re-adding a
directory replaces its entry), with its Code function names and `sat`: whether the last
`sit.json` is the solver's (a `--reply` sit does not count) and its fingerprint is the
exam's now (step 9).

### 11. Report

Tell the user:

- the paths of `sujet.pdf`, `corrige.pdf`, `indices.pdf` and the exam directory; the kind,
  level and seed;
- each exercise: its theme, context, figure and points;
- one line per item: label, points, pattern id, its frequency `k/n` for this kind (or
  `slides`);
- the Question/Code mix: the counts and the code share against the real papers' mean and
  accepted range;
- the verify result (any warning left, and why), the layout fixes made;
- the sit: the counts of each one (`sit-<k>.json`: match, mismatch, review), what you
  changed after each, and every line of `sit.notes`; or "sit skipped (--no-sit)";
- with `--instructions`: each instruction, and how it was applied, or why it was not;
- with a scope: the chapters and sources, and how the exercises were built from them (one per
  theme, or one per chapter group);
- anything you could not do or that looks off (a header misprint in `course.yaml`, a
  pattern you had to skip).

## Example

`<skill-dir>/example/` (`<skill-dir>` is this skill's base directory) holds a worked
example: `exam.py` and `spec.yaml`, one 7-point exercise of a fictional French course
whose pack is in `course/`. Read both files before writing your own, with the Read tool
(Glob lists the folder): no `ls`, `cat` or chained shell commands, which a headless run
does not allow. They show:

- givens printed as exact integers, and a solution whose every step gives the next
  printed value from the printed ones (the variance from the integer sums, then s from
  the printed s²), with a check on that chain;
- a data table printed from `v.rows`, and its check;
- ties planted at the threshold, then a Code item checked on the exam data and on a
  hand-made input that springs the `>`/`>=` trap, with the values its solution and trap
  print checked in `data_checks`;
- a conclusion checked as a boolean, refs as `Fiche n, éq. (k)`;
- a marking scheme, a hint and the keys the sit scores: `answers` for a question asking
  for two values (the mean and `s`, by label), `answer: 'int(iqr_b > iqr_a)'` for a
  yes/no question.

It passes `forge exam selfcheck`, `forge verify` with no warning and `forge render`. A
real exam has `formats.<kind>.exercises` exercises and the real papers' item count, and
its pattern ids come from the course's `blueprint.json`. Never reuse this context.
