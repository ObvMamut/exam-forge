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
  voice.yaml            # engine, voice, speed, lang: settled on the course's first video
  pronunciation.yaml    # word -> how the voice must say it
  video_style.yaml      # the course's role table and decimal separator
  NN-slug/              # a chapter video (NN: chapter number, two digits); recap/ for the recap
    video.yaml  scenes.py                                                     # you write these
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
- **Sources can be wrong** (a `% slide error:` line, a pitfall flagging an official
  solution, a line that does not re-derive): teach the correct form and say in one
  sentence what the slide or the correction prints.
- **`forge video tts` always runs with its transcript check**: `--no-qc` is for hearing a
  sentence in scratch, never for a video someone will watch.
- **No report before every contact sheet is read** (step 7) and the review run (step 9).

## The look

**1. One moving picture carries each scene.** Decide what the viewer *sees change*
before writing a word; the narration describes it while it happens. Bad: "three bullets:
the error, the threshold, the Bayes rule" (a slide read aloud). Good: "the threshold
slides right: one error area shrinks, the other grows, their sum on a readout falls".

**2. A formula never sits alone on black.** During a derivation or a computation the
picture it is about stays on screen, smaller, beside or below the formula, and each step
changes it where it can (« t* ≈ 1,42 » appears, the threshold slides to 1,42): a symbol
is tied to a shape only while both are in sight. Bad: a lone « t* ≈ 1,42 » in the void.

**3. Sizes, checked on full-size frames** (step 7). The frame is 14.2 × 8 units; keep
0.5 unit from its edges. Every picture of a scene is placed before its first sentence
ends; alone, a picture (or a group taken as one) fills 50–90 % of the width or 60–90 % of
the height. Text is `BODY` or `SMALL`, never smaller on screen (it blurs at 720p).
- *One formula size, set by the glyphs, never by a width.* Every derivation line of the
  video is `tex(...)` at its own size (font size 48, a third above `BODY`). A line wider
  than 85 % of the frame shrinks to fit, never below `BODY` (scale 0.75): split it
  instead; a short result is at most 1.3× (`eq`, worked example). Bad: « t* ≈ 1,42 »
  filling the frame, the long line of two Gaussian densities small.
- *A picture under or beside a formula stays a picture*: at least 45 % of the frame's
  height (of its width, beside), built at that size with the block's `width`/`height`,
  never scaled down, which shrinks its labels to unreadable numbers. No curve thinner
  than the kit's (stroke 4), no label under `SMALL` (a digit 17 px tall at 720p).

**4. Show only what the narration has named.** Build pictures with later elements
hidden; reveal each in the sentence that names it. Blocks with such elements take
`show_*=False` flags and `reveal_*()` methods (`TwoDensities(..., show_errors=False)`,
then `two.reveal_errors()`: the areas with their total's readout); `forge video kit
<Block>` lists them; the optim blocks have none (`step()` brings in each later part).
Bad: error areas shaded two scenes before "error" is said. (Engine limit until fixed:
with `KMeans(show_centres=False)`, play no `assign()`/`move()` before `reveal_centres()`.)

**5. The picture never changes without the sentence saying so, and changes in every
sentence.** Write each sentence for the change it accompanies (« le seuil recule : la
zone d'erreur s'étend »). Nothing stays still more than 6 s. Prefer changes that last (a
term turns `highlight`; the camera moves in) over flashes, invisible on the sheets.

**6. At most two short lines of text**, a formula counting as one; no titles, headers or
bullets (reading competes with listening); words are labels on what they name.

**7. Proofs: one move per transform, every named line on screen.** A result comes by
`TransformMatchingTex` from the line before, never by `Write`. One line per algebraic
move, re-derived; for each pair mark what stays (same TeX: it flies to its place), goes
and comes; one transform per move, in the sentence that names it. Every line a sentence
names is on screen in that sentence, the graded move included. Bad: « les exponentielles
disparaissent » over a line with no exponential. State each hypothesis on screen and in
words before using it (« même variance »): unstated, the result is a false claim.

**8. Parameters move.** When the narration says "as θ grows", θ grows on screen (a
`ValueTracker`, or a block's tracker or method), and a readout shows it.

**9. The camera points, sized from its target.** Zoom so that what the sentence talks
about is whole on screen with a margin: frame width = max(1.25 × target width, 16/9 ×
1.25 × target height), centred on it (`zoom_to`, worked example), never a fixed
`scale(0.5)`, which cuts what is bigger than half the frame. On a formula, zoom only when
the frame's edges fall between parts and the named part stays on screen all sentence long;
otherwise light the part (`highlight`) and scale it up. A cut formula is a defect.

**10. One colour per object, in formulas and pictures, for the whole course.** A formula
term takes the role the kit gives the same object (`forge video kit <Block>`: `curves
(VGroup; class0, class1)`, `marker (...; param)`). Write the role table once in
`videos/video_style.yaml` (step 0): the threshold's marker is `param`, so `t`, `t^\star`
and its value are `param` in every formula; π0, f0, μ0 are `class0` everywhere; a value
keeps its colour through a transform (0,7 → the 7 of 7/3). No colour constants. When two
blocks give one object two roles, use one block.

**11. One decimal separator on screen: the course's.** `decimal` in `video_style.yaml`
is what the course's slides print (6,09: `","`; 6.09: `"."`, even in a French course);
with no slides, the language's convention. The kit prints every number with it; yours
come from `fmt(value, places)` (TeX for `tex`) or `number(value, places)` (a number that
changes), never typed by hand. The narration says numbers in words either way.
**12. The recap is a picture:** the key pictures as one group, each with its formula.

## 0. Once per course: voice, pronunciation, role table

Shared by the course's videos; skip what exists. **`videos/voice.yaml`:** engine
and voice are the user's choice (ask: licences and hardware differ, `forge setup-video
--help`; `forge video voice-test <dir>` builds a blind listening page). `forge
setup-video --engine <e> --voice <v>` must exit 0, else tell the user what it prints.
Only the user accepts a licence: never pass `--accept-licence` yourself.

```yaml
engine: <engine>
voice: <voice>
speed: 1.0      # the engine's pace, settled with the voice
lang: fr        # the language the transcript check listens for
# overall pace: 128 words per minute     (N, measured on the first video)
```

**Speed is settled once, with the voice, and never changed afterwards** (it is in every
clip's cache key: a change rebuilds every finished video). After `tts` on the first video's
first 3–4 scenes, write the overall pace it prints (pauses included) into `voice.yaml` as
`# overall pace: N words per minute`: every word budget follows from it (steps 2, 3).

**`videos/pronunciation.yaml`**: the engine's reading traps, word → a spelling it says
right (whole words, case-sensitive), added when the check shows a misread term, never by
guessing; `{}` at first, copied into each new `video.yaml`. A later entry re-synthesises
only the sentences with the word; finished videos keep their copy.

**`videos/video_style.yaml`**: the role table, the decimal separator, extra roles. Roles:
`data`, `param` (parameters, thresholds, values), `model` (fitted curves, decision rules),
`error`, `class0`, `class1`, `highlight` (pointed at now), `muted` (axes, earlier steps).
Write which object takes which role, as the kit blocks you use colour it:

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
2. **The slides doc** (`sources/docs/<id>.txt`), in full: the primary source. Pages start
   `--- page N ---`; a picture's transcript follows `[transcribed from the image on this
   page]`. Note the order of ideas, the running examples and their data, each definition,
   property and proof with its page, each `% slide error:` and out-of-syllabus marker.
3. **The chapter doc**: the proofs the slides skip, its equation numbers and warnings.
   Where it differs from the slides on order or examples, the slides win.
4. **Every occurrence of the chapter's patterns**: the correction doc at that item (the
   question, its data, the full solution). A `source: slides` pattern has no occurrence:
   read the slide pages of its `refs`.
5. `lectures/NN-*/lecture.json`, if it exists: reuse its derivations, exam steps and
   traps; still recompute what you show.

A formula that matters and has no transcript: render its page (`pdftoppm -r 130 -png -f
N -l N <pdf> <scratch>/<doc-id>`, `<pdf>` from `sources/manifest.yaml`) and read it.
**No chapter doc:** the slides alone; derive the proofs they skip yourself. **No slides
doc:** the chapter doc is the primary source, and the slide-only rules (slide order,
`in_slides`, slide errors) do not apply. **Neither:** build from the labs and correction
items, and say in the first scene that this part is not in the course notes.

## 2. Outline

**Know the pictures you can have before planning them:** `forge video kit` lists every
block (constructor, summary, trackers, parts, methods), `forge video kit <module>` one
module, `forge video kit <Block>` one block's whole docstring, with a usage example. A
`parts` line names the coordinate system (`axes (alias: plane; ..., coordinates: c2p)`:
`two.axes.c2p(x, y)` is the point at (x, y)) and each part's roles. Read the docstring of
each block you consider: what it shows, what each method animates, the maths it draws
(when a single threshold is the Bayes rule). Never guess a block's API or maths.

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
with two or more occurrences gets screen time; an `out_of_scope` topic (the chapter's
list, or `out_of_scope: true`) one sentence at most, saying so. `chapter:` on each part's
first scene lets the viewer jump to the exam items.

**A recap video** (`videos/recap/`; sources: the `slides` doc with `meta.recap: "true"`,
in no chapter's `doc_ids`, and the blueprint): 10–15 min (10×N to 15×N words), one part per
chapter in course order (sized by its exam occurrences), each one picture with the 2–3
results and the formulas the exams use; no proofs.

## 3. Narration: `video.yaml`

`video.yaml`: `title`, the four lines of `voice.yaml`, `quality: l` (`m` for the final
build), the copy of `pronunciation.yaml`, and `scenes` (`id` `sNN-<slug>` in play order,
`cls`, `chapter` on a part's first scene, `narration` as a `>-` block; worked example).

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
- **One idea per sentence, 8–20 words**: one subtitle, one move. No filler of 4–5 words
  (« Écrivons la règle de Bayes. »): say the rule's content while it is written.
- **Say what a formula means, never its glyphs.** Bad: « On classe en un quand pi un fois
  f un dépasse pi zéro fois f zéro ». Good: « On prédit la classe un où sa densité
  pondérée dépasse celle de la classe zéro ».
- **One reading only.** « un plus un demi logarithme de sept tiers » reads two ways,
  « un plus la moitié du logarithme de sept tiers » one. No word in two senses side by
  side (« droite », the line, near « à droite »). « classé un, à tort » is heard « hein »,
  « la classe un vaut » « la classe en vaut »: rephrase (« passe à tort en classe un »).
  « cette aire » is heard « ces terres »: « cette zone ».
- **Talk about the picture** (« la zone d'erreur rétrécit », while it shrinks); never read a
  header (« À retenir : »); spell compounds as the dictionary does (« écart-type »).

**Budget the words from the course's overall pace N** (step 0): a scene of s seconds
holds about s × N / 60 words. Settle the narration before writing scenes: an edited
sentence moves later cues.

## 4. Voice: `forge video tts`

`forge video tts videos/NN-slug` synthesises and checks one clip per sentence (three
seeds; only a sentence failing all three is reported), cached by spoken text and voice
settings, writes `audio/` and `timings.json`, ends with each scene's seconds and words and
a `total` line with the pace, and exits 0 when all passed. Check the real duration there:
scenes 15–45 s, total 15–20 minutes; trim or extend the narration, never change `speed`.

**A failure** prints `scene <id>, sentence <k>: <reason>`, the expected and heard text,
the last take's file (for a person: you cannot listen) and a ready `qc_accept` entry.
Decide from the heard text, one action per reason:

| Reason, and what the heard text shows | Action |
|---|---|
| `numbers differ`; it says another value, sign or power, or leaves one out | Reword: say the number another way, or split the sentence; a misread term gets a `pronunciation` entry |
| `numbers differ`; it is the same reading in a notation the check does not read (« 10-3 » for « dix puissance moins trois », « N(0,1) » for « N de zéro, un ») | Paste the printed `qc_accept` entry into `video.yaml` |
| `numbers differ: expected 1, heard none` (or one 1 short); an « un »/« une » of the sentence is missing or changed | Reword with another determiner (« la », « cette », « chaque »); never `qc_accept` |
| `word error rate … > 0.2` | Reword the misheard words; a misread term gets a `pronunciation` entry |
| `a sentence of at most 3 words must be heard exactly` | Make the sentence 8–20 words long |
| `speaking rate …x the median` | The take stretched or rushed, often on a long number or abbreviation: reword (`qc_accept` cannot clear it) |

Never `qc_accept` a different word or number: it would be a wrong statement said with
confidence. A new `pronunciation` entry goes into `videos/pronunciation.yaml` too.

## 5. Scenes: `scenes.py`

One class per scene, named as its `cls`, subclassing `Lesson` (background, LaTeX, the
course's colours, sentence starts, layout check). Its timing calls, sentences from 0:

| Call | What it does |
|---|---|
| `self.beat(k, *anims)` | plays `anims` from now until sentence k starts (cue k): called during sentence k − 1, they fill the rest of it |
| `self.at(k)` | waits until sentence k starts (nothing if it has) |
| `self.play(*anims, run_time=s)` | a move of fixed length, before the `beat` that ends the sentence |
| `self.finish()` | holds the last frame to the end of the narration; always last |

Sentence k's moves: `self.play(first, run_time=1.5)`, then `self.beat(k + 1, last)`: the
cue is one ahead of the sentence it ends. The last sentence has no `beat`: `play` moves
that end before the voice does, then `finish()`. Comment each move with its sentence
(worked example): a sentence added later moves every move after it.

- `tex(*parts, roles={substring: role})` builds a formula; each occurrence of a role
  substring becomes its own part in its role's colour. It raises when a role substring
  does not occur; one right after `_` or `^` stays inside its neighbour, uncoloured.
  `text(s, size=BODY)` builds words. Never `Text`, `MathTex` or colour constants.
- **A derivation is a list of `tex` lines chained by `TransformMatchingTex`**, which
  matches parts by TeX string: write each piece that survives as its own part with the
  same TeX in both lines, with the same `roles` on every line. Print
  `[p.tex_string for p in formula]` to find a part.
- **Kit blocks: build at the final size (rule 3), place, then animate**; measure
  `block.width`/`.height` after building (labels can stick out). `ROLES`, `fmt` and
  `number` read the course file when the scene starts: use them inside `construct`.
- **Drive a block only through its methods and trackers** (`block.<tracker>.animate.
  set_value(...)`, `FadeIn(block)`, `block.animate.move_to(...)`): animating a part pulls
  it out of the block and stops its updates. Reading a part's position is fine.
- **When no block fits**, manim primitives (`Axes` with `axis_config={"color":
  ROLES["muted"]}`, `ValueTracker`, `always_redraw`) coloured from `ROLES`. A mobject
  subclass of yours stores no data under a manim name (`points`, `color`, `width`,
  `height`, `name`, `target`).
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

```python
import math

import numpy as np
from manim import *

from forge.video.kit.classif import TwoDensities
from forge.video.scene_base import Lesson
from forge.video.style import ROLES, fmt, tex

MU0, MU1, SIGMA, PI0 = 0.0, 2.0, 1.0, 0.7          # X | Y=c ~ N(mu_c, sigma²), P(Y=0) = pi0
T_STAR = (MU0 + MU1) / 2 + SIGMA**2 / (MU1 - MU0) * math.log(PI0 / (1 - PI0))  # 1.4236
rng = np.random.default_rng(7)
Y = (rng.random(200) < 1 - PI0).astype(int)                   # class 1 with probability 0.3
X = rng.normal(np.where(Y == 1, MU1, MU0), SIGMA)             # each point drawn from its class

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
    return TwoDensities(MU0, SIGMA, MU1, SIGMA, pi0=PI0, threshold=threshold, **kwargs)

def zoom_to(scene, target, margin=1.25):
    """The camera move that shows ``target`` whole, centred, with a margin (rule 9)."""
    width = max(margin * target.width, margin * target.height * config.frame_width / config.frame_height)
    return scene.camera.frame.animate.scale_to_fit_width(width).move_to(target)

class Bayes(Lesson):
    def construct(self):
        two = densities(width=12.5, height=4.8).to_edge(DOWN, buff=0.5)  # 50 % of the height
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
        self.play(Restore(self.camera.frame), run_time=1)            # 2: written out, the
        self.beat(3, TransformMatchingTex(lines[0], lines[1]), FadeOut(widths))  # same constant
        self.play(TransformMatchingTex(lines[1], lines[2]), run_time=1.5)  # 3: it goes; the log
        self.play(*(e.animate.set_color(ROLES["highlight"]) for e in exps), run_time=0.8)
        self.beat(4, TransformMatchingTex(lines[2], lines[3]))       #    takes the exponentials
        self.beat(5, TransformMatchingTex(lines[3], lines[4]))       # 4: x² cancels
        self.play(TransformMatchingTex(lines[4], lines[5]), run_time=2)   # 5: the threshold:
        self.play(Create(middle), GrowArrow(shift), run_time=1.5)    # the middle, then the shift
        self.finish()

class Exemple(Lesson):
    def construct(self):
        two = densities(width=12.5, height=4.8, decimals=2).to_edge(DOWN, buff=0.5)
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
        self.beat(1, TransformMatchingTex(steps[0], steps[1]))
        self.play(TransformMatchingTex(steps[1], steps[2]), run_time=2)  # 1: seven thirds, then
        self.beat(2, TransformMatchingTex(steps[2], steps[3]),          #    the value moves
                  two.threshold.animate.set_value(T_STAR))           #    the threshold
        self.play(two.error(), run_time=1.2)                         # 2: its error
        self.finish()
```

`X`, `Y`: the sample other scenes scatter and count. The hypothesis and ±σ arrows come in
sentence 1, the shift in sentence 5; `fmt` writes the numbers, the value moves the threshold.

## 6. Check and render

```bash
forge video check videos/NN-slug                              # needs scenes.py
forge video render videos/NN-slug [--scene <id>] [--force]    # stale ones, in parallel; --force: fresh too
```

`check` prints each scene's plays, seconds and what moves (`transform`, `tracker`, `redraw`,
`animate`, `camera`, `kit`, `updater`) or `static`. **Zero static scenes**, and no scene
over 30 s with one or two plays.

A render is stale when `scenes.py`, `video_style.yaml`, its timing or `quality` changed,
so any `scenes.py` edit makes every scene stale: iterate with `--scene` at `quality: l`.
`LAYOUT` (text off the frame, cut or overlapping; formulas part by part after a camera
move) and `LATE` lines (a cue missed, a scene past its narration): **fix every one.**
Running manim yourself, give each process its own `--media_dir` (shared, LaTeX breaks).

## 7. Look at every frame: `forge video frames`

`forge video frames videos/NN-slug [--scene <id>] [--full]` writes `frames/<id>.png`: one
tile per sentence, one frame before the next starts (its move landed), the last one the
scene's last frame; `--full` also writes each tile at full size, `frames/<id>/NN.png`
from `00` (engine limit until fixed: without `--full` a re-render leaves older ones there:
pass `--full` whenever you will read them). **Open every sheet with the Read tool**, and
the full-size frames of every scene with formulas or small labels; check each tile:

- **Text:** nothing clipped, overlapping, under a curve or within 0.5 unit of the edge;
  every formula typeset (no `¡`, no missing glyph, no raw LaTeX).
- **Change:** each tile differs from the one before, by the change its sentence
  describes, and shows nothing not yet named (rules 4, 5).
- **Size, colour, meaning:** rule 3's sizes and minimums (full-size frames), no formula
  alone, each object in its role colour, one decimal separator (rules 2, 3, 10, 11); the
  tile shows what its sentence says, every line it names visible.

Fix `scenes.py`, re-render the scenes changed, rerun `frames`, look again.

## 8. Final build and assembly

Set `quality: m`, run `render` (every scene) and `frames`, read every sheet once more,
then `forge video assemble videos/NN-slug` (`lecture.mp4` with loudness normalised and
chapter markers, `lecture.srt`). Check the duration and that the chapters are the parts
(`ffprobe -v error -show_entries format=duration:chapter=start_time:chapter_tags=title
-of compact lecture.mp4`). `forge video build` runs `tts`, `render`, `assemble`,
`frames`: a first build.

## 9. Independent review

You read your frames knowing what you meant; a fresh reader sees what is there. **If
you can dispatch an agent**, give one a fresh context (no summary of your reasoning) and:

- **Inputs:** the video folder, `video.yaml`, `timings.json`, every `frames/<id>.png`
  (tiles: each sentence's move landed) and `forge video frames <dir> --scene <id> --full`,
  the chapter's blueprint entry and patterns, the source docs used.
- **Task:** per scene, per sentence (from 0, as `NN.png`): (1) is each claim right, its
  hypotheses stated? re-derive each formula, recompute each number in Python; (2) does
  the tile show what the sentence says, every named line visible? (3) does anything
  change unannounced, or stay still? (4) is text clipped, overlapping or too small, a
  formula alone? (5) does an object change colour, or the decimal separator? (6) does
  the video name a person, or contradict the slides without saying so?
- **Output:** one line per finding, `<scene id> <sentence k> <claim|picture|static|
  layout|colour|source> <what is wrong> <the fix>`, or `no findings`. Read-only.

Re-derive each finding before fixing it, then reassemble. **If you cannot dispatch an
agent**, finish everything else and report `review: pending` with the reviewer's inputs:
the orchestrator runs it with this contract.

## 10. Report

`lecture.mp4`'s path, duration, scenes, chapters; the outline; sources; kit blocks; the
`check` result; `pronunciation` and `qc_accept` entries; fixes after reading the frames;
the review's findings and fixes (or `review: pending` and its inputs); source errors
corrected; anything you could not do.

## Fix loop

| Change | Then run |
|---|---|
| a sentence of the narration | `tts` (that clip only), `render` (the scenes whose timing moved), `frames`, `assemble` |
| one scene in `scenes.py` | `render --scene <id>`, `frames`, `assemble` |
| `video_style.yaml` or `quality` | `render` (every scene), `frames`, `assemble` |
