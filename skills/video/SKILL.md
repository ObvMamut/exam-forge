---
name: video
description: Use when the user wants a narrated video lecture (voice-over, animated maths, subtitles) on a chapter or topic of an exam-forge course pack, a recap video of the whole course, or wants an existing video's narration, timing, scenes or frames fixed and re-rendered.
---

# Narrated video lecture

## Overview

`/video <chapter>`: a 15–20 minute narrated chapter video in the style of 3Blue1Brown,
maths coloured by meaning, pictures moving as the voice explains, almost no text. `forge`
does voice, timings, rendering, subtitles, chapters and contact sheets; you teach and draw.

**Arguments:** `<chapter number | topic | recap> [--course <dir>]`. The course pack is
`course/` unless `--course` names another directory. A topic is matched against the
blueprint's chapter titles; ask if it matches none or several.

```
videos/                 # in the current directory
  voice.yaml            # the voice keys and the pace: settled on the course's first video
  pronunciation.yaml    # word -> how the voice must say it
  video_style.yaml      # the course's role table and decimal separator
  NN-slug/              # a chapter video (NN: chapter number, two digits); recap/ for the recap
    video.yaml  common.py  scenes.py (or scenes_a.py, scenes_b.py, …)       # you write these
    audio/  timings.json  render/  build/  frames/  lecture.mp4  lecture.srt  # forge writes these
```

**Words used below.** The *slides doc* and the *chapter doc* are the chapter's `doc_ids`
of kind `slides` (this year's deck) and `chapter` (the course's revision sheet).
*Sentence k* counts from 0 within its scene, as `tts`, `Lesson` cues and full-size frames
`NN.png` count. `<scratch>` is your scratchpad. *N* is the course's overall pace (step 0).
`tts` takes minutes to hours for a chapter, depending on the engine: run it in the background.

## Hard rules

- **Everything you write goes in `videos/`** (scratch files in `<scratch>`): a video is
  private course material, never copied into any git repository.
- **Never name a person connected with the course** (teachers, authors, students) nor
  copy a slide's title page or footer. Names of mathematics are fine (Bayes' rule).
- **One language** (`course.yaml` `language`) and **one notation**: the chapter's
  `notation` in the blueprint, then the slides doc's, then the chapter doc's.
- **Every number is recomputed in Python, every proof line re-derived** before it is said
  or drawn: extracted PDF text loses signs, bars, hats and exponents.
- **Sources can be wrong** (a `% slide error:` line, a flagged official solution, a line
  that does not re-derive): teach the correct form, say in one sentence what they print.
- **`forge video tts` always runs with its transcript check**: `--no-qc` is for hearing a
  sentence in scratch, never for a video someone will watch.
- **No report before every contact sheet is read** (step 7) and the review run (step 9).

## The look

**1. One moving picture carries each scene.** Decide what the viewer *sees change*
before writing a word; the narration describes it while it happens. Bad: three bullets
read aloud. Good: "the threshold slides right: one error area shrinks, the other grows".

**2. A formula never sits alone on black.** During a derivation or a computation the
picture it is about stays on screen at its final size (rule 3), beside or below the
formula, and each step changes it where it can (« t* ≈ 1,42 » appears, the threshold
slides to 1,42): a symbol is tied to a shape only while both are in sight.

**3. Sizes, checked on full-size frames** (step 7). The frame is 14.2 × 8 units; keep
0.5 unit from its edges. Every picture is placed before its scene's first sentence ends;
alone, a picture (or a group taken as one) fills 50–90 % of the width or 60–90 % of the
height. Text is `BODY` or `SMALL`, never smaller on screen (it blurs at 720p).
- *One formula size, set by the glyphs.* Every derivation line and result is `tex(...)`
  at its own size (font size 48, a third above `BODY`); a line wider than 85 % of the
  frame shrinks to fit, never below `BODY` (scale 0.75): split it instead (`eq`, worked
  example). Bad: « t* ≈ 1,42 » enlarged to fill the frame.
- *A picture under or beside a formula stays a picture*, measured on what it draws, its
  coordinate system (`block.axes.height / config.frame_height`), not the block's box with
  its labels: at least 45 % of the frame's height (of its width, beside a formula); two
  side by side, each at least 40 % of the width. Built at that size (`width`, `height`),
  never scaled down; no curve thinner than the kit's (stroke 4), no label under `SMALL`.

**4. Show only what the narration has named.** Build pictures with later elements
hidden; reveal each in the sentence that names it. Blocks with such elements take
`show_*=False` flags and `reveal_*()` methods (`TwoDensities(..., show_errors=False)`,
then `two.reveal_errors()`: the areas with their total; `readout=False`: the areas alone,
`two.reveal_readout()` later); `forge video kit <Block>` lists them; the optim blocks have
none (`step()` brings in each later part). Bad: error areas shaded before "error" is said.

**5. The picture changes in every sentence, and only as the sentence says** (« le seuil
recule : la zone d'erreur s'étend »). Nothing stays still more than 6 s. Prefer changes
that last (a term turns `highlight`; the camera moves in) over flashes, unseen on sheets.

**6. At most two short lines of text**, a formula counting as one; no titles, headers or
bullets (reading competes with listening); words are labels on what they name.

**7. Proofs: one move per transform, every named line on screen.** A result comes by
`morph` from the line before, never by `Write`. One line per algebraic
move, re-derived; mark what stays (same TeX: it flies to its place), goes and comes.
Every line a sentence names is on screen in that sentence (bad: « les exponentielles
disparaissent » over a line with none). State each hypothesis on screen and in words
before using it (« même variance »): unstated, the result is false.

**8. Parameters move.** When the narration says "as θ grows", θ grows on screen (a
`ValueTracker`, or a block's tracker or method), and a readout shows it.

**9. The camera points, sized from its target**: what the sentence talks about whole on
screen with a margin (`zoom_to`, worked example), never a fixed `scale(0.5)`. On a
formula, zoom only when the frame's edges fall between parts and the named part stays in
view all sentence long; otherwise light the part (`highlight`). A cut formula is a defect.

**10. One colour per object, in formulas and pictures, for the whole course.** A formula
term takes the role the kit gives the same object (`forge video kit <Block>`: `curves
(VGroup; class0, class1)`), per the role table (step 0): `t^\star` and its value `param`
in every formula, π0, f0, μ0 `class0`; a value keeps its colour through a transform (0,7
→ the 7 of 7/3). No colour constants. When two blocks give one object two roles, use one.

**11. One decimal separator on screen: the course's.** `decimal` in `video_style.yaml`
is what the course's slides print (6,09: `","`; 6.09: `"."`, even in French); with no
slides, the language's. The kit prints every number with it; yours come from `fmt(value,
places)` (TeX) or `number(value, places)` (one that changes), never typed; the voice says
them in words.

**12. The recap is a picture:** the key pictures as one group, each with its formula.

## 0. Once per course: voice, pace, pronunciation, role table

Shared by the course's videos; skip what exists. **`videos/voice.yaml`:** engine and
voice are the user's choice (licences and hardware differ: `forge setup-video --help`
lists them; `forge video voice-test <dir>` builds a blind listening page); `forge
setup-video --engine <e> --voice <v>` must exit 0, else tell the user what it prints.
Only the user accepts a licence: never pass `--accept-licence` yourself.

```yaml
engine: <engine>
voice: <voice>
speed: 1.0      # settled with the user from the listening page
lang: fr        # the language the transcript check listens for
steps: 32       # omnivoice only, when the voice was heard at a count other than 16; else no line
# overall pace: 128 words per minute     (N, measured on the course's first video)
```

These are the voice keys. **`steps`** (4 to 64) is for an engine with a step count
(omnivoice; `tts` refuses it for another and names the engines that have one): leave it
out for the engine's default (16), set it when the user chose the voice at another count
(`forge video voice-test <dir> --steps N` builds the page at N). Compute is proportional
to the step count: measured on an RTX 3050 Laptop GPU, 0.28 s of GPU per second of audio
at 16 steps, 0.54 at 32. Settled once like `speed`: a change makes every clip again.

**`speed` is settled once, with the user, and never changed**, least of all to reach a
duration (a change rebuilds every finished video). An engine without pace control stays
at 1.0 (`tts` refuses another value and names the engines that have one).

**N, on the course's first video, before its outline:** write the narration of four
representative scenes (a picture, a derivation, an exam item, a trap), put only them in a
throwaway `<scratch>/pace/video.yaml` (`title`, the voice keys, `scenes` with `id`,
`cls`, `narration`), run `forge video tts <scratch>/pace`, and copy its `overall pace`
line into `voice.yaml` as `# overall pace: N words per minute`. Then plan the video.

**`videos/pronunciation.yaml`**: the engine's reading traps, word → a spelling it says
right (whole words, case-sensitive), added when the check shows a misread term, never by
guessing; `{}` at first, copied into each new `video.yaml` (finished videos keep theirs).

**`videos/video_style.yaml`**: which object takes which role, as the kit colours it
(`data`, `param`, `model`, `error`, `class0`, `class1`, `highlight`: pointed at now,
`muted`: axes, earlier steps), the decimal separator and extra roles:

```yaml
# class0 / class1: everything of one class: pi_c, f_c, mu_c, sigma_c, its density, its points
# param: the threshold t, t* and their values; sigma, shared by both classes
# error: the error areas and probabilities · model: the posterior and its logistic curve
decimal: ","       # what the course's slides print (rule 11)
roles: {}         # extra roles, e.g. class2: "#CD853F" (or a manim name: BLUE_D)
```

## 1. Read the sources

Read everything before writing a sentence, in this order: the video teaches what the
course teaches, in its order, examples and symbols.

1. `course.yaml` (`language`); `blueprint.json`: the chapter (`n`, `title`, `doc_ids`,
   `notation`, `out_of_scope`) and every pattern with `chapter == n` (`description`,
   `examples`, `occurrences`, `pitfalls`, `refs`, `source`, `in_slides`, `out_of_scope`).
2. **The slides doc** (`sources/docs/<id>.txt`, pages from `--- page N ---`, a picture's
   transcript after `[transcribed from the image on this page]`), in full: the order of
   ideas, the running examples and data, each definition, property and proof with its
   page, each `% slide error:` and out-of-syllabus marker.
3. **The chapter doc**: the proofs the slides skip, its equation numbers and warnings.
   Where it differs from the slides on order or examples, the slides win.
4. **Every occurrence of the chapter's patterns**: the correction doc at that item (its
   question, data, full solution); for a `source: slides` pattern, the pages of its `refs`.
5. `lectures/NN-*/lecture.json`, if it exists: reuse its derivations, exam steps and
   traps; still recompute what you show.

A formula that matters and has no transcript: render its page (`pdftoppm -r 130 -png -f
N -l N <pdf> <scratch>/<doc-id>`, `<pdf>` from `sources/manifest.yaml`) and read it.
**No chapter doc:** derive the proofs the slides skip. **No slides doc:** the chapter doc
leads; the slide-only rules do not apply. **Neither:** build from the labs and correction
items, and say in the first scene that this part is not in the course notes.

## 2. Outline

**Know the pictures you can have before planning them:** `forge video kit` lists every
block (constructor, summary, trackers, parts, methods), `forge video kit <module|Block>`
one module or one block's whole docstring, with a usage example. A `parts` line names the
coordinate system (`axes (alias: plane; ..., coordinates: c2p)`: `two.axes.c2p(x, y)` is
the point at (x, y)) and each part's roles. Read the docstring of each block you
consider: what it shows and animates, the maths it draws. Never guess an API or maths.

`<scratch>/outline.md`, per scene: id, the picture that moves, the block or primitives,
the source (slide page, equation, correction item, pitfall), the part. Check it:

**A chapter video: 15–20 minutes, so 15×N to 20×N words (N = 128: about 1,900–2,550
words, 110–200 sentences), 30–45 scenes of 15–45 s.**

| Part | What the scenes do | Share |
|---|---|---|
| Question | the slides' running example and its question, as a picture; no formula | ~5 % |
| The idea | the answer's idea on that example: the picture moves until the answer is visible, before any symbol | ~15 % |
| Definitions | each definition: the picture, then its formula assembled from parts sitting on the picture's pieces | ~20 % |
| Proofs | each derivation the exams ask ("show that", "derive"), rule 7 | ~20 % |
| Exam items | 2–3 real exam items, most frequent patterns first: the data drawn, the solution worked on screen, the answer in the correction's form; then one exam-style item per `source: slides` pattern on the slides' example, announced as taught this year and not asked yet | ~20 % |
| Past papers | the `in_slides: false` patterns (asked by past papers, taught by no slide this year), in a part whose first sentence says so and names the papers; none: the share goes to the proofs | ~5 % |
| Traps | the chapter's pitfalls: the wrong move as students make it, then the right one | ~10 % |
| Recap | the key pictures as one group, each with its formula (rule 12) | ~5 % |

Follow the slides' order and running examples, same data (recomputed). Every pattern
with two or more occurrences gets screen time; an `out_of_scope` topic one sentence at
most, saying so. `chapter:` on each part's first scene lets the viewer jump to the exam
items. Over about 15 scenes, plan the split now (a long video, below).

**A recap video** (`videos/recap/`; sources: the `slides` doc with `meta.recap: "true"`,
in no chapter's `doc_ids`, and the blueprint): 10–15 min (10×N to 15×N words), one part per
chapter in course order (sized by its exam occurrences), each one picture with the 2–3
results and the formulas the exams use; no proofs.

## 3. Narration: `video.yaml`

`video.yaml`: `title`, the voice keys of `voice.yaml`, `quality: l` (`m` for the final
build), the copy of `pronunciation.yaml`, and `scenes` (`id` `sNN-<slug>` in play order,
`cls`, `file` if not `scenes.py`, `chapter` on a part's first scene, `narration` as a
`>-` block; worked example). Budget each scene from N: s seconds hold about s × N / 60
words. Settle the narration before writing scenes: an edited sentence moves later cues.

**Write it as it is spoken.** The transcript check must hear every number, minus sign and
power of a sentence, in order.

| On screen | French | English |
|---|---|---|
| n − 1 | n moins un | n minus one |
| σ² | sigma au carré | sigma squared |
| 10⁻³ | dix puissance moins trois | ten to the power minus three |
| 0,45 | zéro virgule quarante-cinq | zero point four five |
| P(Y = 1 ∣ x) | la probabilité que Y vaille un sachant x | the probability that Y equals one given x |

- **No digits, symbols, Greek letters or abbreviations** (misread, and shown in the
  subtitles). Outside French and English the check compares digits as digits: write such
  a number in digits, with its spoken form in `pronunciation`.
- **What the check counts.** « un » and « une » are always the number one: an article the
  transcriber drops or changes fails the clip. Powers are « au carré », « au cube »,
  « puissance n ». « moins » is always a minus sign (« au minimum », not « au moins »).
- **One idea per sentence, 8–20 words**: one subtitle, one move; no filler (« Écrivons
  la règle de Bayes. »): say the rule's content while it is written.
- **Say what a formula means, never its glyphs.** Not « quand pi un fois f un dépasse pi
  zéro fois f zéro » but « où sa densité pondérée dépasse celle de la classe zéro ».
- **One reading only.** « un plus un demi logarithme de sept tiers » reads two ways,
  « un plus la moitié du logarithme de sept tiers » one. No word in two senses side by
  side (« droite », the line, near « à droite »). Misheard: « classé un, à tort » (« hein »),
  « la classe un vaut » (« en vaut »), « cette aire » (« ces terres »): rephrase.
- **Talk about the picture** (« la zone d'erreur rétrécit », while it shrinks); never read a
  header (« À retenir : »); spell compounds as the dictionary does (« écart-type »).

## 4. Voice: `forge video tts`

`forge video tts videos/NN-slug` synthesises and checks one clip per sentence (three
seeds; a sentence failing all three is reported), cached by spoken text and voice
settings, writes `audio/` and `timings.json` (each sentence's start, and each word's,
for cues on a word), and exits 0 when all passed. Clips checked before word times were
kept are heard again once, about as long as the narration, never synthesised again. It ends with
each scene's seconds and words, `total  <s>s  <words> words, <s>s of speech`, `spoken
pace` (speech only) and `overall pace` (pauses included: N). Check the real duration
there (scenes 15–45 s, total 15–20 minutes); trim or extend the narration, never `speed`.

**A failure** prints `scene <id>, sentence <k>: <reason>`, the expected and heard text,
the last take's file (for a person) and a ready `qc_accept` entry. Act on the heard text:

| Reason, and what the heard text shows | Action |
|---|---|
| `numbers differ`; it says another value, sign or power, or leaves one out | Reword: say the number another way, or split the sentence; a misread term gets a `pronunciation` entry |
| `numbers differ`; it is the same reading in a notation the check does not read (« 10-3 » for « dix puissance moins trois », « N(0,1) » for « N de zéro, un ») | Paste the printed `qc_accept` entry into `video.yaml` |
| `numbers differ: expected 1, heard none` (or one 1 short); an « un »/« une » of the sentence is missing or changed | Reword with another determiner (« la », « cette », « chaque »); never `qc_accept` |
| `opposite word: expected « inférieur », heard « supérieur »`, or `negation differs`; the take says the opposite or drops a « pas » | Reword so the word stands out (« plus petit que » for « inférieur à »), or split the sentence; never `qc_accept` |
| `word error rate … > 0.2` | Reword the misheard words; a misread term gets a `pronunciation` entry |
| `a sentence of at most 3 words must be heard exactly` | Make the sentence 8–20 words long |
| `speaking rate …x the median` | The take stretched or rushed, often on a long number or abbreviation: reword (`qc_accept` cannot clear it) |
| `the take is silent` (the engine wrote no sound three times; with `--no-qc`: `came out silent 3 times`) | Reword the sentence; still silent, tell the user the engine fails on it |

A term the voice must spell (k-nn) gets a `pronunciation` entry in letter names
(`k-nn: ka-ène-ène`), which the check accepts heard glued, spaced or dotted; each new
entry goes into `videos/pronunciation.yaml` too. Never `qc_accept` a different word or
number: it would be a wrong statement said with confidence.

The check already fails a take that swaps a word of its table of opposites (`inférieur`
/ `supérieur`, `gauche` / `droite`...) or drops a negation, but an ordinary word passes
within the 0.2 tolerance. So list in `video.yaml` the chapter's own antonyms that an exam
answer depends on, such as class names and the two sets of a split: `opposites:
[[survie, décès], [apprentissage, test]]`; a take that says one for the other then
fails as `opposite word`.

## 5. Scenes: `common.py` and `scenes.py`

One class per scene, named as its `cls`, subclassing `Lesson` (background, LaTeX, the
course's colours, sentence starts, layout check). What several scenes use (the data,
the role map, `eq`, `zoom_to`, a function that rebuilds a running picture) lives once in
`common.py`, which every scene file imports, never copied. Timing calls, sentences from 0:

| Call | What it does |
|---|---|
| `self.beat(k, *anims)` | plays `anims` from now until sentence k starts (cue k): called during sentence k − 1, they fill the rest of it |
| `self.at(k)` | waits until sentence k starts (nothing if it has) |
| `self.until(k)` | the seconds left before cue k |
| `self.at(k, word="réciproquement")`, `self.until(k, word=…)` | the same for a word inside sentence k, at its first time (`word=("de", 2)`: its second); a word not in the sentence raises, listing its words |
| `self.settle(*anims)` | applies `anims` at once: no frame, no time (below) |
| `self.play(*anims, run_time=s)` | a move of fixed length, before the `beat` that ends the sentence |
| `self.finish()` | holds the last frame to the end of the narration; always last |

First number the narration's sentences 0…n−1 in a comment above the class (worked
example); then sentence k's moves are `self.play(first, run_time=1.5)`, then
`self.beat(k + 1, last)`. `beat` indices run 1…n−1, increasing: no `beat(0)` (sentence 0
starts the scene) and no `beat(n)` (the last sentence ends on `play`s, then `finish()`).
A `LATE` line names the cue it missed. A sheet's tile is the frame just before the next
cue, so a `morph` in a `beat` is still fading its unmatched pieces there
(a faint ghost). For a clean tile and a settled result, end it before the cue:
`self.play(morph(a, b), run_time=0.8 * self.until(k))`, then `self.at(k)`. A move
the sentence ties to one of its words (« réciproquement », « montée de gradient ») is
cued on that word: `self.at(k, word="réciproquement")`, then the move.

- `tex(*parts, roles={substring: role})` builds a formula, each role substring its own
  part in its role's colour (it raises when one does not occur; one right after `_` or `^`
  stays uncoloured). `text(s, size=BODY)` builds words. Never `Text`, `MathTex`.
- **A derivation is a list of `tex` lines chained by `morph(a, b)`** (`forge.video.style`:
  `TransformMatchingTex` with what works on coloured formulas), which matches parts by
  TeX string: write each piece that survives as its own part with the same TeX and
  `roles` in both lines; a piece that becomes another is `key_map={"x_i": r"\bar x"}`.
  What goes fades where it is. Print `[p.tex_string for p in formula]` to find a part.
- **Kit blocks: build at the final size (rule 3), place, then animate.** `ROLES`, `fmt`
  and `number` read the course file when the scene starts: use them inside `construct`.
- **Drive a block only through its methods and trackers** (`block.<tracker>.animate`,
  `FadeIn(block)`, `block.animate.move_to(...)`): animating a part pulls it out of the
  block and stops its updates. Reading a part's position is fine. Never make a block
  the target of a plain `Transform` (its redrawn circles and curves fold into a blob):
  `knn.morph_to(other)`, or `FadeOut` and `FadeIn`.
- **A scene that inherits the previous picture** (the storyboard's "inherits") rebuilds
  it in `construct` and settles the animations that brought it there before its first
  `play`: `self.settle(bars.to_proportions())`, `self.settle(knn.grow(9))`. They run to
  their end with no frame and no time, so the first frame is the last scene's last
  frame; never replay them with a tiny `run_time` (the earlier state flashes at the
  cut). Each animation is built when called: settle one, then build the next when it
  must see the first's end. A block faded in afterwards is named among them,
  `self.settle(knn, knn.grow(9))`, so that the fade copies it as it stays.
- **When no block fits**, manim primitives (`Axes`, `ValueTracker`, `always_redraw`)
  coloured from `ROLES` (axes `muted`). A mobject subclass of yours stores no data under
  a manim name (`points`, `color`, `width`, `height`, `name`, `target`).
- Two `.animate` calls on one mobject, built before either plays, share the last target:
  build the second after the first has played.

**Worked example**: two scenes of a rendered video. Their entries in `video.yaml`:

```yaml
  - id: s03-bayes
    cls: Bayes
    chapter: La règle de Bayes
    narration: >-
      On prédit la classe un où sa densité pondérée dépasse celle de la classe zéro.
      Supposons que les deux classes aient la même variance, sigma au carré.
      Écrites en entier, les densités sont des exponentielles de même constante.
      La constante se simplifie, et le logarithme efface les exponentielles.
      Les termes en x au carré s'annulent, grâce à la variance commune.
      Il reste le seuil : le milieu des moyennes, décalé vers la classe rare.
  - id: s04-exemple
    cls: Exemple
    chapter: Exemple
    narration: >-
      Avec des moyennes zéro et deux, des écarts-types de un, et la classe zéro à zéro virgule sept.
      Le seuil vaut un plus la moitié du logarithme de sept tiers, environ un virgule quarante-deux.
      Son erreur, environ quatorze pour cent, est la plus faible possible.
```

`common.py` (its start; the sample the other scenes use follows):

```python
"""What every scene file of this video shares: data, role map, helpers."""

import math

import numpy as np
from manim import *

from forge.video.kit.classif import TwoDensities
from forge.video.style import ROLES, fmt, tex

MU0, MU1, SIGMA, PI0 = 0.0, 2.0, 1.0, 0.7          # X | Y=c ~ N(mu_c, sigma²), P(Y=0) = pi0
T_STAR = (MU0 + MU1) / 2 + SIGMA**2 / (MU1 - MU0) * math.log(PI0 / (1 - PI0))  # 1.4236

# videos/video_style.yaml's role table as TeX, as TwoDensities colours the same objects.
ROLE_OF = {r"\pi_0": "class0", r"f_0": "class0", r"\mu_0": "class0", r"\sigma_0": "class0",
           r"\pi_1": "class1", r"f_1": "class1", r"\mu_1": "class1", r"\sigma_1": "class1",
           r"\sigma": "param", r"t^\star": "param"}

def eq(*parts, roles=None):
    """A formula at the video's one size; a long line shrinks to 85 % of the width (rule 3)."""
    joined, roles = "".join(parts), {**ROLE_OF, **(roles or {})}
    line = tex(*parts, roles={k: v for k, v in roles.items() if k in joined})
    fit = 0.85 * config.frame_width / line.width
    if fit < 0.75:                                    # it would fall below BODY: split it
        raise ValueError(f"split this line: {joined}")
    return line.scale(min(fit, 1.0))

def densities(threshold=1.0, **kwargs):
    """The running picture, rebuilt by each scene at its own size."""
    return TwoDensities(MU0, SIGMA, MU1, SIGMA, pi0=PI0, threshold=threshold, **kwargs)

def zoom_to(scene, target, margin=1.25):
    """The camera move that shows ``target`` whole, centred, with a margin (rule 9)."""
    width = max(margin * target.width, margin * target.height * config.frame_width / config.frame_height)
    return scene.camera.frame.animate.scale_to_fit_width(width).move_to(target)
```

`scenes.py` (its first lines, then these two classes):

```python
from manim import *

from forge.video.scene_base import Lesson
from forge.video.style import ROLES, fmt, morph, tex

from common import *  # the data, ROLE_OF, eq, densities, zoom_to: one copy for every file

# 0 the rule · 1 same variance · 2 written out · 3 constant, log · 4 x² cancels · 5 threshold
class Bayes(Lesson):
    def construct(self):
        two = densities(width=12.5, height=5.2).to_edge(DOWN, buff=0.5)  # axes: 49 % of the height
        gauss = r"\frac{1}{\sqrt{2\pi}\,\sigma}"
        lines = [
            eq(r"\pi_1", r"f_1(x)", ">", r"\pi_0", r"f_0(x)"),
            eq(r"\pi_1", gauss, r"\exp(-", r"\frac{(x-\mu_1)^2}{2\sigma^2}", ")", ">",
               r"\pi_0", gauss, r"\exp(-", r"\frac{(x-\mu_0)^2}{2\sigma^2}", ")"),
            eq(r"\pi_1", r"\exp(-", r"\frac{(x-\mu_1)^2}{2\sigma^2}", ")", ">",
               r"\pi_0", r"\exp(-", r"\frac{(x-\mu_0)^2}{2\sigma^2}", ")"),
            eq(r"\ln", r"\pi_1", "-", r"\frac{(x-\mu_1)^2}{2\sigma^2}", ">",
               r"\ln", r"\pi_0", "-", r"\frac{(x-\mu_0)^2}{2\sigma^2}"),
            eq(r"\frac{(\mu_1-\mu_0)(2x-\mu_0-\mu_1)}{2\sigma^2}", ">", r"\ln", r"\frac{\pi_0}{\pi_1}"),
            eq("x", ">", r"\frac{\mu_0+\mu_1}{2}", "+", r"\frac{\sigma^2}{\mu_1-\mu_0}",
               r"\ln", r"\frac{\pi_0}{\pi_1}"),
        ]
        for line in lines:
            line.to_edge(UP, buff=0.5)
        hyp = eq(r"\sigma_0 = \sigma_1 = \sigma").next_to(two, UP, buff=0.25)
        ax = two.axes
        widths = VGroup(*(                    # mu ± sigma at the curve's height: equal widths
            DoubleArrow(ax.c2p(mu - SIGMA, f(mu + SIGMA)), ax.c2p(mu + SIGMA, f(mu + SIGMA)),
                        buff=0, color=ROLES[role], stroke_width=4, tip_length=0.2)
            for mu, f, role in ((MU0, two.f0, "class0"), (MU1, two.f1, "class1"))))
        middle = DashedLine(ax.c2p(1.0, 0), ax.c2p(1.0, 0.33), color=ROLES["muted"], stroke_width=3)
        shift = Arrow(ax.c2p(1.0, 0.3), ax.c2p(T_STAR, 0.3), buff=0, color=ROLES["param"],
                      stroke_width=4, max_tip_length_to_length_ratio=0.4)
        exps = [part for part in lines[2] if part.tex_string == r"\exp(-"]
        self.camera.frame.save_state()
        self.add(two)
        self.play(Write(lines[0]), run_time=1.5)                     # 0: the rule; the threshold
        self.beat(1, two.to_best_threshold())                        #    goes where it holds
        self.play(Write(hyp), GrowFromCenter(widths), run_time=1.5)  # 1: the hypothesis, seen:
        self.beat(2, zoom_to(self, VGroup(hyp, widths)))             #    equal widths, close up
        self.play(Restore(self.camera.frame), FadeOut(widths), run_time=1)  # 2: written out,
        self.play(morph(lines[0], lines[1]), run_time=0.8 * self.until(3))
        self.at(3)                                                   #    landed before cue 3
        self.play(morph(lines[1], lines[2]), run_time=1.5)           # 3: it goes; the log
        self.play(*(e.animate.set_color(ROLES["highlight"]) for e in exps), run_time=0.8)
        self.play(morph(lines[2], lines[3]), run_time=0.8 * self.until(4))
        self.at(4)                                                   #    takes the exponentials
        self.play(morph(lines[3], lines[4]), run_time=0.8 * self.until(5))
        self.at(5)                                                   # 4: x² cancels
        self.play(morph(lines[4], lines[5]), run_time=2)             # 5: the threshold:
        self.play(Create(middle), GrowArrow(shift), run_time=1.5)    # the middle, then the shift
        self.finish()

# 0 the data go in · 1 seven thirds, the value · 2 its error
class Exemple(Lesson):
    def construct(self):
        two = densities(width=12.5, height=5.2, decimals=2).to_edge(DOWN, buff=0.5)
        seven, three, value = fmt(PI0, 1), fmt(1 - PI0, 1), fmt(T_STAR, 2)  # the course's separator
        steps = [
            eq(r"t^\star", "=", r"\frac{\mu_0+\mu_1}{2}", "+", r"\frac{\sigma^2}{\mu_1-\mu_0}",
               r"\ln", r"\frac{\pi_0}{\pi_1}"),
            eq(r"t^\star", "=", "1", "+", r"\frac{1}{2}", r"\ln", rf"\frac{{{seven}}}{{{three}}}",
               roles={seven: "class0", three: "class1"}),          # a value keeps its colour:
            eq(r"t^\star", "=", "1", "+", r"\frac{1}{2}", r"\ln", r"\frac{7}{3}",
               roles={"7": "class0", "3": "class1"}),              # 0,7 -> 7, 0,3 -> 3
            eq(r"t^\star", r"\approx", value, roles={value: "param"}),
        ]
        for step in steps:
            step.to_edge(UP, buff=0.7)
        self.add(two)
        self.play(Write(steps[0]), run_time=1.5)                     # 0: the data go in
        self.play(morph(steps[0], steps[1]), run_time=0.8 * self.until(1))
        self.at(1)
        self.play(morph(steps[1], steps[2]), run_time=2)             # 1: seven thirds, then
        self.play(morph(steps[2], steps[3]),                         #    the value moves
                  two.threshold.animate.set_value(T_STAR), run_time=0.8 * self.until(2))
        self.at(2)                                                   #    the threshold
        self.play(two.error(), run_time=1.2)                         # 2: its error
        self.finish()
```

The hypothesis and ±σ arrows come in sentence 1, the shift in sentence 5; `fmt` writes
the numbers in the course's separator, and the value moves the threshold.

## 6. Check and render

```bash
forge video check videos/NN-slug [--scene <id>]...            # reads each scene's file
forge video render videos/NN-slug [--scene <id>]... [--force] # stale ones, in parallel; --force: all
```

`check` prints each scene's plays, seconds and what moves (`transform`, `camera`, `kit`,
…) or `static`. **Zero static scenes**, and no scene over 30 s with one or two plays. It
reads the code without running it: a scene's helpers in its file count for it, and so do
the functions and classes it takes from `common.py` (by name, by `*` or through the
module) with the kit blocks `common.py` imports; what `common.py` takes from another
project module, or a block reached through a computed name, it does not see. A scene
whose file or class is not written yet is named in one line and skipped (the last line
counts them); `--scene <id>` (repeatable) checks those scenes only, and a scene named
there that is not written yet is an error.

A render is stale when its scene's file, `video_style.yaml`, its timing or `quality`
changed: an edit to `scenes.py` makes all its scenes stale. Iterate with `--scene <id>` at `quality: l`; render all only for step
8. `LAYOUT` (text off the frame, cut or overlapping) and `LATE` lines (a missed cue, a
scene past its narration): **fix every one.** A `WORDS` line: `timings.json` has no word
times yet, and word cues were placed by the word's position: run `tts`. Run manim yourself only with your own
`--media_dir`.

## 7. Look at every frame: `forge video frames`

`forge video frames videos/NN-slug [--scene <id>] [--full]` writes `frames/<id>.png`: one
tile per sentence, the frame just before the next cue, the last one the scene's last
frame; `--full` also writes each tile at full size, `frames/<id>/NN.png` from `00` (a run
without it deletes them). **Open every sheet with the Read tool**, about ten scenes at a
time in play order, writing each finding down before the next batch; ask for full-size
frames for scenes with formulas or small labels and those a sheet leaves in doubt.
Check each tile:

- **Text:** nothing clipped, overlapping, under a curve or within 0.5 unit of the edge;
  every formula typeset (no `¡`, no missing glyph, no raw LaTeX).
- **Change:** each tile differs from the one before by the change its sentence
  describes, and shows nothing not yet named (rules 4, 5).
- **Size, colour, meaning:** rules 2, 3, 10, 11 (sizes on full-size frames); the tile
  shows what its sentence says, every line it names visible.

Fix the scene, re-render it, rerun `frames`, look again.

**Cuts.** `forge video frames videos/NN-slug --cuts` writes `frames/cuts.png`: for each
pair of consecutive scenes, the last frame of the first beside the first frame of the
next, with the share of pixels that differ, and prints the pairs that differ, most first.
Open the sheet: a scene that inherits its picture must start on the frame the scene
before ends on (anything else is a jump at the cut: settle its animations, step 5); a
scene that starts a new picture is expected to differ.

## 8. Final build and assembly

Set `quality: m`, run `render` (every scene), `frames` and `frames --cuts`, read every
sheet once more,
then `forge video assemble videos/NN-slug` (`lecture.mp4`, loudness normalised, chapter
markers; `lecture.srt`). Check the duration and that the chapters are the parts (`ffprobe
-v error -show_entries format=duration:chapter=start_time:chapter_tags=title -of compact
lecture.mp4`). `forge video build` runs `tts`, `render`, `assemble`, `frames` at once.

## 9. Independent review

You read your frames knowing what you meant; a fresh reader sees what is there. **If
you can dispatch an agent**, give one a fresh context (no summary of your reasoning) and:

- **Inputs:** the video folder (`video.yaml`, `timings.json`, `frames/`; full-size
  frames by `frames --scene <id> --full`), the blueprint's chapter and patterns, the sources.
- **Task:** per scene, per sentence (from 0, as `NN.png`): (1) is each claim right, its
  hypotheses stated? re-derive each formula, recompute each number in Python; (2) does
  the tile show what the sentence says, every named line visible? (3) does anything
  change unannounced, or stay still? (4) is text clipped, overlapping or too small, a
  formula alone? (5) does an object change colour, or the decimal separator? (6) does
  the video name a person, or contradict the slides without saying so?
- **Output:** one line per finding, `<scene id> <sentence k> <claim|picture|static|
  layout|colour|source> <what is wrong> <the fix>`, or `no findings`. Read-only.

Re-derive each finding before fixing it, then reassemble. **If you cannot dispatch an
agent**, report `review: pending` with the reviewer's inputs: the orchestrator runs it.

## 10. Report

`lecture.mp4`'s path, duration, scenes, chapters; the outline; sources; kit blocks;
`check`; `pronunciation` and `qc_accept` entries; fixes after the frames; the review's
findings and fixes (or `review: pending`); source errors corrected; what you could not do.

## A long video, several authors

When one author cannot hold the whole video (more than about 15 scenes), split the work:

- **A. Script**, one author: steps 1–4, then `<scratch>/storyboard.md` and `common.py`.
  Per scene the storyboard gives the picture with its exact constructor call, what
  changes in each sentence (from 0) and on which word when a move waits for one, every
  number already computed, what it inherits from the scene before (picture, tracker
  values, camera, as the calls to settle) and what it leaves.
- **B. Scenes**, in parallel: the storyboard's parts, one file per part (`scenes_a.py`,
  `scenes_b.py`, … named as each scene's `file` in `video.yaml`). Each author does steps
  5–7 for their scenes only, with `--scene <id>` (repeatable) to `check`, `render` and
  `frames`, and edits neither `common.py` nor `video.yaml`: a change there goes back to
  the script's author. Run without `--scene`, `check` skips the scenes other authors
  have not written yet and checks the rest.
- **C. Assembly**, one author: step 8, `frames --cuts` read pair by pair against the
  storyboard's "inherits" lines, and the independent review (step 9) over the whole
  video, then the report.

What makes the parts agree: `common.py` (one copy of the data, role map and helpers; a
picture two parts share is built by one of its functions), the storyboard's "inherits /
leaves" lines, checked on the sheets where parts meet, and one role table. Scene ids and
class names are unique across the files.

## Fix loop

| Change | Then run |
|---|---|
| a sentence of the narration | `tts` (that clip only), `render` (the scenes whose timing moved), `frames`, `assemble` |
| one scene's code | `render --scene <id>`, `frames`, `assemble` |
| `common.py`, `video_style.yaml` or `quality` | `render`, `frames`, `assemble` |
