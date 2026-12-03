---
name: lecture
description: Use when the user wants a lecture, lesson, course, explainer or step-by-step revision page for one chapter or topic of an ingested course (exam-forge course pack) - to understand or revise it before an exam - or wants an existing lecture rebuilt after the course pack changed.
---

# Build a lecture

## Overview

`/lecture` turns one chapter of a course pack into a **lecture**: a `lecture.json` that
`forge lecture build` renders into one self-contained `index.html`, played one step at a
time (→ / ← to move, Space to play a widget). `forge` does the rendering, the maths
typesetting and the format checks. You do the teaching: what to show, in which order,
every number, every proof line, the widget parameters.

The reader is a student who wants to understand the chapter deeply and fast, a few
weeks before the exam. Every step must either build understanding or train the exact
moves the exam asks for. A step that only restates the slides or the sheet in other
words is wasted.

When the chapter has a slide deck, the lecture is built on it: the deck's order of
ideas, its running examples, the course's notation, its pages cited. The student sat
through those slides; a lecture they recognise can be mapped back to the deck while
revising, and one built on another textbook's path cannot.

**Arguments:** `<chapter number | topic> [--course <dir>]`. The course pack is `course/`
in the current directory unless `--course` names another directory. A topic is matched
against `blueprint.json` chapter titles; ask if it matches none or several.

**Output:** `<course>/../lectures/NN-<slug>/lecture.json` and `index.html`, where `NN` is
the two-digit chapter number and `<slug>` a short kebab-case name of the topic
(e.g. `03-linear-regression`).

## Hard rules

- **The course pack is read-only.** Write only the lecture directory and scratch files
  (`<scratch>`: your scratchpad or a temporary directory). A lecture is private course
  material: never copy it, or anything from the pack, into the engine repository or any
  other git repository.
- **Never name a person connected with the course**: its teachers, the authors of its
  material, its students. No personal data from lab documents either: names, student
  numbers, e-mails in "who are you" cells or anywhere else. Slides print the teacher's
  name on the title page and in every footer: never copy a title page or a footer line;
  cite a deck by its ref (section 2). Names attached to the mathematics are fine: a
  theorem, a law, a test or an algorithm named after its inventor (Bayes' rule, Newton's
  method).
- **One language:** everything the student reads is in `course.yaml` `language` (also
  the lecture's `lang`). Widget labels too, wherever the widget accepts them.
- **One notation:** the chapter's `notation` (blueprint) wins wherever the sources
  differ: sheet, corrections, labs, textbook. Without it, the slides' notation when the
  chapter has a deck, then the sheet's. The exam is written in this year's symbols; a
  second set is one more thing to learn.
- **Every number is recomputed.** Extracted PDF text garbles maths (lost bars, hats,
  exponents, fractions split over lines, wrong sums; on slides, dropped minus signs and
  garbled Greek letters too). Recompute every value you show with Python before writing
  it. When a source is wrong, show the right value.
- **Slide maths is trusted only after re-deriving** (section 1, "Reading maths off a
  slide"). A transcript block beats the page's raw text, the rendered page settles any
  doubt, and a transcript is still a reading of a picture: every transcribed proof line
  is re-derived and every number recomputed before it reaches the lecture.
- **Official solutions can be wrong.** The blueprint pitfalls flag known bugs in the
  corrections (wrong counts, globals used instead of parameters, typos). Never reproduce
  a bug: show the corrected answer and say in one line what the official one got wrong.
- **Slides can be wrong too.** A transcript flags a known slip with
  `% slide error: <the correct line>`; re-deriving finds others. Teach the correct
  statement and say in one line, with the slide's ref (section 2), what the slide
  prints: the student rereading the deck is then not confused by the difference.
- **Lab variants** (`meta.variant` in `sources/manifest.yaml`): `statement` docs are the
  exercise text only, never reference code, even if the file name says "expected" or
  "solution". Reference code style comes from `solution` docs, then `student` docs (a
  student attempt can be wrong: keep only what agrees with the corrections).
- **Self-contained output:** no links, no images (Markdown images are disabled), no
  `http` anywhere. `forge lecture build` refuses external references.

## 1. Read the inputs

Read everything before writing a step.

1. `course.yaml`: `language`.
2. `blueprint.json`: the chapter (`chapters[]` entry: `n`, `title`, `doc_ids`,
   `notation`, `out_of_scope`) and every pattern with `chapter == n`: `title`,
   `description`, `examples`, `occurrences`, `pitfalls`, `refs`, `source`, `in_slides`,
   `out_of_scope`. `blueprint.md` shows the same patterns ranked by frequency, then the
   chapter's "Notation", "Taught, never asked" (`source: "slides"`) and "Out of scope".
   Note how the patterns' `refs` cite the chapter's deck: the lecture cites slides in
   the same wording (section 2).
3. **The slides doc** (`sources/docs/<id>.txt`, a `doc_ids` entry of kind `slides` in
   `sources/manifest.yaml`), in full: the primary source when the chapter has one. Each
   kept page starts with `--- page N ---` (N = the PDF page, the page number slide refs
   cite); a page whose content is a picture carries its transcript after a line
   `[transcribed from the image on this page]`. A deck listed in two chapters'
   `doc_ids` teaches both: keep the pages of this one. List as you go:
   - the **order of ideas**: one line per page or run of pages; the lecture follows it;
   - the **running examples**: their data and every number they compute;
   - every **definition**, **property**, **proof** and **algorithm**, with its page;
   - the **worked examples** (the `slides` patterns' `examples` and `refs` point to
     them);
   - every `% slide error:` line, and the out-of-syllabus markers (the chapter's
     `out_of_scope`).
4. **The chapter doc** (`sources/docs/<id>.txt`, kind `chapter`), in full: the second
   source when there is a deck. It adds the equation numbers, the proofs the slides skip
   or only sketch, exercises with corrections and its warnings; where it differs from
   the slides on order, examples or wording, the slides win. List as you go:
   - the **running example** (the example the sheet threads through its sections);
   - every **definition** and **property**, with the sheet's notation and **equation
     numbers**;
   - every **proof** (in the sheet's language: "Proof", "Preuve", …): each one becomes
     a derivation;
   - the worked exercises and their corrections (good material for examples);
   - the sheet's own warnings and the typos it corrects.
5. **The lab docs** of the chapter (`doc_ids` of kind `lab`): what the student coded,
   function names, the library idioms the course uses.
6. **Every occurrence of the chapter's patterns**: open the correction doc at that item
   and read the question with its full solution, and the exercise preamble above it (the
   data, the notation, the given values). A `slides` pattern has no occurrence: read the
   slide pages of its `refs`.
7. Neighbouring chapters only where a definition you need lives there (cite it). The
   **recap deck** (a `slides` doc with `meta.recap: "true"`, in no chapter's `doc_ids`)
   belongs to no chapter: use it for links across chapters (cite its page), never as
   the chapter's slides doc, and never build a lecture from it alone.

### Reading maths off a slide

Text extracted from slides is the least reliable input: minus signs vanish, Greek
letters turn into other characters, indices and fractions fall apart. For every formula
you take from a deck:

- **A transcript block beats the page's raw text.** Both can sit on one page; the
  transcript was read from the picture, the raw text is what `pdftotext` made of it.
- **No transcript, and the formula matters** (a definition, a result, a proof line, a
  number an example uses): render the page and read the PNG.

  ```bash
  pdftoppm -r 130 -png -f N -l N <deck.pdf> <scratch>/<doc-id>
  ```

  `<deck.pdf>` is the doc's `pdf` in `sources/manifest.yaml`, relative to the course
  dir. The PNG is `<scratch>/<doc-id>-NN.png`, the page number zero-padded to the width
  of the page count (`-07` for page 7 of a 45-page deck).
- **Re-derive, then use.** Check every transcribed proof line against the previous ones
  and the slide's hypotheses, and recompute every number of the running examples in
  Python. Where a line does not follow, render the page (even when it has a transcript)
  and re-read that spot. A transcript or a page you misread is as wrong as garbled text,
  and reads as if it were right.

**A chapter with no slides doc** (none in its `doc_ids`, or a course without decks): the
chapter doc is the primary source, as it always was. Wherever a rule below follows the
slides (order, running example, wording, proof), follow the sheet. The slide-only rules
(slide refs, the `in_slides: false` part, slide errors) do not apply: there is no deck
to cite or depart from. `notation` and `out_of_scope` still apply when the blueprint
has them.

**A chapter with a slides doc but no chapter doc:** build it from the slides, then the
labs and the correction items. Without a sheet there are no equation numbers: titles
and the summary cite slide refs. What a rule below takes from the sheet (a proof the
slides skip, exercises, warnings) comes from the corrections and labs, or is standard
material flagged in the step (a short "complement, not in the course docs" in the
course language). The `source_note` says that no revision sheet covers the chapter.

**A topic with neither slides nor chapter doc** (a chapter whose `doc_ids` hold only
labs and corrections): build it from the labs, the correction items and standard
textbook material, in the chapter's `notation`, else the corrections'. Its
`source_note` starts by saying that no slides or revision sheet covers it. Flag standard
material that no course doc contains in the step itself (a short "complement, not in
the course docs" in the course language).

## 2. Plan the lecture

Write the outline in `<scratch>` first: one line per step, its type, and its source
(slide page, sheet section, equation, correction item, pitfall). Then check the outline
against this list. Typical size: 35 to 50 steps.

| # | Part | Steps |
|---|---|---|
| 1 | Title | one `title` step: chapter title, one-line subtitle saying what the student will be able to do |
| 2 | Intuition | 1-2 `text` `intuition` steps on the slides' running example: the question it asks, the idea of the answer, before any formula. Say how much of the exam the chapter weighs (from the blueprint frequencies) |
| 3 | Sections, in the slides' order | per definition: `text` `definition` (notation, in words) then a `formula` step that builds it part by part; per proof: a `derivation`; per property: `text` `property` (statement) then its `derivation`; an `example` on real numbers (the slides' running examples first, then sheet exercises, correction data); a `viz` step wherever a widget makes the idea visible |
| 4 | Not in this year's slides | one part per `in_slides: false` pattern (below) |
| 5 | Traps | `trap` steps covering **every** pitfall of the chapter's in-scope patterns (group 2-3 related ones per step) plus the slides' and the sheet's own warnings |
| 6 | Past exams | 3-5 `exam` steps from real occurrences, then one per `slides` pattern (below) |
| 7 | Summary | one `text` `summary` step: the formulas and rules to know by heart, with equation numbers or slide refs |

Traps may also sit right after the step they concern; the trap part then holds the rest.

**Out of scope.** A topic in the chapter's `out_of_scope`, or a pattern with
`out_of_scope: true`, gets at most one line saying it is outside this year's syllabus,
in the step where the slides mark it or in the summary: no step of its own, no trap, no
exam step. The student's time goes to what the exam can ask.

**Not in this year's slides.** An in-scope pattern with `in_slides: false` is asked by
the past papers but taught by no slide of this year's deck. It gets its own part after
the sections, so the student does not look for it in the deck. The part opens with a
`text` `intuition` step whose title says where it comes from, the past papers that ask
it (in the course language, e.g. `Asked in the 2023 and 2025 finals: paired t-test`),
then the usual definition, derivation and example steps, built from the sheet when it
covers the skill and from the corrections, in the chapter's notation.

**Choosing the exam steps.** Take the most frequent in-scope `exams` patterns first
(finals count more than midterms when the course has both), cover both `question` and
`code` kinds when the chapter has both, and prefer items whose solution has several
moves. An exam step may merge consecutive items of one exercise. Adapt: restate the data
the item needs (the student has no paper), keep the item's wording and numbers in the
chapter's notation (one line names the paper's symbol where it differs), fix official
bugs. `source` = `<correction doc id> <item>`, items as printed, e.g.
`2025-final-correction Q2.3` or `2025-final-correction Q2.8-2.10`.

**Slides patterns** (`source: "slides"`, in scope): the deck teaches the skill and no
paper has asked it yet, so the next paper may. Each gets one exam-style step built on
the slides' worked example (its data, its numbers, recomputed), asked the way the papers
ask the chapter's other patterns. `source` = the slide ref, then the marker in the
course language, e.g. `ch03-slides p. 18 — taught this year, not asked yet`: the page
labels every exam step as a past exam, and the marker tells the student no paper has
asked this one.

### What each step type must contain

A step built from a slide ends its title with the slide's ref (`… · ch03-slides p. 12`),
so the student can find the slide again. **Write a slide ref in the same wording as the
blueprint's pattern `refs` that cite that deck**: the student meets those refs elsewhere
(the blueprint, the exam corrections), and one wording maps to one slide. Only when no
pattern ref cites the deck, write `<doc-id> p. N` (`pp. N-M` for a run of pages). Every
slide ref of the lecture uses that one form: titles, exam `source`, slide errors,
`source_note`.

- **Intuition:** concrete. Name the objects of the running example, the question, the
  picture. No formula before the student knows what it is for.
- **Definition / property:** the chapter's notation, the slides' wording, short. The
  sheet's equation number in the title when it has one, e.g.
  `Variance decomposition (3) · ch03-slides p. 12`.
- **Formula build-up:** each part adds **one** idea, in reading order: the left-hand
  side, then the main structure, then the detail. Side conditions, the domain and
  "likewise for b" go in the caption. The caption names every symbol. Typical: 2-4
  parts, within the width budget below.
- **Derivation:** one line per algebraic move, every line a full equality or
  equivalence; `why_md` names the move (expand the square, linearity of the sum, a term
  that does not depend on the summation index leaves the sum, definition of the mean).
  Never skip the step the exam grades (the cancellation of the cross term, the sign of
  the coefficient, the 1/n²). Follow the slides' proof, else the sheet's; complete it
  where the source says "it is easy to check". A slip on the slide is fixed in the line
  and named in its `why_md`, with the page.
- **Example:** real numbers, every intermediate value shown, the conclusion in words.
  The slides' running examples keep their data and numbers (recomputed), so the
  student recognises them.
- **Viz:** see the widget section. The caption says what to press, then what to notice.
- **Trap:** the wrong move as students write it, why it is wrong, the right move (with
  the formula or the code line). Bold the rule.
- **Exam:** `prompt_md` = the statement with its data; `steps_md` = the solution
  revealed one move at a time (2-6 entries), the last one the final answer in the form
  the correction expects (value with unit, code, sentence). Code in fenced blocks.
- **Summary:** a compact formula sheet (Markdown table or list), equation numbers or
  slide refs, plus the three most common exam traps.

## 3. Write `lecture.json`

Generate it from a Python script in `<scratch>` (raw strings keep TeX backslashes
intact), then `json.dump(lecture, f, ensure_ascii=False, indent=1)` into the lecture
directory. Hand-written JSON with doubled backslashes is the first source of broken
maths.

```python
lecture = {
    "chapter": 3, "slug": "03-linear-regression", "title": "Linear regression",
    "lang": "en",  # course.yaml language
    "source_note": "Built from ch03-slides, ch03 (revision sheet), lab03-solution, "
                   "lab03-student, 2024-final-correction (Q1.2-1.5), "
                   "2025-midterm-correction (Ex. 2), recap-slides p. 6. "
                   "Slide error corrected: ch03-slides p. 17. Widget data simulated.",
    "steps": [
        {"type": "title", "title": "…", "subtitle": "…"},
        {"type": "text", "kind": "intuition", "title": "…", "md": "…"},  # kind: intuition | definition | property | example | summary; title optional
        {"type": "formula", "title": "…", "parts": [r"…", r"…"], "caption_md": "…"},
        {"type": "derivation", "title": "…", "lines": [{"tex": r"…", "why_md": "…"}]},
        {"type": "viz", "title": "…", "widget": "scatter-regression", "params": {"points": [[1, 2], [2, 3]]}, "caption_md": "…"},
        {"type": "trap", "md": "…"},
        {"type": "exam", "source": "2024-final-correction Q1.4", "prompt_md": "…", "steps_md": ["…", "…"]},
        {"type": "exam", "source": "ch03-slides p. 18 — taught this year, not asked yet", "prompt_md": "…", "steps_md": ["…", "…"]},
    ],
}
```

`source_note` lists **every** doc id used (slides, chapter, labs, corrections with their
items, other chapters, the recap deck) and says which steps are standard material
outside the course docs, which slide errors the lecture corrects, and which widget data
is simulated.

### Maths and Markdown

- `md`, `caption_md`, `why_md`, `prompt_md`, `steps_md`: CommonMark with tables,
  `$…$` inline maths, `$$…$$` display maths. No raw HTML, no images. A literal dollar
  sign is `\$`.
- **`$$…$$` is a paragraph of its own:** a blank line before and after it (in a list
  item, a blank line and the item's indentation). Written inside a paragraph it renders
  as a literal `$`, inline maths, and another `$`.
- **No `\displaystyle` in inline maths.** An equation with sums, fractions or more than
  about 40 characters goes in `$$…$$`; inline `$…$` stays short.
- **In a Markdown table, maths never contains `|`**: it splits the cell, and `\|`
  loses its backslash. Use `\lvert x\rvert`, `\lVert x\rVert`, `\mid`.
- `title`, `subtitle`, `source` are **plain text**: no `$`. Use Unicode (π̂, x̄, ≤, ∑).
- `formula.parts` and `derivation` `tex` are TeX **without** `$`, rendered in display
  mode by KaTeX. Parts are concatenated and each is wrapped in its own group, so **each
  part must be a complete TeX expression**: balanced braces, and no `\left…\right`,
  `\begin…\end`, `&` across two parts. `\\` does not break the line. No `\tag`.
- KaTeX, not LaTeX: `\operatorname{cov}`, `\mathbb{R}`, `\mathbf{1}`, `\text{…}`,
  `\hat{\pi}`, `\bar{x}`, `\underbrace{…}_{\text{…}}`, `\Leftrightarrow`, `\dfrac` all
  work; packages and macros do not.
- Code: fenced blocks with the language (```` ```python ````), in the course's style:
  the libraries, idioms and naming of its solutions.

### Fit the page

The step column is about 870 px wide on a 1280 px screen. A display formula or code line
wider than that is cut off, with no error from the build: the later parts of a formula
step can be entirely invisible. Budget:

- **A formula step, all parts together: about 45 characters of typeset maths**, fewer
  with sums or fractions carrying limits (`\sum_{i \in C_g}`, `\frac{1}{n_g}`) or
  underbraces. Too long: split it into two formula steps (one equation each), or move
  the side condition or the companion equation into the caption. The same budget holds
  for each derivation line and each `$$…$$`.
- **Code: at most 70 characters per line.** Put long comments on their own line and
  break long expressions inside parentheses.
- **Viz captions: at most 4 lines.** The widget fills most of the screen and the caption
  sits under it. First sentence: what to press; then what to notice. Longer explanation
  goes in the text step before the viz.

## 4. Widgets

A `viz` step mounts one widget from `src/forge/assets/widgets/` of the exam-forge plugin
(`${CLAUDE_PLUGIN_ROOT}/src/forge/assets/widgets`; `<widgets>` below). `params` are
merged over the widget's `defaults` (in `<name>.js`); keys listed as `required` in
`<name>.json` must be given. Read `<name>.js` (`defaults`, `validate`, `mount`) before
using a widget you have not used yet.

Every widget's own text (buttons, legends, readouts) follows the lecture's `lang`:
English or French; any other language shows English. The word params replace some of
those words, and the axis titles, in any language.

| widget | required | main optional params | → presses | Space | word params |
|---|---|---|---|---|---|
| `histogram` | `data` | `bins` (1-100), `xLabel`, `yLabel` | none | regrow bars | `xLabel`, `yLabel` |
| `boxplot` | `groups` `[{label, values}]` (label ≤ 10 characters, longer is clipped) | `xLabel`, `captions` (exactly 5) | 4 stages: points, median, box, whiskers, outliers | play stages | `xLabel` |
| `discrete-law` | `values` (distinct), `probs` (sum 1 ± 1e-6) | `xLabel`, `editable` | 2: E, then V | play | `xLabel` |
| `contingency-simpson` | `strata` (≥ 2) `[{label, a: {success, total}, b: {…}}]` | `labels {a, b}`, `yLabel` | 2: per stratum, pooled | play | `labels {a, b}`, `yLabel` |
| `scatter-regression` | `points` `[[x, y]…]` | `xLabel`, `yLabel`, `showResiduals` | none | animated refit (points are draggable) | `xLabel`, `yLabel` |
| `kmeans-stepper` | `k` (2-5) | `points` `[[x, y]…]` or `n` (≤ 500) + `seed`; `seed` also draws the k initial centres among the points; `steps` | `steps` presses, each one assignment **or** one update | run to convergence | `labels {step, play, pause, reset, iter, cluster}` |
| `dichotomy` | `f`, `a`, `b` (f(a)·f(b) < 0) | `steps` (1-30) | one halving each | play | `labels {step, play, pause, reset, width}` |
| `newton-stepper` | `f`, `x0` | `mode` `"root"`/`"min"`, `df`, `d2f`, `steps` (1-20), `xmin`/`xmax` | one iteration each | play | `labels {step, play, pause, reset, model}` |
| `gradient-descent` | `f` (in x, or x and y), `x0` (number or `[x, y]`) | `gamma`, `gammaMax`, `steps` (1-100), `df`, `xmin`…`ymax` | one iteration each | play; γ slider | `labels {step, play, pause, reset, gamma, diverges, levels, path}` |
| `pdf-cdf-quantile` | `dist` `normal`/`exponential`/`uniform` | `mu`, `sigma`, `lambda`, `a`, `b`, `p` (0-1) | none | sweep p | `labels {play, pause, dist, p, normal, exponential, uniform}` |
| `likelihood-curve` | `family` `bernoulli`/`poisson`/`normal` | `n`, `nMax` (≤ 2000), `theta`, `seed`, `yDrop` | none | grow n | none |
| `monte-carlo` | `fn` `quarter-circle`/`square`/`sine`/`exp` | `n`, `nMax`, `seed`, `estimator` `hit`/`mean` | none | throw darts | none |
| `logistic-threshold` | `a`, `b` (sliders: a ∈ [−20, 20], b ∈ [−4, 4]) | `threshold`, `n`, `seed`, `trueA`, `trueB`, `xMin`, `xMax` (data simulated from trueA, trueB) | none | slide (a, b) to the maximum-likelihood fit of the simulated data | none |
| `confusion-matrix` | `tp`, `fp`, `fn`, `tn` | `labels [positive, negative]`, `rowTitle` (true class, rows), `colTitle` (prediction, columns), `seed` | none | replay the tally | `labels`, `rowTitle`, `colTitle` |
| `cross-validation` | `n` (6-200), `p` (0-1) | `mode` `holdout`/`kfold`, `reps`, `folds`, `k` (k-NN neighbours, 1-15), `seed` | none | play the splits | none |

Expressions (`f`, `df`, `d2f`) are strings in `x` (and `y`): `+ - * / ^`, parentheses,
`sin cos tan exp log ln sqrt abs …`, constants `pi`, `e`. No implicit product: `2*x`.

How to use them well:

- **Parameterise for the lesson, not the defaults.** Use the course's own numbers when
  the widget can take them (the slides' running example, the sheet's exercise points,
  the correction's estimates or counts). Simulated data is fine when the course data is
  not available: the caption says so (in the course language) and what the data
  mimics.
- **Choose seeds by computation.** Load the widget's `math` in Node (below) and try
  seeds until the run shows what you want: initial centres that are the sheet's, a
  bad local minimum next to a good one, a fit close to the exam's estimates.
- **Quote what the widget shows.** Every number a caption quotes comes from running the
  widget's `math` on the same params. Know what its readout means: `kmeans-stepper`
  shows the within-cluster dispersion of the current partition **at that partition's
  own centroids**, so after an assignment it is not the criterion at the old centres
  that a hand computation lists.
- **→ presses come first.** On a viz step, → advances the widget's own steps before
  the lecture moves on (`steps` presses for the steppers). Keep `steps` to what the
  lesson needs, e.g. the exact number of half-iterations to convergence; say in the
  caption what each press does.
- **A lecture in neither English nor French:** the widgets show English. Pass the word
  params in the course language where the widget has them; the caption translates the
  remaining English words the student must read (legend, readout, phase).
- One widget per idea. Two viz steps in a row (same data, two parameter values) teach a
  contrast well: two initialisations, raw vs standardised data, a small vs a large k.

### Validate widget params before building

`forge lecture build` checks only the `required` keys. The widget's own `validate()`
runs in the browser, where a bad value shows an error box instead of the widget. Run
it in Node first:

```bash
cat > <scratch>/check_widgets.mjs <<'EOF'
// node check_widgets.mjs <lecture.json> <widgets dir>
import { readFileSync } from "node:fs";
import vm from "node:vm";
const [lecturePath, dir] = process.argv.slice(2);
const load = (name) => {
  const reg = {};
  vm.runInContext(readFileSync(`${dir}/${name}.js`, "utf8"),
    vm.createContext({ ForgeWidgets: { register: (n, d) => { reg[n] = d; } }, Math, console }));
  return reg[name];
};
let bad = 0;
JSON.parse(readFileSync(lecturePath, "utf8")).steps.forEach((s, i) => {
  if (s.type !== "viz") return;
  const w = load(s.widget);
  try { w.validate?.({ ...w.defaults, ...s.params }); }
  catch (e) { bad++; console.log(`step ${i} (${s.widget}): ${e.message}`); }
});
console.log(bad ? `${bad} invalid viz step(s)` : "widgets OK");
process.exit(bad ? 1 : 0);
EOF
node <scratch>/check_widgets.mjs <lecture dir>/lecture.json <widgets>
```

The same `load(name).math` gives the widget's pure functions (e.g. `kmeans-stepper`:
`mulberry32`, `initCenters`, `assign`, `update`, `dintra`, `dtotal`;
`logistic-threshold`: `makeData`, `fit`) for choosing seeds and checking the numbers your
caption quotes. `kmeans-stepper` draws its initial centres with
`initCenters(points, k, mulberry32(seed + 1))`.

## 5. Build until clean

```bash
node <scratch>/check_widgets.mjs <lecture dir>/lecture.json <widgets>
forge lecture build <lecture dir>
grep -c 'src="http\|href="http' <lecture dir>/index.html   # must print 0
grep -c '</span>\$' <lecture dir>/index.html                # must print 0 (a $$ block inside a paragraph)
```

`forge lecture build` names the failing step by its **0-based** index in `steps`
(the page's `#N` address is 1-based). Fix and re-run until it prints the path of
`index.html` and exits 0.

**Then check names and slide refs.** Write `<scratch>/people.txt`: every person
connected with the course that the docs you read name (teachers and authors on deck
title pages and footers, students in lab header cells), one per line; it stays in
`<scratch>`. The script prints any of them the lecture names, and any
`<doc-id> p. N` or `<doc-id> pp. N-M` ref (both ends of a range) whose page that slides
doc does not keep: a mistyped page, or an overlay build instead of the full slide. A
ref it cannot map to a doc kept page by page (a correction, a wording without the doc
id) is skipped: check those against the blueprint refs by eye. Otherwise it prints
`sources OK`.

```bash
cat > <scratch>/check_sources.py <<'EOF'
# python3 check_sources.py <course> <lecture.json> <people.txt>
import re, sys
from pathlib import Path
course, lecture, people = sys.argv[1:4]
docs, text = Path(course) / "sources" / "docs", Path(lecture).read_text("utf-8")
bad = [f"names a person: {name}" for name in Path(people).read_text("utf-8").split("\n")
       if name.strip() and re.search(rf"\b{re.escape(name.strip())}\b", text, re.I)]
missing = set()
refs = r"([A-Za-z0-9][\w.-]*),? pp?\.\s*(\d+)(?:\s*[-–]\s*(\d+))?"
for doc, first, last in set(re.findall(refs, text)):
    path = docs / f"{doc}.txt"
    pages = path.read_text("utf-8") if path.is_file() else ""
    if "--- page " not in pages:
        continue  # not a doc id, or a doc not kept page by page
    missing |= {(doc, p) for p in (first, last) if p and f"--- page {p} ---" not in pages}
bad += [f"cites a page its doc does not keep: {d} p. {p}" for d, p in sorted(missing)]
print("\n".join(bad) or "sources OK")
sys.exit(1 if bad else 0)
EOF
python3 <scratch>/check_sources.py <course> <lecture dir>/lecture.json <scratch>/people.txt
```

**Then check the page in a browser.** The build cannot see a formula that is too wide,
a clipped label or a widget that throws. With Chromium installed, run this script
(Node 22 or later): it steps through the lecture with →, presses Space on each viz
step, screenshots every state into `<scratch>/shots/` (`s12-2.png` = step 12, fragment
2; `-space` after Space), and prints too-wide blocks, KaTeX and widget errors, console
errors, or `page OK`.

```bash
cat > <scratch>/check_page.mjs <<'EOF'
// node check_page.mjs <index.html> <shots dir>   (Node >= 22, Chromium; CHROME=<path> to override)
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import path from "node:path";
const [file, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const port = 9300 + Math.floor(Math.random() * 500), sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chrome = spawn(process.env.CHROME || "chromium", ["--headless=new", `--remote-debugging-port=${port}`,
  `--user-data-dir=${mkdtempSync(path.join(out, "profile-"))}`, "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
let tabs; for (let i = 0; i < 50 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); } catch { await sleep(200); } }
const ws = new WebSocket(tabs.find((t) => t.type === "page").webSocketDebuggerUrl);
await new Promise((r) => ws.addEventListener("open", r));
let id = 0; const wait = new Map(), events = [], problems = [];
ws.addEventListener("message", ({ data }) => {
  const m = JSON.parse(data);
  if (m.id) return wait.get(m.id)?.(m.result);
  if (m.method === "Runtime.exceptionThrown") events.push("exception: " + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
  if (m.method === "Runtime.consoleAPICalled" && /error|warn/.test(m.params.type)) events.push(`console.${m.params.type}: ` + m.params.args.map((a) => a.value ?? a.description).join(" "));
  if (m.method === "Log.entryAdded" && m.params.entry.level !== "verbose") events.push(`log: ${m.params.entry.text}`);
});
const send = (method, params = {}) => new Promise((r) => { wait.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
const key = async (key, code, k) => { for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key, code, windowsVirtualKeyCode: k }); };
const shot = async (name) => writeFileSync(path.join(out, name + ".png"), Buffer.from((await send("Page.captureScreenshot")).data, "base64"));
const state = async () => (await send("Runtime.evaluate", { returnByValue: true, expression: `({
  hash: location.hash, viz: !!document.querySelector('#stage .step-viz'), last: document.getElementById('next').disabled,
  bad: [...document.querySelectorAll('#stage .plate, #stage .katex-display, #stage pre, #stage table')]
         .filter((e) => e.scrollWidth > e.clientWidth + 2).map((e) => 'too wide: ' + (e.className || e.tagName))
       .concat([...document.querySelectorAll('#stage .katex-error, #stage .viz-error')].map((e) => 'error: ' + e.textContent.slice(0, 80))) })` })).result.value;
await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: "file://" + path.resolve(file) }); await sleep(1500);
const name = (h) => "s" + h.slice(1).replace(".", "-");
const played = new Set();
for (let st = await state(), n = 0; n < 1000; n++) {
  for (const b of st.bad) problems.push(`${st.hash} ${b}`);
  await shot(name(st.hash));
  const step = st.hash.split(".")[0];
  if (st.viz && !played.has(step)) {
    played.add(step); await key(" ", "Space", 32); await sleep(2500);
    const after = await state();
    if (after.hash === st.hash) { await shot(name(st.hash) + "-space"); await key(" ", "Space", 32); await sleep(300); }
  }
  if (st.last) break;
  const before = st.hash; await key("ArrowRight", "ArrowRight", 39); await sleep(st.viz ? 900 : 300);
  st = await state();
  if (st.hash === before) { problems.push(`${before} → does not advance`); break; }
}
console.log([...new Set(problems)].concat(events).join("\n") || "page OK");
ws.close(); chrome.kill(); process.exit(0);
EOF
node <scratch>/check_page.mjs <lecture dir>/index.html <scratch>/shots
```

With another browser tool, do the same by hand. Either way, **look at the
screenshots**: at least the last state of every formula, derivation, table, code and
exam step, and every viz step before and after Space. Check that the widget draws and
moves, its labels are readable and not clipped, and the caption matches what it shows.
Fix, rebuild and re-check until the script prints `page OK` and the screenshots look
right.

## 6. Report

Tell the user: the lecture path, the number of steps by type, the widgets used, the
exam items used, the doc ids read, the checks run and their result, any source error
you corrected (slide error with its page, sheet typo, wrong official solution), the
patterns taught outside this year's slides and the `slides` patterns given an exam
step, the out-of-scope topics left out, and anything you could not cover.

## Common mistakes

| Mistake | Fix |
|---|---|
| A value copied from extracted text (`x` for `x̄`, `2n` for `2^n`, a garbled sum) | Recompute every number in Python |
| A proof summarised in one line | One derivation line per move, each with `why_md` |
| A formula shown whole | 2-4 parts, one idea each |
| A formula wider than the page (later parts invisible) | About 45 typeset characters per formula step; split it, side conditions to the caption |
| `\\` used to break a long formula | It does not break inside a part: split into two formula steps |
| Formula part with `\left(` in one part and `\right)` in the next | Each part a complete TeX expression |
| `$$…$$` inside a paragraph or list item without blank lines | Its own paragraph; `grep -c '</span>\$'` prints 0 |
| `\displaystyle` sums in inline maths | `$$…$$` on its own line |
| `\|x\|` in a Markdown table cell | `\lVert x\rVert` |
| `$` in a `title` or exam `source` | Plain text; Unicode symbols |
| Code lines longer than 70 characters | Comment on its own line, break inside parentheses |
| Viz caption of 8 lines, instructions at the end | What to press first, at most 4 lines, explanation in the step before |
| Boxplot group labels longer than 10 characters | Short labels ("Wind, Y=0"), details in the caption |
| Official solution copied with its bug | Fix it and say what was wrong |
| Reference code taken from a `statement` lab doc | `solution`, then `student` docs |
| Widget left on its defaults | The course's numbers, or simulated data that mimics them, seeds chosen by computation |
| Caption quoting a number the widget does not show | Run the widget's `math` on the same params |
| Widget params that build but fail in the browser | `check_widgets.mjs` before `forge lecture build` |
| `steps: 20` on a stepper: the student presses → twenty times to leave | Only the presses the lesson needs |
| Build passes, page never opened | `check_page.mjs`, then look at the screenshots |
| Exam step without the data it needs | Restate the data in `prompt_md` |
| Exam answer revealed in one block | 2-6 `steps_md`, one move each |
| Topic outside the sheets presented as if a sheet covered it | `source_note` says so; standard material flagged in the step |
| Personal data from a lab doc's header cell | Never quoted |
| A teacher's name or a slide footer copied into a step | Never; cite the slide by its ref, `check_sources.py` prints `sources OK` |
| A theorem's or a test's eponym avoided as if it were a person's name | Names attached to the mathematics are fine; only people connected with the course are never named |
| Slide refs in another wording than the blueprint's `refs` | The blueprint refs' wording; `<doc-id> p. N` only when no ref cites the deck |
| Lecture in the sheet's order, on a textbook example, while the chapter has a deck | The slides' order and running examples, same data, numbers recomputed |
| A formula taken from a slide's raw text (minus sign lost, Greek garbled) | The transcript block; without one, render the page at `-r 130` and read it |
| A transcribed proof used as read | Re-derive every line, recompute every number |
| A slide error copied, or fixed without a word | Correct statement, plus one line naming what the slide prints and its page |
| Symbols from the sheet or a past paper where the chapter's `notation` differs | The chapter's `notation` everywhere |
| An out-of-scope topic taught in full | At most one line saying it is outside this year's syllabus |
| An `in_slides: false` pattern mixed into the slides' sections | Its own part, titled with the past papers that ask it |
| A `slides` pattern left out because no paper asks it | One exam-style step, marked "taught this year, not asked yet" in the course language |
| A lecture built from the recap deck | The recap deck only links chapters; the chapter's own docs are the sources |
