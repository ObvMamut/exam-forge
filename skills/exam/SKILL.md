---
name: exam
description: Use when the user wants a new exam paper generated from an exam-forge course pack - a final, midterm, practice or mock exam in the style of the past papers (annales), with its correction (corrigé), at a difficulty from 1 to 5 or with a given seed - or invokes /exam.
---

# Generate an exam

## Overview

`/exam` writes a new exam paper and its correction in the style of a course's past
papers: `sujet.pdf` (the blank paper) and `corrige.pdf` (a solution box under every item).
The `forge` CLI does the exact parts: it runs your code, recomputes and cross-checks
every answer, and typesets. You do the judgment: the structure, a fresh context, the
questions, and the checks that prove each answer.

**A wrong correction is the worst possible outcome**, worse than no exam: students learn
from it. Each hard rule below blocks one way of getting there: a number computed by hand,
a check that compares the solution with itself, a printed value that is not the value
the code computed, a claim about a figure that nothing tested.

**Arguments:** `<kind> [-d 1..5] [--seed N] [--course <dir>]`

- `kind`: a key of `formats` in `course.yaml` (e.g. `final`, `midterm`). Required.
- `-d`: difficulty, default `3` (3 = like the real papers).
- `--seed`: the data seed, default random (step 4).
- `--course`: the course pack, default `course/`. Pass it on to every `forge verify` and
  `forge render` (`--course <dir>`).

**Headless runs** (`forge run exam final -d 3`) allow only `forge`, `uv` and `pdftoppm`
commands plus the Read, Write, Edit, Glob and Grep tools. Everything below uses only
those: the Write tool creates directories, Glob lists files.

```
<course>/                        # the course pack, written by /ingest: read only
  course.yaml  blueprint.json  blueprint.md  refcard.pdf
  sources/manifest.yaml  sources/docs/<id>.txt
exams/                           # in the current directory
  history.json                   # forge history add
  <YYYY-MM-DD>_<kind>_d<N>[_k]/
    exam.py  spec.yaml           # you write these
    figures/  verify.log  build/  sujet.pdf  corrige.pdf   # forge writes these
```

## Hard rules

1. **Every number comes out of `build()`.** Print data-derived floats with
   `<< v.x | num(d) >>`, integers with `<< v.k | int >>`, strings with `<< v.s | tex >>`.
   Never type a computed number into the text: not a mean, not a count, not a sample size,
   not a table cell.
2. **Every printed value is cross-checked by an independent route** (5d). A Question that
   prints a value is `numeric: true`, and its checks cover every value it prints.
3. **Every Code item is tested on the exam data and on a hand-made edge case**, through the
   item's own function. `expect` never reuses the solution, and is never the same text as
   `expr`.
4. **`SEED` in `exam.py` equals `seed` in `spec.yaml`**, and all randomness in `build()`
   comes from `np.random.default_rng(SEED)`.
5. **No exam leaves unverified.** Render only after `forge verify` prints `OK` with no
   warning left, except one for a constant the statement itself sets (5c). Any edit
   afterwards means verify again (`forge render` refuses a failing or stale `verify.log`).
6. **Write only inside the new exam directory**, plus `exams/history.json` through
   `forge history add`. Never modify the course pack.
7. **Never quote personal data** (names, student numbers, e-mails) from lab docs: student
   notebooks contain some. Never reuse a past paper's context or dataset, nor its questions
   word for word: same skills, new material.
8. **All exam text is in `course.yaml` `language`**: titles, prompts, solutions, refs,
   traps, captions, figure axis labels, and the Python names the statement introduces.

## Procedure

### 1. Read the history

```bash
forge history recent -n 5
```

A JSON list, newest first (`[]` on the first run): `dir` (relative to `exams/`), `kind`,
`difficulty`, `seed`, `context_summary`, `patterns` (one pattern id per item). For the
**3 most recent** entries, also read `exams/<dir>/spec.yaml`. Their contexts, function names
and question wordings are off limits (step 3f).

### 2. Read the course pack

1. **`course.yaml`**: `language`, `formats.<kind>` (exercises, total points, duration),
   `difficulty`, `labels`.
2. **The statistics of the real papers of this kind:**

   ```bash
   uv run --no-project --with pyyaml python <skill-dir>/scripts/stats.py <course> <kind>
   ```

   `<skill-dir>` is this skill's base directory. It prints each real paper's structure
   (items, points, Question/Code split and chapters per exercise), the **code share** to
   match with its accepted range, the items per paper, then the themes and the patterns
   with their frequency `k/n` (papers containing it / papers of this kind).
3. **`blueprint.md`**, then in `blueprint.json` the entry of every pattern you may use:
   `description` (what a full answer contains), `examples`, `pitfalls`, `refs`.
4. **The style example**: the most recent paper of this kind (manifest `meta.exam_kind`,
   highest `meta.year`). Read **both** `sources/docs/<id>.txt`, its `exam_subject` and its
   `exam_correction`, in full. Note how an exercise opens (objective, reminders, data
   description), how prompts are worded and how long they are, how figures and data tables
   are introduced, how solutions are written.
5. **Code style**: the lab docs (`kind: lab`) whose `meta.variant` is `solution` or
   `student`, for the chapters you will test. A `statement` lab doc is an exercise
   statement: it shows how tasks are worded, not how code is written. The code in the
   real corrections comes first, the labs second.
6. **The reference card**, if the manifest has a `refcard` doc: read its
   `sources/docs/<id>.txt`. Students have it during the exam, so questions may rely on it.
   `forge render` appends `<course>/refcard.pdf` to both PDFs: never write a card.

### 3. Plan

Write the plan in your reply before any code: one row per item with exercise, label,
points, kind, pattern id, its `k/n`, the content in one line, and the difficulty device.
Then check it against a-g.

**a. Structure.** Exactly `formats.<kind>.exercises` exercises, summing to `total_points`.
Item count within ±2 of the real papers' mean, points per item as in the real papers (if
every real item is worth 1 point, every item is worth 1 point), exercise order as in the
real papers.

**b. Themes.** One theme per exercise, drawn in proportion to `k/n` from the themes
`stats.py` lists: a theme found in every paper (`n/n`) is always there. Its points stay
within its `points_range`. `stats.py`'s structure section maps themes to exercises
through their chapters.

**c. Patterns.** An exercise's candidates are the patterns of its theme's chapters that
occur in papers of this kind, weighted by `k/n`. Every `n/n` pattern of the theme is
asked: these skills define the paper. Fill the other items by weighted draw, not by
preference: a `1/3` pattern shows up about one exam in three. One pattern fills at most
two items. A `code` pattern is a Code item, a `question` pattern a Question item.

**d. Question/Code mix.** The code share (Code items / all items) lies in the range
`stats.py` prints (the real mean ±25%). Rebalance by swapping patterns.

**e. Difficulty.** `course.yaml` `difficulty.<d>` is the definition; the table makes it
concrete. Structure, item count, points and the Question/Code mix never change with the
level. Only the questions do.

| | Level 1 | Level 3 | Level 5 |
|---|---|---|---|
| Wording | "Show that X = *result*" (fr: « Montrer que »): the result is in the prompt | the real papers' own mix | "Compute / Determine X" (fr: « Calculer », « Déterminer »): no result in the prompt |
| Scaffolding | a multi-step result is split into one-step questions, each giving its intermediate result; the intro recalls the formulas needed | as the real papers | one question per derivation; no reminder beyond the real papers', no hint |
| Code | the prompt gives the signature and the return value (`def error_rate(predict, X, y):` returns a float); body of 1-3 lines with one NumPy call | as the real papers | only the behaviour is given; the body needs a loop or reuses earlier functions; the prompt names an edge case (empty class, ties at the threshold, `p = 0`) |
| Numbers | intermediate quantities are given | as the real papers | the student derives them from the data or a table |
| Extra | | | one item from an adjacent chapter (next to the theme's chapters, or a frequent pattern of another exam kind), in the same context |

Levels 2 and 4 sit in between, as `course.yaml` words them. A level-1 and a level-5 exam
of the same kind have the same skeleton and differ in every prompt.

**f. No repetition**, against the last 3 history entries and every real paper:
- the context: never the same domain or dataset, not just new numbers;
- function names, variable names, question wordings: never the same;
- patterns: `n/n` patterns stay, from a new angle (another data shape, another function,
  another question on the same skill). Any other pattern used in the last 3 exams is
  replaced by an unused candidate of similar frequency when there is one.

**g. Context.** One fresh, plausible real-world context per exercise: a domain, units,
realistic magnitudes and sample sizes, synthetic data generated in `build()`. An exercise
whose real counterparts are theoretical (a probability model, an estimator) still gets a
light context saying what the variable measures. A data exercise shows a figure as the
real papers do: boxplots of each variable by class, a scatter plot with one marker per
class, a histogram. `context_summary` is one line naming each exercise's context and
figure.

### 4. Create the exam directory

Get today's date and, unless `--seed` was given, a random seed:

```bash
uv run --no-project python -c "import datetime, random; print(datetime.date.today(), random.randrange(1, 10**6))"
```

The directory is `exams/<YYYY-MM-DD>_<kind>_d<N>/`. If it exists (Glob), append `_2`,
`_3`... (`exams/2026-12-02_final_d3_2/`). Writing `exam.py` creates it.

### 5. Write exam.py and spec.yaml

Start from the shape of the example at the end of this skill.

#### 5a. exam.py

- `SEED = <seed>` at module level, equal to `seed` in `spec.yaml`.
- `build(out: Path) -> dict` generates the data, writes the figures and returns the values
  `v`. Draw everything from one `rng = np.random.default_rng(SEED)`. No `np.random.seed`,
  no `np.random.rand`, no `random` module, no clock, no files: `forge verify` and
  `forge render` each call `build()`, and both calls must give the same values.
- Installed: NumPy, pandas, matplotlib and the standard library. No SciPy, no
  scikit-learn: fit with NumPy (`np.polyfit` or the normal equations, a few Newton steps
  for a logistic regression, `np.argmax` on a fine grid for a maximum likelihood).
- **Data that makes each question work.** Classes that overlap a little but stay mostly
  separable, ties exactly at a threshold when a `>`/`>=` trap is tested, comparisons whose
  answer does not hinge on the third decimal.
- **Givens are rounded in `build()`** to the precision the statement prints, and
  everything after them is computed from the rounded value: the student computes from
  what is printed. A coefficient printed with 2 decimals is `b = round(float(b_hat), 2)`,
  and the probability asked next uses `b`.
- **Figures** go to `Path(out) / "figures" / "fig<k>.pdf"`, rewritten by every call
  (verify rejects a figure the build did not write). Sober style that survives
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

Unknown keys are errors (`numeric` exists on Questions only).

| key | content |
|---|---|
| `course`, `kind`, `difficulty`, `seed` | the course code from `course.yaml`, the exam kind, the level, `SEED` |
| `context_summary` | one line: each exercise's context and figure (the history keeps it) |
| `exercises[]` | `title`, `points` (= the sum of its items), `intro`, `body` |
| body `text` | `body` |
| body `figure` | `path` (`figures/fig<k>.pdf`), `caption`, `width` (fraction of the text width, default 0.9) |
| body `question` | `points`, `pattern`, `prompt`, `solution`, `numeric`, `checks`, `ref`, `trap`, `space` |
| body `code` | `points`, `pattern`, `prompt`, `solution`, `code`, `checks` (at least one), `ref`, `trap`, `space` |

Where each part prints (both PDFs unless stated):

- **Header**: course line, year, title, duration, page count and rules come from
  `course.yaml`. Nothing to write.
- **Exercise heading**: "*Exercise n*: *title* ... *points*", numbered automatically.
- **`intro`, `text` bodies**: in place, as written.
- **Figure**: centred, `width` times the text width, caption in italics below. Figures are
  not numbered: start the caption with "Figure *k* -- " (in the exam language) so that
  prompts can refer to it.
- **Item head**: `Question n.m (k pt.) :` or `Code n.m (k pt.) :`, numbered from the order
  of the body, words from `course.yaml` `labels`. Never write the label yourself.
- **`prompt`**: right after the head.
- **`space`**, paper only: blank answer space after the prompt, `S` = 3 cm, `M` = 6 cm,
  `L` = 10 cm, sized to the expected answer (`L` for a derivation, `S` for one number).
- **Correction only**, in a box under the prompt: "Solution : *solution*", then `code` as a
  verbatim listing, then "Reference : *ref*" in italics, then "⚠ *trap*".
- `code` is printed **verbatim, never templated** (no `<< >>` inside) and is also the
  reference solution that verify executes.
- `pattern`, `numeric`, `checks` are never printed. The reference card is appended to
  both PDFs.

#### 5c. Text: LaTeX, YAML and templates

- **Every text field is LaTeX**: `$...$` and `\[...\]` for maths, `\texttt{share\_late}`
  for code names (escape `_` as `\_`, `%` as `\%`, `&` as `\&`, `#` as `\#`), `itemize`,
  `tabular`, `\textbf{...}` for a run-in sub-heading.
- **YAML**: prose in folded blocks `>-` (lines join with spaces, a blank line starts a
  paragraph), every line of a block at the same indentation (a deeper-indented line keeps
  its line break). `|-` for text with line structure (a table), `|` for `code`. Write
  `expr` and `expect` as single-quoted strings (`'...'`) with double quotes inside the
  Python. Never put LaTeX in a double-quoted YAML string: `"\t"` and `"\b"` are escapes.
- **Templates** (Jinja with `<< >>`, `<% %>`, `<# #>`): `v` holds the build values.
  - `<< v.x | num(2) >>` fixed decimals, `<< v.k | int >>`, `<< v.s | tex >>` for a string.
    A raw string containing `_ % & #` is an error, so every string goes through `tex`.
  - Every `<< >>` ends with `num(d)`, `int` or `tex`. Expressions are fine:
    `<< (100 * v.p) | num(1) >>\,\%`, `<< (v.n - 1) | int >>`.
  - A table from data: `<% for r in v.rows %><< r.name | tex >> & << r.x | num(1) >> \\ <% endfor %>`
    with `rows` a list of dicts (`df.iloc[...].to_dict("records")`).
  - An undefined name is an error.
- **Decimals typed by hand**: `forge verify` warns about every `d.d` or `d,d` in a prompt
  or solution outside `<< >>` and `<# #>` (`<% %>` included). Treat a warning as an error.
  The one exception is a constant the statement itself sets (a 95 % level, a 0.5
  threshold, a quantile 1.96); even then, prefer returning it from `build()` and printing
  it, so the text and the checks share one value. Write integer lists with a space after
  each comma (`\{1, 2, 3\}`): `1,2` reads as a decimal.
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
- `timeout` per check, default 10 s.

The rules:

1. **A Question that prints a value** (`<< v.... >>` in its prompt or solution) is
   `numeric: true`.
2. **Coverage.** Every value an item prints appears in one of its own checks. Every value
   printed by an exercise's title, intro, text items or captions appears in some check of
   that exercise. Group them: `expr: '[n, n_pos]'`, `expect: '[len(y), int(y.sum())]'`.
3. **Independence.** `expect` reaches the value by another route than `build()` and the
   solution: the definition against the shortcut formula, a loop against a vectorised
   expression, pandas against NumPy, a count against the mean of a mask, a closed form
   against a simulation, a value worked out by hand for a small input. Never the same
   line as `build()` or the solution's code, and never the same text as `expr`.
4. **Code items.** Every check's `expr` calls the item's function, or reads the name its
   code defines. A code that defines a function needs at least one check on the exam data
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
7. **Random code** (a simulation the student writes with `np.random`): seed inside the
   expression and compare with the exact value, plus a structural check (length, range):
   `expr: '(np.random.seed(3), np.mean([estimate(1000) for _ in range(400)]))[1]'`,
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
  The most specific one.
- **`trap`**: one line, the pattern's most relevant `pitfall`, rephrased for this item and
  this context: what the student will be tempted to do wrong. Every item has one.

#### 5f. Style

- Item labels come out as `Question n.m (k pt.)` and `Code n.m (k pt.)`: write items in
  that spirit, one skill each, as long as the real ones.
- Open each exercise like the style example: a short objective, reminders (more at
  level 1), the data with the names of its Python variables, the figure introduced in the
  text. Sub-parts within an exercise get a run-in heading in a text item, as the real
  papers do.
- Only item types the real papers use: open questions and code to write. No multiple
  choice.
- Code as in the real corrections and the labs: short functions, `np.`, `pd.` and `plt.`
  prefixes, loops where the papers loop, names in the exam's language, no type hints, no
  docstrings, no classes, 4-space indents. pandas is version 3 (copy-on-write): assign with
  `df.loc[mask, "col"] = ...`, since chained assignment silently does nothing.

### 6. Self-check, then verify until clean

```bash
uv run --no-project --with pyyaml python <skill-dir>/scripts/selfcheck.py <exam_dir>
```

It checks the mechanical part of the hard rules and of 5a-5d, without running anything:
`SEED` against `seed`, randomness outside `default_rng(SEED)`, unfiltered `<< >>`,
Questions printing values without `numeric: true`, printed values no check covers,
identical `expr`/`expect`, an `expect` using what a Code item defines, an `expr` not
calling the code, missing exam-data or hand-made checks, missing traps. Fix everything
it prints until it says `selfcheck OK`.
Then go through what it cannot see, item by item:

- `expect` follows a genuinely different route, not the same formula with other names;
- the hand-made case springs the trap;
- no number typed by hand anywhere, integers and table cells included;
- givens rounded in `build()` and reused downstream;
- every closed form and every conclusion has its check.

Then:

```bash
forge verify <exam_dir> --course <course>
```

It runs `build()`, checks that items add up to their exercise and exercises to the
format's total, that every `pattern` is in `blueprint.json`, that every text renders, that
the figures were written by this build, and runs every check. It writes `verify.log` and
prints `OK`/`FAIL`, the errors, the warnings, then the values. Loop until it prints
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

XeLaTeX compiles both PDFs (up to a minute). It refuses unless `verify.log` is clean and
newer than `exam.py` and `spec.yaml`. On a LaTeX error it prints the end of the log: fix
the text (an unescaped `_ % & #`, an unbalanced `$` or brace), then verify, then render.

### 8. Read the PDFs back

```bash
pdftoppm -r 80 -png <exam_dir>/sujet.pdf <exam_dir>/build/sujet
pdftoppm -r 80 -png <exam_dir>/corrige.pdf <exam_dir>/build/corrige
```

Read every page image with the Read tool. The last pages are the reference card: check
that the first of them is the card, skip the rest. Also search
`<exam_dir>/build/sujet.log` and `corrige.log` for `Overfull \\hbox` with the Grep tool.

| On the page | Fix |
|---|---|
| text running into the margin (a long `\texttt`, a long inline formula, a wide table) | move the formula to a display `\[ \]`, shorten the name, split the table |
| a figure over about a third of the page, or too small to read | change `width` (0.5 to 0.8) or the `figsize` ratio |
| a prompt at the foot of a page without its answer space (the space does not continue on the next page), or a heading or run-in heading alone at the bottom of a page | insert, just before it, a text item whose body is `\Needspace{<k>cm}` (k = its answer space + 2): it moves to the next page when less room is left |
| an answer space too small or too large for the answer | change `space` |
| a wrong header (title, duration, page count) | comes from `course.yaml`: report it, do not edit the course |

After any fix: verify, render, read the changed pages again.

### 9. Record the exam

```bash
forge history add <exam_dir>
```

It appends the exam to `history.json` next to the exam directory (re-adding a directory
replaces its entry).

### 10. Report

Tell the user:

- the paths of `sujet.pdf`, `corrige.pdf` and the exam directory; the kind, level and seed;
- each exercise: its theme, context, figure and points;
- one line per item: label, points, pattern id, its frequency `k/n` for this kind;
- the Question/Code mix: the counts and the code share against the real papers' mean and
  accepted range;
- the verify result (any warning left, and why), the layout fixes made;
- anything you could not do or that looks off (a header misprint in `course.yaml`, a
  pattern you had to skip).

## Example

One 7-point exercise of an English-language course, run through selfcheck, verify and
render. A real exam has `formats.<kind>.exercises` exercises and the real papers' item
count. Pattern ids come from the course's `blueprint.json`. Never reuse this context.

`exam.py`:

```python
"""Exercise 1: delivery times of two couriers."""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SEED = 4821  # must equal `seed` in spec.yaml


def build(out: Path) -> dict[str, object]:
    rng = np.random.default_rng(SEED)
    # Whole minutes, so some deliveries take exactly `limit`: the > / >= trap is visible.
    a = np.round(rng.normal(38, 6, size=60))
    b = np.round(rng.gamma(9, 4.6, size=45))
    df = pd.DataFrame({"courier": ["A"] * len(a) + ["B"] * len(b), "minutes": np.concatenate([a, b])})
    limit = 45  # a constant the statement gives

    figures = Path(out) / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 2.6))
    ax.boxplot([a, b], tick_labels=["A", "B"], orientation="horizontal", widths=0.5,
               medianprops={"color": "black"})
    ax.set_xlabel("delivery time (min)")
    ax.set_ylabel("courier")
    fig.tight_layout()
    fig.savefig(figures / "fig1.pdf")  # rewritten by every build: verify checks it
    plt.close(fig)

    q_a, q_b = np.quantile(a, [0.25, 0.75]), np.quantile(b, [0.25, 0.75])
    return {
        "df": df,
        "a": a,
        "b": b,
        "limit": limit,
        "n_a": len(a),
        "n_b": len(b),
        "sum_a": int(a.sum()),
        "sumsq_a": int((a**2).sum()),
        "mean_a": float(a.mean()),
        "var_a": float(a.var(ddof=1)),
        "sd_a": float(a.std(ddof=1)),
        "late_a": float(np.mean(a > limit)),
        "iqr_a": float(q_a[1] - q_a[0]),
        "iqr_b": float(q_b[1] - q_b[0]),
        "rows": df.iloc[[0, 1, len(a), len(a) + 1]].to_dict("records"),  # table in the statement
    }
```

`spec.yaml`:

```yaml
course: STAT101
kind: final
difficulty: 3
seed: 4821
context_summary: Delivery times of two couriers (boxplots, share of late deliveries).
exercises:
  - title: Delivery times
    points: 7
    intro: >-
      A delivery company compares its two couriers. It recorded the duration, in whole
      minutes, of << v.n_a | int >> deliveries by courier A and << v.n_b | int >> by
      courier B.
    body:
      - kind: text
        body: |-
          The data are in the DataFrame \texttt{df} (columns \texttt{courier} and
          \texttt{minutes}); the times of each courier are also in the NumPy arrays
          \texttt{a} and \texttt{b}. Four rows of \texttt{df}:
          \begin{center}
          \begin{tabular}{lr}
          \texttt{courier} & \texttt{minutes} \\ \hline
          <% for r in v.rows %><< r.courier | tex >> & << r.minutes | int >> \\
          <% endfor %>\end{tabular}
          \end{center}
      - kind: figure
        path: figures/fig1.pdf
        caption: Figure 1 -- Delivery times of couriers A and B.
        width: 0.7
      - kind: question
        points: 3
        pattern: mean-sd-from-sums
        numeric: true
        prompt: >-
          For courier A, $\sum x_i = << v.sum_a | int >>$ and
          $\sum x_i^2 = << v.sumsq_a | int >>$ over $n = << v.n_a | int >>$ deliveries.
          Compute the mean $\bar{x}$ and the sample standard deviation $s$ of the
          delivery times of A.
        solution: >-
          $\bar{x} = \frac{1}{n}\sum x_i = \frac{<< v.sum_a | int >>}{<< v.n_a | int >>}
          = << v.mean_a | num(2) >>$ min. Then
          $s^2 = \frac{1}{n-1}\left(\sum x_i^2 - n\bar{x}^2\right) = << v.var_a | num(2) >>$
          min$^2$, so $s = << v.sd_a | num(2) >>$ min.
        checks:
          - expr: '[n_a, n_b, sum_a, sumsq_a]'   # the givens printed are the data's
            expect: '[len(a), len(b), a.sum(), (a ** 2).sum()]'
          - expr: 'mean_a'
            expect: 'sum_a / n_a'
          - expr: 'var_a'
            expect: '(sumsq_a - sum_a ** 2 / n_a) / (n_a - 1)'
          - expr: 'sd_a'
            expect: 'df.loc[df["courier"] == "A", "minutes"].std()'
          - expr: '[r["minutes"] for r in rows]'   # the table in the text item
            expect: 'list(df["minutes"].iloc[[0, 1, n_a, n_a + 1]])'
        ref: Sheet 2, eq. (4)
        trap: Dividing by $n$ instead of $n - 1$, or forgetting to subtract $n\bar{x}^2$.
        space: M
      - kind: code
        points: 2
        pattern: proportion-function
        prompt: >-
          Write a function \texttt{share\_late(t, limit)} that, given a NumPy array
          \texttt{t} of delivery times and a number \texttt{limit}, returns the
          proportion of deliveries that took strictly more than \texttt{limit} minutes.
        solution: >-
          The proportion is the mean of the boolean array \texttt{t > limit}
          (\texttt{True} counts as 1). For courier A and a limit of
          << v.limit | int >> minutes, it gives << v.late_a | num(3) >>.
        code: |
          def share_late(t, limit):
              return np.mean(t > limit)
        checks:
          - expr: '[share_late(a, limit), late_a]'   # exam data, and the printed value
            expect: '[sum(1 for x in a if x > limit) / n_a] * 2'
          - expr: 'share_late(np.array([30.0, 45.0, 45.0, 60.0]), 45)'   # ties: >= gives 0.75
            expect: '0.25'
        ref: Sheet 1, eq. (2)
        trap: >-
          Using \texttt{>=}: a delivery of exactly << v.limit | int >> minutes is not late.
        space: S
      - kind: question
        points: 2
        pattern: compare-boxplots
        numeric: true
        prompt: >-
          Using Figure 1, which courier has the more spread-out delivery times? Justify.
        solution: >-
          Courier B: its box, the interquartile range, is wider:
          << v.iqr_b | num(2) >> min against << v.iqr_a | num(2) >> min for A.
        checks:
          - expr: '[iqr_a, iqr_b]'
            expect: '[df[df["courier"] == c]["minutes"].quantile(0.75) - df[df["courier"] == c]["minutes"].quantile(0.25) for c in ["A", "B"]]'
          - expr: 'iqr_b > iqr_a'   # the conclusion the solution states
            expect: 'True'
        ref: Sheet 2, boxplots
        trap: Comparing the medians or a single extreme point instead of the boxes.
        space: S
```

## Common mistakes

| Mistake | Fix |
|---|---|
| A mean, a count or `n` typed into the text | `<< v.x \| num(d) >>` or `<< v.k \| int >>` from `build()` |
| `expect` copied from `build()` or the solution | another route: definition against shortcut, loop against vector, hand-worked small input |
| `expr: 'mean_x'`, `expect: 'np.mean(x)'` when `build()` computed `mean_x = np.mean(x)` | `expect: 'x.sum() / len(x)'`: the printed name on one side, another route on the other |
| Code checked only on the exam data | add a hand-made input that springs the trap |
| A conclusion ("B is more spread out") with no check | a boolean check stating it |
| A "show that" result never evaluated | a numeric check: grid, finite differences, simulation |
| Givens printed rounded, answers computed from unrounded values | round the givens in `build()`, compute from them |
| `v.x` in a check | bare `x`: `v` is a dict there |
| `<< v.label >>` with an underscore inside | `<< v.label \| tex >>` |
| `np.random.seed(...)` or `np.random.rand` in `build()` | `rng = np.random.default_rng(SEED)` |
| `SEED = 7` but `seed: 8` | the same number in both |
| A failing check "fixed" by pasting the reported value into `expect` | find which side is wrong |
| Rendering after an edit without verifying | verify, then render |
| "Question 1.2" written in a prompt | items are numbered automatically |
| Figure caption without "Figure k --" | figures are not numbered by the template |
| The same context or function names as a recent exam | step 3f |
| Level 5 with fewer items or a different Q/C mix | difficulty changes the questions, never the structure |
| A prompt at the page foot with no answer space | `\Needspace{<k>cm}` text item before it |
