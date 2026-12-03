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

**Output:** `<course>/../lectures/NN-<slug>/lecture.json`, `index.html` and `NOTES.md`,
where `NN` is the two-digit chapter number and `<slug>` a short kebab-case name of the
topic (e.g. `03-linear-regression`).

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
  the lecture's `lang`). Widget labels too: every widget takes `labels` for every word
  and symbol it prints (section 4).
- **One notation:** the chapter's `notation` (blueprint) wins wherever the sources
  differ: sheet, corrections, labs, textbook. Without it, the slides' notation when the
  chapter has a deck, then the sheet's. The exam is written in this year's symbols; a
  second set is one more thing to learn.
- **Every number is recomputed.** Extracted PDF text garbles maths (lost bars, hats,
  exponents, fractions split over lines, wrong sums; on slides, dropped minus signs and
  garbled Greek letters too). Recompute every value you show with Python before writing
  it. When a source is wrong, show the right value.
- **A recomputed number that differs from a slide:** show both, the slide's value as
  printed (with its ref) and the recomputed one. State a cause only when you verified
  it: "rounding" only if a rounding you ran reproduces the slide's value, "a typo" only
  if the rendered page shows the digits you name. Otherwise say only that they differ.
- **Slide maths is trusted only after re-deriving** (section 1, "Reading maths off a
  slide"). A transcript block beats the page's raw text, the rendered page settles any
  doubt, and a transcript is still a reading of a picture: every transcribed proof line
  is re-derived and every number recomputed before it reaches the lecture.
- **Official solutions can be wrong.** The blueprint pitfalls flag known bugs in the
  corrections (wrong counts, globals used instead of parameters, typos). Never reproduce
  a bug: show the corrected answer and say in one line what the official one got wrong.
- **Slides can be wrong too.** A transcript flags a known slip with
  `% slide error: <the correct line>`; re-deriving finds others. Before calling anything
  an error, render the page (section 1) and read it there: extracted text has produced
  false errata. Teach the correct statement and say in one line, with the slide's ref
  (section 2), what the slide prints: the student rereading the deck is then not
  confused by the difference. Every error goes in `NOTES.md` (section 6).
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
against this list. Typical size: 35 to 50 steps; a chapter with a large deck (50 kept
pages or more) may run to about 75. Each step fits the screen (section 3, "Fit the
page"): a long example or exam solution becomes two steps, not one tall one.

| # | Part | Steps |
|---|---|---|
| 1 | Title | one `title` step: chapter title, one-line subtitle saying what the student will be able to do |
| 2 | Intuition | 1-2 `text` `intuition` steps on the slides' running example: the question it asks, the idea of the answer, before any formula. Say how much of the exam the chapter weighs (below) |
| 3 | Sections, in the slides' order | per definition: `text` `definition` (notation, in words) then a `formula` step that builds it part by part; per proof: a `derivation`; per property: `text` `property` (statement) then its `derivation`; an `example` on real numbers (the slides' running examples first, then sheet exercises, correction data); a `viz` step wherever a widget makes the idea visible |
| 4 | Not in this year's slides | one part per `in_slides: false` pattern (below), after the deck's sections and before the traps and the past exams |
| 5 | Traps | `trap` steps covering **every** pitfall of the chapter's in-scope patterns (group 2-3 related ones per step) plus the slides' and the sheet's own warnings |
| 6 | Past exams | 3-5 `exam` steps from real occurrences, then one per `slides` pattern (below) |
| 7 | Summary | one `text` `summary` step: the formulas and rules to know by heart, with equation numbers or slide refs |

Traps may also sit right after the step they concern; the trap part then holds the rest.

**Exam weight.** Count it from the blueprint, the way it gives it. Patterns carry their
`occurrences` per paper and exercise, not per chapter: count the distinct papers and the
items in which the chapter's patterns occur, and say that (e.g. "asked in 5 of the 6
papers, 9 questions"). Give a share of the marks only when the blueprint gives the
points of those items; never turn a count of exercises into a percentage of the exam.

**A topic only in the revision sheet** (no slide, no pattern, no past exam): leave it
out. When a slide or a pattern cannot be understood without it, give it one short step
marked as an addition (citation forms, below) with the sheet's section in the title.
The report names the sheet topics left out.

**Out of scope.** A topic in the chapter's `out_of_scope`, or a pattern with
`out_of_scope: true`, gets at most one line saying it is outside this year's syllabus,
in the step where the slides mark it or in the summary: no step of its own, no trap, no
exam step. The student's time goes to what the exam can ask.

**Not in this year's slides.** An in-scope pattern with `in_slides: false` is asked by
the past papers but taught by no slide of this year's deck. It gets its own part after
the deck's sections and before the traps and the past exams, so the student does not
look for it in the deck. The part opens with a `text` `intuition` step whose title says
where it comes from, the past papers that ask it (in the course language, e.g.
`Asked in the 2023 and 2025 finals: paired t-test`), then the usual definition,
derivation and example steps, built from the sheet when it covers the skill and from
the corrections, in the chapter's notation. Each step of the part ends its title with
the papers instead of a slide ref (`Paired t-test · 2023 and 2025 finals`): no slide
ref appears in the part, since no slide teaches it.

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
ask the chapter's other patterns. `source` = the slide ref, an em dash, then the marker
"taught this year, not asked yet" translated into the lecture's language, e.g.
`Lecture 3, slide p. 18 — taught this year, not asked yet`: the page labels every exam
step as a past exam, and the marker tells the student no paper has asked this one.

### What each step type must contain

A step built from a slide ends its title with the slide's ref (`… · Lecture 3, slide
p. 12`), so the student can find the slide again. **Write a slide ref in the same
wording as the blueprint's pattern `refs` that cite that deck**: the deck's name and the
word for a slide exactly as they write them (`Lecture 3, slide p. 12` in an English
blueprint, `Cours 3, diapo p. 12` in a French one); the student meets those refs
elsewhere (the blueprint, the exam corrections), and one wording maps to one slide.
Only when no pattern ref cites the deck, use the doc id as the name (`ch03-slides
p. 12`). `forge lecture check` resolves every ref written in these forms to a page the
pack keeps (section 5):

| Cite | Form (English blueprint wording) |
|---|---|
| one page | `Lecture 3, slide p. 12` |
| a run of pages | `Lecture 3, slides pp. 12-14` (the plural word) |
| several pages | `Lecture 3, slides pp. 4, 7, 12-14` |
| the recap deck | its name as the blueprint's refs write it, same forms (`Review, slide p. 6`); the doc id when no ref names it |
| inside the chapter's own prose | `slide p. 12` alone means the chapter's own deck; titles, exam `source` and `source_note` always name the deck |
| a worked item on a slide topic never examined | exam `source` = the ref, ` — `, then "taught this year, not asked yet" in the lecture's language |
| pages in a summary table | a column titled with the deck and the plural word (`Lecture 3, slides`) holding bare page numbers (`12`, `12-14`, `4, 7`); `—` where no slide applies |
| a step no slide page supports | the title ends with "addition" in the lecture's language (`Bias of the plug-in variance · addition`) instead of a slide ref |
| a proof of a result the slides only state | allowed: the derivation's title is marked as an addition, and its first `why_md` cites the page that states the result |

A ref names a page the deck keeps: an overlay build (a page dropped from
`sources/docs/<id>.txt` because the next page completes it) is cited by the full slide,
the next kept page. Every slide ref of the lecture uses these forms: titles, exam
`source`, slide errors, tables, `source_note`.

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
- **Viz:** see the widget section. The explanation goes in a `text` step just before
  the widget; the caption says only what Space and → do (2 lines at most).
- **Trap:** the wrong move as students write it, why it is wrong, the right move (with
  the formula or the code line). Bold the rule.
- **Exam:** `prompt_md` = the statement with its data; `steps_md` = the solution
  revealed one move at a time (2-6 entries), the last one the final answer in the form
  the correction expects (value with unit, code, sentence). Code in fenced blocks.
- **Summary:** a compact formula sheet (Markdown table or list), equation numbers or
  slide refs (a table's page column as above), plus the three most common exam traps.
  A summary over two screens tall becomes two steps (section 3, "Fit the page").

**Conventions that differ between sources** (rows or columns of a table, a sign, a
denominator n or n − 1, a parameterisation): show both, say which one the slides use,
and give advice the student can act on in the exam ("write on your answer sheet which
variable is in the rows"; "state the formula before the number"). "Confirm with your
instructor" never appears in the lecture: it goes in `NOTES.md` (section 6).

## 3. Write `lecture.json`

Generate it from a Python script in `<scratch>` (raw strings keep TeX backslashes
intact), then `json.dump(lecture, f, ensure_ascii=False, indent=1)` into the lecture
directory. Hand-written JSON with doubled backslashes is the first source of broken
maths.

```python
lecture = {
    "chapter": 3, "slug": "03-linear-regression", "title": "Linear regression",
    "lang": "en",  # course.yaml language
    "decimal": ".",  # "," when the course writes 0,5: the widgets' numbers follow it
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

`decimal` (top level, `"."` by default): the decimal separator of every number the
widgets print. Set it to `","` when the course writes `0,5`. It changes nothing else:
the numbers you write in the steps are written your way.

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

The step column is about 870 px wide on a 1280 px screen, and about 810 px at 1024 px
(where the step's kind goes above it). A display formula or code line wider than that
is cut off, with no error from the build: the later parts of a formula
step can be entirely invisible. Budget:

- **A formula step, all parts together: about 45 characters of typeset maths**, fewer
  with sums or fractions carrying limits (`\sum_{i \in C_g}`, `\frac{1}{n_g}`) or
  underbraces. Too long: split it into two formula steps (one equation each), or move
  the side condition or the companion equation into the caption. The same budget holds
  for each derivation line and each `$$…$$`.
- **Code: at most 70 characters per line.** Put long comments on their own line and
  break long expressions inside parentheses.
- **Viz captions: at most 2 lines**, saying what Space and → do. To keep the widget on
  screen the page shrinks its drawing, never below 0.75 of its size nor below 10 px of
  text; from 1100 px of width it puts the widget's controls beside the drawing and the
  caption under the drawing or under the controls. What still does not fit scrolls.
  Every line of caption is drawing lost: what to notice goes in the `text` step before
  the viz.
- **One screen per step; more than two is an error to fix.** A step between one and
  two screens tall scrolls: → (↓, Space, the next button) first scrolls the rest into
  view, with a ↓ cue at the bottom edge and after the step counter, then moves on.
  `forge lecture check` counts those steps in a NOTE per screen size. Over two screens
  it prints a WARNING per step and size, with how far content runs below the fold and
  the first element below it. Split a step when it is **over two screens tall** at
  1280×900 or at 1024×700, **or when a result and its use would fall on different
  screens** (a value worked out at the top and used at the bottom, a table and the
  question that reads it). Below two screens and with the result next to its use,
  leave it: the scroll and its cue do the work.

  How to split, so that each part reads on its own:

  - **Text**: at a paragraph between two ideas, never inside a paragraph. Each part
    keeps the step's `kind`; the second's title says what it adds ("Variance: the
    computation" after "Variance: the definition"), not "(continued)".
  - **A list**: by groups of items that belong together, each group its own step with
    the sentence that introduces it repeated in short. A numbered list goes on with its
    numbers (`4.` starts the second part at 4).
  - **Code**: at a function or a block, never inside one; at most about 25 lines a
    step. The second part's text names what it uses from the first ("`knn` from the
    previous step").
  - **A derivation**: two `derivation` steps, cut after a line that closes a move. The
    second's first line restates the equation the first ended on, its `why_md`
    "previous step", so every line it adds has its starting point on screen.
  - **A summary table**: by rows, into two tables with the same header, each its own
    `summary` step titled for its rows ("Discrete laws", "Continuous laws"); a table
    too wide for the column splits by columns, the first column (the names) kept in
    both.
  - **An exam step**: the first part keeps the statement and data with the first
    questions and their solution moves. The second part's `prompt_md` holds **one line
    recalling the item and the result reached**, then the remaining questions with the
    data they need: `*2024 final, Q2 (continued).* From (a), $\hat p = 0.32$.` and
    then (b) and (c). Its `source` is the same item; its `steps_md` go on from there.

## 4. Widgets

A `viz` step mounts one widget from `src/forge/assets/widgets/` of the exam-forge plugin
(`${CLAUDE_PLUGIN_ROOT}/src/forge/assets/widgets`; `<widgets>` below). `params` are
merged over the widget's `defaults` (in `<name>.js`); keys listed as `required` in
`<name>.json` must be given. Read `<name>.js` (`defaults`, `validate`, `mount`) before
using a widget you have not used yet.

Every widget's own text (buttons, legends, axis titles, readouts, the symbols on the
curve) follows the lecture's `lang`: English or French; any other language shows
English. **`labels` renames any of it**: every word and symbol a widget prints is a key
of the `en` table in `STRINGS` of `<name>.js`. A value may hold `{name}` slots: another
label (a symbol inside a sentence, as `"{f}({x})"`) or a value the widget fills in (the
table's own defaults show which). An unknown key fails `forge lecture check` with the
list of valid keys. Every number a widget prints uses the lecture's `decimal`.

| widget | required | main optional params | → presses | Space | symbol labels (beside the words) |
|---|---|---|---|---|---|
| `histogram` | `data` | `bins` (1-100) | none | regrow bars | `xLabel`, `yLabel`, `density` |
| `boxplot` | `groups` `[{label, values}]` | `captions` (exactly 5, = `labels.caption0`-`4`) | 4 stages: points, median, box, whiskers, outliers | play stages | `xLabel`, `q1`, `median`, `q3`, `iqr`, `med` |
| `discrete-law` | `values` (distinct), `probs` (sum 1 ± 1e-6) | `editable` | 2: E, then V | play | `X`, `x`, `p`, `P`, `E`, `V`, `sigma`, `xLabel`, `yLabel` |
| `contingency-simpson` | `strata` (≥ 2) `[{label, a: {success, total}, b: {…}}]` | | 2: per stratum, pooled | play | `a`, `b` (the groups), `yLabel`, `pooled` |
| `scatter-regression` | `points` `[[x, y]…]` | `showResiduals` | none | animated refit (points are draggable) | `x`, `y`, `yhat`, `slope`, `intercept`, `eq`, `R2`, `SSE`, `SST`, `xLabel`, `yLabel` |
| `kmeans-stepper` | `k` (2-5) | `points` `[[x, y]…]` or `n` (≤ 500) + `seed`; `seed` also draws the k initial centres among the points; `steps` | `steps` presses, each one assignment **or** one update | run to convergence | `dIntra`, `dTotal`, `iter`, `cluster` |
| `dichotomy` | `f`, `a`, `b` (f(a)·f(b) < 0) | `steps` (1-30) | one halving each | play | `a`, `b`, `m`, `f`, `n` |
| `newton-stepper` | `f`, `x0` | `mode` `"root"`/`"min"`, `df`, `d2f`, `steps` (1-20), `xmin`/`xmax` | one iteration each | play | `f`, `x`, `xk` (`"{x}_{i}"`), `xMark`, `tangent`, `quad` |
| `gradient-descent` | `f` (in x, or x and y), `x0` (number or `[x, y]`) | `gamma`, `gammaMax`, `steps` (1-100), `df`, `xmin`…`ymax` | one iteration each | play; γ slider | `f`, `x`, `k`, `gamma`, `levels`, `path` |
| `pdf-cdf-quantile` | `dist` `normal`/`exponential`/`uniform` | `mu`, `sigma`, `lambda`, `a`, `b`, `p` (0-1) | none | sweep p | `p`, `q`, `x`, `X`, `f`, `F`, `P` |
| `likelihood-curve` | `family` `bernoulli`/`poisson`/`normal` | `n`, `nMax` (≤ 2000), `theta`, `seed`, `yDrop` | none | grow n | `p`, `lambda`, `mu` (the parameter), `hat`, `ell`, `n` |
| `monte-carlo` | `fn` `quarter-circle`/`square`/`sine`/`exp` | `n`, `nMax`, `seed`, `estimator` `hit`/`mean` | none | throw darts | `theta`, `thetaHat`, `sigmaHat`, `g`, `u`, `U`, `n` |
| `logistic-threshold` | `a`, `b` (sliders: a ∈ [−20, 20], b ∈ [−4, 4]) | `threshold`, `n`, `seed`, `trueA`, `trueB`, `xMin`, `xMax` (data simulated from trueA, trueB) | none | slide (a, b) to the maximum-likelihood fit of the simulated data | `pi`, `x`, `a`, `b`, `P`, `Y`, `xStar` |
| `confusion-matrix` | `tp`, `fp`, `fn`, `tn` | `seed`; `labels` may also be `[positive, negative]` | none | replay the tally | `pos`, `neg`, `rowTitle` (the true class, rows), `colTitle` (the prediction, columns), `TP`, `FP`, `FN`, `TN` |
| `cross-validation` | `n` (6-200), `p` (0-1) | `mode` `holdout`/`kfold`, `reps`, `folds`, `k` (k-NN neighbours, 1-15), `seed` | none | play the splits | `p`, `train`, `test`, `fold`, `rep` |

The older word params still work and mean the same label: `xLabel`, `yLabel`,
`captions`, `rowTitle`, `colTitle`.

**A symbol a widget prints is the chapter's symbol, and is introduced first.** Rename
every symbol the widget shows to the chapter's `notation` (e.g. `"labels": {"p": "u"}`
when the course writes the order of a quantile u, `"yhat": "ỹ"` when it writes fitted
values with a tilde), and make sure a `text` or `formula` step before the viz has
introduced each symbol and term the widget prints (σ, a quantile, a model): the student
meets nothing on a widget for the first time.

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
- **A lecture in neither English nor French:** the widgets show English. Pass every
  `labels` key the step shows, in the course language.
- One widget per idea. Two viz steps in a row (same data, two parameter values) teach a
  contrast well: two initialisations, raw vs standardised data, a small vs a large k.

### The widget's maths in Node

`forge lecture build` checks only the `required` keys; `forge lecture check` runs each
widget's own `validate()` (section 5). To choose seeds and check the numbers a caption
quotes, load the widget's pure functions in Node:

```javascript
// node --input-type=module -e '…' (or a .mjs file in <scratch>)
import { readFileSync } from "node:fs";
import vm from "node:vm";
const load = (dir, name) => {
  const reg = {};
  vm.runInContext(readFileSync(`${dir}/${name}.js`, "utf8"),
    vm.createContext({ ForgeWidgets: { register: (n, d) => { reg[n] = d; } }, Math, console }));
  return reg[name];
};
const { math } = load("<widgets>", "kmeans-stepper");
```

`math` holds e.g. for `kmeans-stepper`: `mulberry32`, `initCenters`, `assign`, `update`,
`dintra`, `dtotal`; for `logistic-threshold`: `makeData`, `fit`. `kmeans-stepper` draws
its initial centres with `initCenters(points, k, mulberry32(seed + 1))`.

## 5. Build and check until clean

Write `<scratch>/people.txt` first: every person connected with the course that the
docs you read name (teachers and authors on deck title pages and footers, students in
lab header cells), one per line; it stays in `<scratch>`. Then:

```bash
forge lecture build <lecture dir>
forge lecture check <lecture dir> --people <scratch>/people.txt --shots <scratch>/shots
```

`forge lecture build` ends with `built <path of index.html>`. It names a failing step by
its **0-based** index in `steps`; everything `forge lecture check` prints uses the step
number of the page address (1-based, `#12` = step 12). `check` finds the course pack at
`<lecture dir>/../../course`; give `--course <dir>` when it is elsewhere. It prints one
line per check, then the warnings:

```text
widgets OK
sources OK
refs OK
links OK
page OK
```

- `widgets`: every viz step through its widget's `validate()` with the lecture's `lang`
  and `decimal`: bad values, unknown `labels` keys (with the valid ones).
- `sources`: no person of `people.txt` is named anywhere in the lecture, widget params
  included.
- `refs`: every slide ref in the forms of section 2 names a deck of the pack and a page
  it keeps; an overlay build is reported with the page to cite instead.
- `links`: no `http`, no network `src`/`href`, no `$$` inside a paragraph, and an
  `index.html` built from this `lecture.json`.
- `page`: a headless Chromium (`CHROME=<path>` to choose one) steps through the page with
  → at 1280×900 and at 1024×700 (`--size WxH`, repeatable, to choose others), presses
  Space on each viz step, saves a screenshot of every state in `--shots`, one folder per
  size (`1280x900/s12-2.png` = step 12, fragment 2; `-down1` after the first scroll of
  a tall step; `-space` after Space), and fails on too-wide formulas, tables or code,
  KaTeX errors, widget errors the `widgets` check did not give, console errors, and a
  step with content below the screen's edge but no ↓ cue. It prints NOTE lines (the
  sizes measured; per size, the steps between one and two screens tall, which scroll)
  and, per step and size, three defects as warnings, not failures:

  ```text
  NOTE: measured at 1280×900 and 1024×700
  NOTE: at 1024×700, 12 steps between one and two screens tall scroll with the ↓ cue: 3, 5, 8, …
  WARNING: step 23: content 940 px below the fold at 1280×900 (solution step 4 of 5), more than two screens: split it
  WARNING: step 9: label "Q3 5" crosses the drawing's right edge by 13 px at 1024×700
  WARNING: step 9: widget text "0.25" is 8.6 px on screen at 1024×700 (under 10 px)
  ```

A failing check prints `<check>: <problem>` lines instead of its OK line and the command
exits 1. **Done means all five lines OK, and every WARNING fixed or explained in
`NOTES.md`** (section 6: the step, and why it stays). A step over two screens is fixed
by splitting it (section 3, "Fit the page"); a clipped widget label by shorter labels or
other params; widget text under 10 px by a shorter caption or fewer controls shown, else
reported. The NOTE lines need no fix.

Then **look at the screenshots** in `1280x900/`: at least the last state of every formula,
derivation, table, code and exam step, every viz step before and after Space, and the
`-down` states of the steps that scroll; in `1024x700/`, every viz step and the steps a
WARNING names. Check that the
widget draws and moves, its labels are readable and in the chapter's notation, and the
caption matches what it shows. Fix, rebuild and re-check until the lines are OK and the
screenshots look right.

## 6. Report

Write `<lecture dir>/NOTES.md` for whoever maintains the lecture (the student never
sees it), with three separate tables, each `none` when empty:

1. **Errors in official material**: slides, revision sheet, official corrections and
   lab statements or solutions. | Doc and page or item | What it prints | Correct |
   How it was verified |. Each one is **verified on the rendered page** before it is
   listed (`pdftoppm`, section 1): extracted text has produced false errata. A claim
   taken from a student's copy of a lab (`meta.variant: student`) is not official
   material and is not listed here.
2. **Omissions and imprecisions** (not errors): a result stated without proof, a symbol
   used before its definition, a sloppy wording. | Doc and page | What | How the
   lecture handles it |.
3. **Conventions to confirm**: where the sources disagree or are silent (section 2,
   "Conventions that differ"): what to ask the instructor. | Topic | Slides | Other
   source | Lecture |.

Then the `forge lecture check` warnings that stay, one line each: the step and why.

Tell the user: the lecture path, the number of steps by type, the widgets used, the
exam items used, the doc ids read, the `forge lecture check` lines, any source error
you corrected (slide error with its page, sheet typo, wrong official solution), the
patterns taught outside this year's slides and the `slides` patterns given an exam
step, the out-of-scope topics and sheet-only topics left out, and anything you could
not cover.

## Common mistakes

| Mistake | Fix |
|---|---|
| A value copied from extracted text (`x` for `x̄`, `2n` for `2^n`, a garbled sum) | Recompute every number in Python |
| A proof summarised in one line | One derivation line per move, each with `why_md` |
| A formula shown whole | 2-4 parts, one idea each |
| A formula wider than the page (later parts invisible) | About 45 typeset characters per formula step; split it, side conditions to the caption |
| `\\` used to break a long formula | It does not break inside a part: split into two formula steps |
| Formula part with `\left(` in one part and `\right)` in the next | Each part a complete TeX expression |
| `$$…$$` inside a paragraph or list item without blank lines | Its own paragraph; `forge lecture check` prints `links OK` |
| `\displaystyle` sums in inline maths | `$$…$$` on its own line |
| `\|x\|` in a Markdown table cell | `\lVert x\rVert` |
| `$` in a `title` or exam `source` | Plain text; Unicode symbols |
| Code lines longer than 70 characters | Comment on its own line, break inside parentheses |
| Viz caption of 8 lines, instructions at the end | What Space and → do, at most 2 lines; the explanation in a text step before |
| A step over two screens tall, or a result split from its use | Split it (section 3, "Fit the page"); `forge lecture check` names the step and the element |
| A widget printing p, X or ŷ where the chapter writes u, Y or ỹ | `labels` in the chapter's notation, every symbol introduced before the viz step |
| Official solution copied with its bug | Fix it and say what was wrong |
| Reference code taken from a `statement` lab doc | `solution`, then `student` docs |
| Widget left on its defaults | The course's numbers, or simulated data that mimics them, seeds chosen by computation |
| Caption quoting a number the widget does not show | Run the widget's `math` on the same params |
| Widget params that build but fail in the browser | `forge lecture check` prints `widgets OK` |
| `steps: 20` on a stepper: the student presses → twenty times to leave | Only the presses the lesson needs |
| Build passes, page never opened | `forge lecture check --shots`, then look at the screenshots |
| Exam step without the data it needs | Restate the data in `prompt_md` |
| Exam answer revealed in one block | 2-6 `steps_md`, one move each |
| Topic outside the sheets presented as if a sheet covered it | `source_note` says so; standard material flagged in the step |
| Personal data from a lab doc's header cell | Never quoted |
| A teacher's name or a slide footer copied into a step | Never; cite the slide by its ref, `forge lecture check` prints `sources OK` |
| A theorem's or a test's eponym avoided as if it were a person's name | Names attached to the mathematics are fine; only people connected with the course are never named |
| Slide refs in another wording than the blueprint's `refs` | The blueprint refs' wording; `<doc-id> p. N` only when no ref cites the deck; `refs OK` |
| An overlay build cited (a page the deck does not keep) | The full slide, the page `refs` names |
| A step added with no slide behind it, titled like a slide step | Its title marked as an addition |
| A recomputed number that disagrees with a slide, explained by a guess ("rounding") | Both values, the slide's as printed; a cause only when verified |
| An erratum read off extracted text | Verified on the rendered page before it goes in `NOTES.md` |
| "Confirm with your instructor" in a step | Advice the student can act on in the exam; the question goes in `NOTES.md` |
| Exam weight given as a percentage the blueprint does not give | Papers and items counted from the patterns' occurrences |
| Lecture in the sheet's order, on a textbook example, while the chapter has a deck | The slides' order and running examples, same data, numbers recomputed |
| A formula taken from a slide's raw text (minus sign lost, Greek garbled) | The transcript block; without one, render the page at `-r 130` and read it |
| A transcribed proof used as read | Re-derive every line, recompute every number |
| A slide error copied, or fixed without a word | Correct statement, plus one line naming what the slide prints and its page |
| Symbols from the sheet or a past paper where the chapter's `notation` differs | The chapter's `notation` everywhere |
| An out-of-scope topic taught in full | At most one line saying it is outside this year's syllabus |
| An `in_slides: false` pattern mixed into the slides' sections | Its own part after the sections, before the traps, titled with the past papers that ask it |
| A `slides` pattern left out because no paper asks it | One exam-style step, marked "taught this year, not asked yet" in the course language |
| A lecture built from the recap deck | The recap deck only links chapters; the chapter's own docs are the sources |
