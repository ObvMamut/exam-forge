---
name: video
description: Use when the user wants a narrated video lecture (voice-over, animated maths, subtitles) on a chapter or topic of an exam-forge course pack, a recap video of the whole course, or wants an existing video's narration, timing, scenes or frames fixed and re-rendered.
---

# Narrated video lecture

## Overview

`/video <chapter>` makes one chapter into a 15–20 minute narrated video in the style of
3Blue1Brown: a dark background, maths coloured by what each symbol stands for, pictures
that move to explain, almost no text on screen. `forge` does the exact parts: the voice,
one clip per sentence checked against its transcript, the measured timings, rendering
timed on those timings, subtitles, chapter markers, contact sheets, and a check that
flags static scenes. You do the teaching and the pictures.

The viewer has sat through the slides. What a video gives them that the slides cannot
is the idea **happening**: the threshold sliding while one error area shrinks and the
other grows, the squares of the residuals shrinking as the line turns. A scene that
shows a title and then reveals lines of text is a slide read aloud: the viewer would
learn as much from the PDF in a quarter of the time. Every rule in "The look" exists
to prevent that.

**Arguments:** `<chapter number | topic | recap> [--course <dir>]`. The course pack is
`course/` in the current directory unless `--course` names another directory. A topic is
matched against the blueprint's chapter titles; ask if it matches none or several.

**Output**, in the current directory:

```
videos/
  voice.yaml          # engine, voice, speed, lang: once per course (step 0)
  pronunciation.yaml  # word -> how the voice must say it: once per course, grows
  video_style.yaml    # the course's role colours (step 0)
  NN-slug/            # one video: NN = chapter number on two digits, slug in the course language
    video.yaml  scenes.py                                                # you write these
    audio/  timings.json  render/  build/  frames/  lecture.mp4  lecture.srt   # forge writes these
```

**Time.** `forge video tts` makes and checks about one sentence every 5–10 s on the CPU:
a 15-minute video (250–300 sentences) takes 20–40 minutes the first time. Run it in the
background and plan the scenes meanwhile. Rendering 40 scenes takes a few minutes.

## Hard rules

- **Everything you write goes in `videos/`** (scratch files in your scratchpad,
  `<scratch>` below). A video is private course material: never copy it, or anything
  from the pack, into the engine repository or any other git repository.
- **Never name a person connected with the course**: its teachers, the authors of its
  material, its students; never copy a slide's title page or footer. Names attached to
  the mathematics are fine (Bayes' rule, Newton's method).
- **One language:** narration and every word on screen in `course.yaml` `language`.
- **One notation:** the chapter's `notation` (blueprint) wins, then the slides', then the
  sheet's. The exam is written in this year's symbols.
- **Every number is recomputed in Python, every proof line re-derived** before it is
  narrated or drawn. Extracted PDF text loses minus signs, bars, hats, exponents; a
  transcript is a reading of a picture and can be misread.
- **Sources can be wrong.** A slide flagged `% slide error: <correct line>`, a pitfall
  that flags an official solution, a line that does not re-derive: teach the correct
  form, and say in one sentence what the slide or the correction prints, so the viewer
  rereading it is not confused.
- **`forge video tts` always runs with the transcript check.** `--no-qc` is for trying
  a sentence's sound in scratch, never for a video someone will watch: an unchecked clip
  can say a wrong number.
- **No report before you have looked at every contact sheet** (step 8) **and an
  independent reviewer has checked the finished video** (step 10).

## The look

Each rule has a reason and a test you can apply to a contact sheet (step 8).

**1. One moving picture carries each scene.** Decide what the viewer *sees change*
before writing a word; the narration then describes that change while it happens.

| Scene as planned | Verdict |
|---|---|
| "Show the least-squares formula and explain each term." | A slide: nothing moves. |
| "The residual squares shrink while the line turns, and the readout of their sum falls to its minimum; then the slope's formula assembles from coloured pieces that sit on the picture." | A scene. |
| "Three bullet points: the error, the threshold, the Bayes rule." | A slide. |
| "The threshold slides right: the class-0 error area shrinks, the class-1 area grows, their sum on a readout falls, then rises; the threshold stops at the minimum." | A scene. |

**2. Something changes during every sentence; nothing stays still longer than 6 s.**
A sentence longer than 6 s gets two moves (a term lights up, then a transform). The
last 1–2 s of a scene may hold: the viewer needs a moment on the result. Prefer changes
that last for the sentence (a term turns `highlight` and grows until the next transform
restores it, the camera moves in) over flashes (`Indicate`, `Flash`): a flash is over
before the sentence ends and leaves nothing on the contact sheet.

**3. At most two short lines of text on screen**, a formula counting as one line. No
titles, header bars, cards or columns of bullet points: the viewer is listening, and
reading competes with listening; the chapter markers name the parts. Words on screen
are labels sitting on the thing they name (`\hat Y = 1` on its region, `n = 40` on a
readout), a formula, or a number.

**4. Every formula is derived on screen, one move per transform.** A result appears by
`TransformMatchingTex` from the line before it, never by `Write` of the finished line
(only a proof's first line is written). How to turn a proof into transforms:

1. Write the proof as the source does, one line per algebraic move (expand the square,
   take the log, a term that does not depend on i leaves the sum), re-derived.
2. For each pair of consecutive lines, mark what stays (the same TeX, which will fly to
   its new place), what disappears and what appears. Write each piece that stays as its
   own part (step 5, "Drawing").
3. One transform per move, during the sentence that names the move. The move the exam
   grades (the cross term cancelling, the sign, the 1/n²) gets its own sentence and its
   own transform, and the camera zooms on it.

Symbols carry their role colour from their first appearance to the recap.

**5. Parameters move.** When the narration says "as θ grows", θ grows on screen: a
`ValueTracker` drives the picture (`always_redraw`), or a kit block's tracker or method
does. A readout (`DecimalNumber`) shows the quantity the sentence talks about while it
changes.

**6. The camera points.** To show a detail (one term of a formula, the corner where two
curves meet, one residual), zoom on it, then come back or end the scene there. Zoom
instead of drawing a box or an arrow around it.

**7. One colour, one meaning, for the whole course.** Colours come from roles
(`ROLES[...]`, `tex(..., roles=...)`), never from colour constants. The same object
keeps its role in every video of the course (step 0, `video_style.yaml`). A colour that
marks class 1 never marks a sign, a step or "important". Kit blocks colour their parts
by role themselves, and two blocks can draw the same object in two roles (a density in
`model` in one block, in `class0` in another): show each object through one block, and
check the colours on the sheets.

**8. The picture is big.** The frame is 14.2 × 8 units. The main picture fills at least
half the frame's width or two thirds of its height; a formula sits above it or beside
it and never squeezes it. Keep everything inside 13 × 7.2 units. Text is `BODY` (36) or
`SMALL` (28), never smaller on screen: at 720p smaller text blurs.

**9. The recap is a picture too.** The last scene brings back the chapter's key
pictures side by side, each with its one formula: not a list of sentences.

## 0. Once per course: voice, pronunciation, colours

Skip what exists: these files are shared by every video of the course, so that every
video sounds and looks the same.

**`videos/voice.yaml`**: the engine and the voice, from `course.yaml` `language`. The
only engine today is `piper`, whose voices are named `<locale>-<name>-<quality>`:

| `language` | `voice` (piper) |
|---|---|
| `fr` | `fr_FR-siwis-medium` |
| `en` | `en_US-lessac-medium` |
| any other | a `medium` voice of that language from the piper voice list (`voices.json` of `rhasspy/piper-voices` on Hugging Face), e.g. `de_DE-thorsten-medium` |

```yaml
engine: piper
voice: fr_FR-siwis-medium
speed: 0.85        # 1 is the voice's own pace, lower is slower: tuned in step 4
lang: fr           # the language the transcript check listens for
```

```bash
forge setup-video --engine <engine> --voice <voice>   # must exit 0; downloads once
```

If a tool is missing, stop and tell the user the command it prints (some need root).

**`videos/pronunciation.yaml`**: words the voice says wrong, mapped to a spelling it
says right. It starts empty (`{}`) and grows as step 4 finds misread words; every video
copies it into its own `video.yaml`. Keys match whole words, case-sensitively.

```yaml
k-means: ké minnes
```

**`videos/video_style.yaml`**: the role colours. The default roles are `data`
(observations: points, bars, samples), `param` (parameters and their values), `model`
(fitted curves, densities, decision rules), `error` (residuals, error areas,
misclassified points), `class0`, `class1` (groups), `highlight` (what the narration
points at now), `muted` (axes, earlier steps). Write as comments which object of the
course takes which role, and add a role for any other kind of object (a third class, a
second estimator), so that the next video uses the same colours:

```yaml
# data: the sample x_1..x_n · param: mu, sigma, the threshold t and their values
# model: fitted curves, the posterior · class0 / class1: the two classes, their densities
roles:
  class2: "#CD853F"   # a third class (a manim colour name such as BLUE_D also works)
```

## 1. Read the sources

Read everything before writing a sentence, in this order. The video teaches what the
course teaches, in its order, with its examples and its symbols.

1. `course.yaml`: `language`. `blueprint.json`: the chapter (`n`, `title`, `doc_ids`,
   `notation`, `out_of_scope`) and every pattern with `chapter == n`: `description`,
   `examples`, `occurrences`, `pitfalls`, `refs`, `source`, `in_slides`, `out_of_scope`.
2. **The slides doc** of the chapter (`sources/docs/<id>.txt`, a `doc_ids` entry of kind
   `slides`), in full: the primary source. Pages start `--- page N ---`; a page whose
   content is a picture carries its transcript after `[transcribed from the image on
   this page]`. Note the **order of ideas**, the **running examples** with their data
   and every number they compute, every definition, property and proof with its page,
   every `% slide error:` line and every out-of-syllabus marker.
3. **The chapter doc** (kind `chapter`): the proofs the slides skip, its equation
   numbers, its warnings. Where it differs from the slides on order or examples, the
   slides win.
4. **Every occurrence of the chapter's patterns**: open the correction doc at that item
   and read the question, its data and its full solution. These are the exam items you
   will work on screen.
5. `lectures/NN-*/lecture.json`, if the chapter's lecture exists: its derivations, exam
   steps and traps come from the same sources. Reuse its choices; still recompute what
   you show.

**Reading maths off a slide.** A transcript block beats the page's raw text. A formula
that matters (a definition, a result, a proof line, a number of an example) and has no
transcript: render the page and read the PNG.

```bash
pdftoppm -r 130 -png -f N -l N <deck.pdf> <scratch>/<doc-id>
```

`<deck.pdf>` is the doc's `pdf` in `sources/manifest.yaml`, relative to the course dir;
the PNG is `<scratch>/<doc-id>-NN.png`. Then re-derive every line in order and recompute
every number in Python; where a line does not follow, render the page and re-read it.

**No slides doc:** the chapter doc is the primary source; the slide-only rules (slide
order, `in_slides`, slide errors) do not apply. **Neither slides nor chapter doc:**
build from the labs and correction items in the chapter's `notation`, and say in the
first scene that this part is not in the course notes.

## 2. Outline

**Know the pictures you can have before planning them.** The kit is a set of animated
blocks for the pictures of a statistics course (data sets, a fitted line with its
residuals, clustering, Newton and gradient steps, densities and their areas, a
distribution function, discrete laws, likelihood, sampling distributions, Monte Carlo,
two class densities with a threshold, nearest neighbours, a confusion table, the
logistic curve). List it, then read the whole docstring of each block you consider:

```bash
forge video kit                 # every block: constructor, first paragraph, trackers, methods
forge video kit <module>        # one module, e.g. regression
forge video kit <Block>         # one block: its whole docstring, with a usage example
```

The docstring says what the block shows at first, what each method animates, and the
mathematics it draws (for example, which threshold a method moves to); never assume a
block's API or its maths from its name.

Write the outline in `<scratch>/outline.md`: one line per scene with its id, the
picture that moves (rule 1) and the block or primitives that draw it, the source (slide
page, equation, correction item, pitfall), and its part. Then check it against this:

**A chapter video: 15–20 minutes, 2,400–3,000 words, 30–45 scenes of 15–45 s.**

| Part | What the scenes do | Share |
|---|---|---|
| Question | the slides' running example and the question it asks, as a picture. No formula. | ~5 % |
| The idea | the answer's idea on that example: the picture moves until the answer is visible, before any symbol | ~15 % |
| Definitions | each definition: the picture, then its formula assembled from coloured parts that sit on the picture's pieces | ~20 % |
| Proofs | each derivation the exams ask ("show that", "derive"), one transform per move (rule 4) | ~25 % |
| Exam items | 2–3 real exam items from the occurrences, most frequent patterns first: the data drawn, the solution worked on screen, the final answer in the form the correction expects | ~20 % |
| Traps | the pitfalls of the chapter's patterns: the wrong move as students make it, shown, then the right one | ~10 % |
| Recap | the key pictures side by side with their formulas (rule 9) | ~5 % |

- **Follow the slides' order of ideas and their running examples**, with the same data
  (recomputed): the viewer recognises them and can map the video back to the deck.
- **Every pattern with two or more occurrences gets screen time.**
- **`in_slides: false` patterns** (asked by past papers, taught by no slide this year):
  a part of their own after the proofs, whose first sentence says that it comes from
  the past papers and not from this year's slides, naming the papers (« les examens de
  deux mille vingt-trois et deux mille vingt-cinq »).
- **`source: slides` patterns** (taught, never asked yet): one exam-style worked item on
  the slides' example, announced as taught this year and not asked yet.
- **`out_of_scope` topics** (the chapter's list, or a pattern with `out_of_scope:
  true`): one sentence at most, where the slides mention it, saying it is outside this
  year's syllabus. No scene of its own.
- **`chapter:` on the first scene of each part**: the player lists the parts, and the
  viewer can jump to "Exam items" the night before the exam.

**A recap video** (`recap`: the `slides` doc with `meta.recap: "true"`, in no chapter's
`doc_ids`, plus each chapter's blueprint): 10–15 minutes, one part per chapter in course
order, each part one picture and the two or three results to remember, with the
formulas the exams use. No proofs. Its `chapter:` markers name the chapters.

## 3. Narration: `video.yaml`

```yaml
title: Seuil de décision entre deux classes
engine: piper                # the four lines of videos/voice.yaml, copied
voice: fr_FR-siwis-medium
speed: 0.85
lang: fr
quality: l                   # l while iterating; m (720p) for the final build
pronunciation: {}            # videos/pronunciation.yaml, copied
scenes:
  - id: s01-question         # sNN-<slug>: scenes play in file order
    cls: Question            # its class in scenes.py
    chapter: La question     # first scene of a part only
    narration: >-
      Deux classes se chevauchent sur une même droite.
      Où faut-il placer le seuil pour se tromper le moins souvent ?
```

**Write it as it is spoken**, in the course's language. The transcript check (step 4)
must hear every number, sign and exponent of a sentence, in order, or the clip fails.

| On screen | Narration (French) | Narration (English) |
|---|---|---|
| n − 1 | n moins un | n minus one |
| σ² | sigma au carré | sigma squared |
| 1/2 | un demi | one half |
| 0,45 | zéro virgule quarante-cinq | zero point four five |
| x̄ | x barre | x bar |
| P(Y = 1 ∣ x) | la probabilité que Y vaille un sachant x | the probability that Y equals one given x |

- **No digits, symbols, Greek letters or abbreviations**: the voice misreads them and
  the subtitles show them. A sentence ends with `.` `?` or `!` and a space; no
  abbreviation with a period ("e.g.", "c.-à-d."): it splits the sentence in two. (The
  check spells numbers out in French and English only. In another language it compares
  digits as digits: write such a number in digits and give its spoken form in
  `pronunciation`.)
- **One idea per sentence, 8–20 words.** Each sentence is one subtitle and one
  animation cue: a sentence that says two things cannot be shown by one move.
- **Talk about the picture.** « La zone rose rétrécit », said while it shrinks; not
  « l'erreur de type un diminue » over a still frame.
- **Say what a formula means, not its glyphs**: « l'aire sous la courbe à droite du
  seuil », not « intégrale de t à plus l'infini de f zéro de x d x ».
- **Write so the recogniser can hear it.** A number word alone between commas
  (« classé un, à tort ») sounds like an interjection: write « rangé à tort dans la
  classe un ». Near-homophones (« cette aire », heard « ces terres ») fail: name the
  thing differently (« cette zone »).
- Use `>-` blocks: a `:` in plain YAML text breaks the file.

**Budget the words from the measured voice.** Write 3–4 scenes, run step 4, read the
rate the timings script prints (words per second of speech), then size everything: a
scene of n sentences lasting s seconds holds about `(s − 1 − 0.4 (n − 1)) × rate` words
(1 s closes each scene, 0.4 s separates its sentences). The whole video holds minutes ×
the overall words per minute. If that overall rate is above 165 words per minute, the
voice is too fast for a lecture: lower `speed` in `voice.yaml` and every `video.yaml`
(`fr_FR-siwis-medium` at 0.85 measured 165 on short scenes). Settle the narration
before writing scenes: a sentence edited later moves every cue after it in its scene.

## 4. Voice: `forge video tts`

```bash
forge video tts videos/NN-slug
```

It synthesises one clip per sentence, transcribes each clip back and compares; a clip
that fails is synthesised again with another seed, three tries in all. Clips are cached
by their text: a later run makes only new or edited sentences. It writes `audio/` and
`timings.json`, and exits 0 when every clip passed.

**When a sentence fails every try**, the command exits 1 and prints, on stderr, one
line per failed sentence: `scene <id>, sentence <n>: expected "…" heard "…" (<reason>)`.
Read what was heard:

1. **The voice said it wrong** (a word mangled, a number skipped, a term read in the
   wrong language), **or the recogniser heard a different word** (« hein » for « un »,
   « ses terres » for « cette aire »): reword the sentence (step 3), or add a
   `pronunciation` entry to `videos/pronunciation.yaml` and copy it into `video.yaml`.
   Rerun.
2. **The voice said it right and the recogniser wrote the same reading another way**
   (« 1/2 » for « un demi », « k means » for « k-means »): add the `qc_accept` entry the
   failure message prints to `video.yaml` (a list under `qc_accept:` of `{text: …,
   heard: …}`) and rerun. Never accept a different word or number: an accepted mistake
   is a wrong statement said with confidence.

**Read the timings.** Save this script once and run it after every `tts`:

```bash
cat > <scratch>/timings.py <<'EOF'
# python3 timings.py <video dir>: seconds per scene and per sentence, words, speaking rate
import json, sys
from pathlib import Path
scenes = json.loads((Path(sys.argv[1]) / "timings.json").read_text("utf-8"))["scenes"]
words = speech = total = 0
for sid, s in scenes.items():
    n = sum(len(x["text"].split()) for x in s["sentences"])
    spans = [x["end"] - x["start"] for x in s["sentences"]]
    words, speech, total = words + n, speech + sum(spans), total + s["duration"]
    print(f"{sid:24s}{s['duration']:6.1f} s {n:4d} words   " + " ".join(f"{d:.1f}" for d in spans))
print(f"total {total:.1f} s ({total / 60:.1f} min), {words} words, "
      f"{words / speech:.2f} words per second of speech, {words / total * 60:.0f} words per minute overall")
EOF
python3 <scratch>/timings.py videos/NN-slug
```

Every scene 15–45 s, every sentence under 6 s or planned with two moves, the total
15–20 minutes. Fix the words and rerun until it holds.

## 5. Scenes: `scenes.py`

One class per scene of `video.yaml`, named as its `cls`, a subclass of `Lesson`.
`Lesson` sets the background, the LaTeX template and the course's role colours, reads
the scene's measured sentence starts, and checks the layout. Its timing calls:

| Call | What it does |
|---|---|
| `self.beat(k, *anims)` | plays `anims` so that they **end when sentence k starts**: they fill the time from now to sentence k. `beat(1, ...)` at the start of a scene runs during sentence 0. |
| `self.at(k)` | waits until sentence k starts (nothing if it already has) |
| `self.play(*anims, run_time=s)` | a move of fixed length, before the `beat` that ends the sentence |
| `self.finish()` | holds the last frame to the end of the narration. Always last. |

A sentence with two moves: `self.play(first, run_time=1.5)`, then `self.beat(k + 1,
second)`. There is no cue after the last sentence: during it, `play` moves of fixed
length that end before the voice does, then `finish()`. A render prints `LATE` when a
cue was reached late or the scene ran past its narration.

**Drawing:**

- `tex(*parts, roles={substring: role})` builds a formula: each occurrence of a role
  substring becomes its own part, in its role's colour. `text(s, size=BODY)` builds
  words in the formulas' font. Never `Text`, `MathTex` or colour constants directly.
- **A derivation is a list of `tex` lines and a chain of `TransformMatchingTex`.** Parts
  are matched by their TeX string: the matched ones fly to their new place, the others
  fade out and in. So write each piece that survives from one line to the next as its
  own part with the same TeX in both lines, and give every line the same `roles`. To
  find a part's index, print `[p.tex_string for p in formula]`.
- **Kit blocks: build, position, then animate.** Build the block at the size you want
  it (its `width`/`height` arguments keep its labels at their font size), place it
  (`move_to`, `to_edge`, `next_to`), and only then add or fade it in. Measure
  `block.width`/`block.height` after building: labels can stick out of the size you
  asked for, and a block that ignores it can be scaled up (`scale_to_fit_height`).
  Never scale a block down below the size it was built for: its labels fall under
  `SMALL`.
- **Drive a block only through its methods and trackers.** `FadeIn(block)`,
  `block.animate.scale(...)/.move_to(...)`, its methods, and
  `block.<tracker>.animate.set_value(...)` are safe. Animating a part of a block
  (`block.cells[0][0].animate...`) pulls that part out of the block, and its updates
  stop. Reading a part's position (to aim the camera, to place a label) is fine.
- **Your own pictures**, when no block fits: manim primitives (`Axes` with
  `axis_config={"color": ROLES["muted"]}`, `ValueTracker`, `always_redraw`,
  `DecimalNumber`), coloured from `ROLES`, text from `text`/`tex`, the same rules. Read
  `ROLES[...]` inside `construct` or a function it calls, never at module level: the
  course's colours are loaded when the scene starts. A class of your own derived from a
  mobject never stores data under a name manim uses (`points`, `color`, `width`,
  `height`, `name`, `target`).
- **Camera:** `self.camera.frame.save_state()`, then
  `self.play(self.camera.frame.animate.scale(0.5).move_to(target))`, later
  `self.play(Restore(self.camera.frame))`, or end the scene zoomed in. Under a zoom of
  0.5 everything looks twice as big.
- Two `.animate` calls on the same mobject built before either plays share the last
  target: build the second after the first has played, or `Transform` to a copy.
- `DecimalNumber` and the kit's readouts print a decimal point. In a course written
  with a decimal comma, write numbers in formulas as `0{,}42`; mention the readouts'
  point in the report.

**Worked example.** Two scenes of a rendered video (French course; X | Y=0 ~ N(0, 1),
X | Y=1 ~ N(2, 1), π0 = 0.7). Sentences of `Erreur`: 0 « Regardons de près la classe
zéro, à droite du seuil. » 1 « Tout ce qui dépasse le seuil est rangé à tort dans la
classe un. » 2 « Quand le seuil avance vers la droite, cette zone rétrécit. » 3 « Mais
de l'autre côté, l'erreur sur la classe un grandit. » Sentences of `Exemple`: 0
« Prenons des moyennes zéro et deux, un écart type de un, et pi zéro égal à zéro
virgule sept. » 1 « Le seuil vaut un plus un demi logarithme de sept tiers, soit
environ un virgule quarante-deux. » 2 « Sur deux cents points simulés, ce seuil se
trompe vingt-huit fois, soit quatorze pour cent. »

```python
import math

import numpy as np
from manim import *

from forge.video.kit.classif import ConfusionTable, TwoDensities
from forge.video.scene_base import Lesson
from forge.video.style import ROLES, tex

MU0, MU1, SIGMA, PI0 = 0.0, 2.0, 1.0, 0.7
T_STAR = (MU0 + MU1) / 2 + SIGMA**2 / (MU1 - MU0) * math.log(PI0 / (1 - PI0))  # 1.4236

# Each symbol keeps its class colour in every formula of the video.
ROLE_OF = {
    r"\pi_0": "class0", r"f_0": "class0", r"\mu_0": "class0",
    r"\pi_1": "class1", r"f_1": "class1", r"\mu_1": "class1",
    r"0{,}7": "class0", r"0{,}3": "class1",  # the values of pi_0 and pi_1
}


def eq(*parts, **kwargs):
    """A formula coloured by ROLE_OF, keeping only the roles it contains."""
    joined = "".join(parts)
    return tex(*parts, roles={k: v for k, v in ROLE_OF.items() if k in joined}, **kwargs)


def densities(threshold=1.0, **kwargs):
    return TwoDensities(MU0, SIGMA, MU1, SIGMA, pi0=PI0, threshold=threshold, **kwargs)


class Erreur(Lesson):
    def construct(self):
        two = densities(width=12.5, height=6).move_to(0.2 * DOWN)  # build, place, then show
        self.add(two)
        self.camera.frame.save_state()
        tail = two.plane.c2p(2.0, 0.06)                     # reading a part's position is fine
        self.beat(1, self.camera.frame.animate.scale(0.5).move_to(tail))   # during sentence 0
        self.beat(2, two.threshold.animate.set_value(0.6))  # 1: the area beyond the threshold grows
        self.beat(3, two.threshold.animate.set_value(2.2))  # 2: the threshold moves right, it shrinks
        self.play(Restore(self.camera.frame), run_time=1.2) # 3: back to the whole picture,
        self.play(two.threshold.animate.set_value(2.6), run_time=1.2)  # the class-1 error grows
        self.finish()


class Exemple(Lesson):
    def construct(self):
        steps = [
            eq(r"t^\star", "=", r"\frac{\mu_0+\mu_1}{2}", "+", r"\frac{\sigma^2}{\mu_1-\mu_0}",
               r"\ln", r"\frac{\pi_0}{\pi_1}"),
            eq(r"t^\star", "=", r"\frac{0+2}{2}", "+", r"\frac{1}{2-0}", r"\ln", r"\frac{0{,}7}{0{,}3}"),
            eq(r"t^\star", "=", "1", "+", r"\frac{1}{2}", r"\ln", r"\frac{7}{3}"),
            eq(r"t^\star", r"\approx", r"1{,}42"),
        ]
        for s in steps:
            s.scale(1.4)                                    # alone on screen: big
        self.play(Write(steps[0]), run_time=1.5)            # sentence 0: the general result,
        self.beat(1, TransformMatchingTex(steps[0], steps[1]))   # then the numbers replace the symbols
        self.play(TransformMatchingTex(steps[1], steps[2]), run_time=2)  # sentence 1: simplify,
        self.beat(2, TransformMatchingTex(steps[2], steps[3]))           # then the value
        rng = np.random.default_rng(7)                      # 28 errors in 200, recomputed in Python
        y = (rng.random(200) < 1 - PI0).astype(int)
        y_hat = (rng.normal(MU1 * y, SIGMA) > T_STAR).astype(int)
        table = ConfusionTable(np.zeros((2, 2))).scale_to_fit_height(5.6).to_edge(DOWN, buff=0.3)
        self.play(steps[3].animate.scale(1 / 1.4).to_edge(UP, buff=0.5), FadeIn(table), run_time=0.8)
        self.play(table.fill(list(zip(y, y_hat)), batch=True), table.error_rate(), run_time=3.5)
        self.finish()                                       # sentence 2 ends on the filled table
```

## 6. Check the motion: `forge video check`

```bash
forge video check videos/NN-slug
```

It needs `scenes.py`. One row per scene: its plays, its seconds and what moves in it
(`transform`, `tracker`, `redraw`, `animate`, `camera`, `kit`, `updater`), or `static`.
**Zero static scenes.** A scene of more than 30 s with only one or two plays is static
in all but name: give each sentence its move (rule 2).

## 7. Render

```bash
forge video render videos/NN-slug                     # every stale scene, in parallel
forge video render videos/NN-slug --scene s03-bayes   # one scene, stale or not
```

Iterate at `quality: l`. Under each scene, the render prints `LAYOUT` lines (text
outside the frame, cut by its edge, or overlapping other text) and `LATE` lines (a cue
reached late, a beat with no time left, a scene running past its narration). **Fix every
one**, with a single exception: a zoom into part of a formula reports that formula as
"cut by the frame edge", because the check sees a formula as one block of text. Confirm
on the sheet that the zoom shows what you meant, and say so in the report.

A render is stale when `scenes.py` or `videos/video_style.yaml` is newer than it (so
any edit of `scenes.py` makes every scene stale) or when its timing changed. A
`quality` change does **not** make it stale.

If you run manim yourself (a quick preview), give each process its own `--media_dir`:
manim processes sharing one corrupt each other's LaTeX files. `forge video render`
already does.

## 8. Look at every frame: `forge video frames`

```bash
forge video frames videos/NN-slug
```

It writes `frames/<id>.png` for each scene: a contact sheet whose tiles are, left to
right and top to bottom, the frame 0.1 s before each sentence ends, then the scene's
last frame. **Open every sheet with the Read tool** and check every tile:

- **Text:** nothing clipped, overlapping, off the frame or under a curve; every formula
  typeset (no `¡`, no missing glyph, no raw LaTeX).
- **Change:** the tile differs from the previous one (rule 2). An identical tile means
  the sentence was spoken over a frozen picture, or its only move was a flash: give it
  a move that lasts.
- **Size:** the main picture fills at least half the frame's width or two thirds of its
  height; no text smaller than `SMALL` (rule 8).
- **Colour:** each colour means one thing (rule 7), and each symbol keeps the colour it
  had in the scenes before.
- **Meaning:** the tile shows what its sentence says, as the sentence ends.

**A tile caught mid-transform** (ghost glyphs, a formula half morphed) is usually
timing, not a fault: a `beat` ends when the *next* sentence starts, 0.4 s after the
tile. Look at the landed frame:

```bash
ffmpeg -loglevel error -y -ss <start of the next sentence + 0.05> -i videos/NN-slug/render/<id>.mp4 -frames:v 1 <scratch>/landed.png
```

(sentence starts are in `timings.json`, seconds from the scene's start). If that frame
is wrong too, fix the scene.

Fix in `scenes.py`, re-render only the scenes you changed (`--scene`), rerun `frames`,
and look again at the sheets you changed. Repeat until every sheet passes.

## 9. Final build and assembly

1. Set `quality: m` in `video.yaml`, `touch videos/NN-slug/scenes.py` (a quality change
   alone re-renders nothing), and run `forge video render videos/NN-slug`.
2. Check that every render has the same height (720 at `m`), or the joined video breaks:
   `for f in videos/NN-slug/render/*.mp4; do ffprobe -v error -select_streams v -show_entries stream=height -of csv=p=0 "$f"; done`
3. `forge video frames videos/NN-slug`, and look at every sheet once more.
4. Assemble and check:

```bash
forge video assemble videos/NN-slug
ffprobe -v error -show_entries format=duration:chapter=start_time:chapter_tags=title -of compact videos/NN-slug/lecture.mp4
```

`assemble` writes `lecture.mp4` (scenes joined, loudness normalised, chapter markers)
and `lecture.srt` (one subtitle per sentence, at its measured time). Check the duration
(15–20 min) and that the chapters are the parts of step 2.

## 10. Independent review

You looked at your frames knowing what you meant; a fresh reader sees what is there.
Dispatch one agent with a fresh context (pass no summary of your reasoning) and this
contract:

- **Inputs:** the paths of `video.yaml` (the narration), `timings.json`, every
  `frames/<id>.png`, the chapter's blueprint entry and patterns, and the source docs you
  used (slides doc, chapter doc, the correction docs and their items).
- **Task:** for each scene, sentence by sentence: (1) is each claim right? re-derive
  each formula and recompute each number in Python from the sources; (2) does the
  sentence's tile show what the sentence says? (3) is a tile identical to the one
  before, or is text clipped, overlapping or too small? (4) does a colour mean two
  things, or a symbol change colour between scenes? (5) does the video name a person,
  or contradict the slides without saying so?
- **Output:** one line per finding, `<scene id> <sentence n> <claim|picture|static|
  layout|colour|source> <what is wrong> <the fix>`, or `no findings`. Read-only: it
  edits nothing.

Re-derive each finding yourself before acting on it. Fix those that hold, rerun what
they touch (fix loop below), look at the changed sheets again, and reassemble.

## 11. Report

Tell the user: the path of `lecture.mp4`, its duration, the number of scenes and
chapters, the outline (parts and scenes), the sources used (doc ids, exam items), the
kit blocks used, the `forge video check` result, the pronunciation and `qc_accept`
entries added, any LAYOUT finding left and why, what you fixed after looking at the
frames, what the reviewer found and what you did, any source error the video
corrects, and anything you could not do.

## Fix loop

| Change | Then run |
|---|---|
| a sentence of the narration | `tts` (only that clip is made again), `render` (the scenes whose timing moved; every scene if `scenes.py` changed since), `frames`, `assemble` |
| one scene in `scenes.py` | `render --scene <id>`, `frames`, `assemble` |
| `video_style.yaml` | `render` (every scene), `frames`, `assemble` |
| `quality` | `touch scenes.py`, `render` (every scene), `frames`, `assemble` |

`forge video build videos/NN-slug` runs `tts`, `render`, `assemble` and `frames` in a
row: for a first full build, not for a fix.

## Common mistakes

| Mistake | Fix |
|---|---|
| A scene that is a title and lines of text | Rule 1: decide what moves first; text is a label or a formula |
| Header bar, bullet list, card, a title on every scene | Rule 3: at most two short lines; chapter markers name the parts |
| A formula written whole with `Write` | Rule 4: `TransformMatchingTex` from the line before |
| A sentence spoken over a frozen picture, or over a flash | Rule 2: a move that lasts for the sentence |
| Colour constants (`BLUE`, `YELLOW`) in `scenes.py` | `ROLES[...]` and `tex(roles=...)` |
| One object shown by two blocks in two colours | One block per object; check the colours on the sheets |
| A block scaled down to fit | Build it at that size (`width`, `height`); measure it |
| A block animated before it is placed | Build, position, then animate |
| A kit block's sub-part animated directly | Its methods and trackers only |
| A block's API or maths guessed from its name | `forge video kit <Block>`: read the whole docstring |
| Digits, symbols or Greek letters in the narration | Spoken forms: « n moins un », « sigma au carré » |
| A number word alone between commas, a near-homophone | Reword so it can only be heard one way |
| `--no-qc` on a real video | Never: an unchecked clip can say a wrong number |
| A `qc_accept` entry for a different word or number | Only for the same reading written differently; else reword |
| Scenes written before measuring the voice | `tts` first; budget words from the measured rate |
| `beat(k, ...)` read as "during sentence k" | It ends when sentence k starts: it shows sentence k − 1 |
| LATE or LAYOUT lines left in the render output | Fix every one (a zoom into a formula excepted, checked on the sheet) |
| Contact sheets not opened | Read every `frames/<id>.png`, every tile |
| The final build left at `quality: l`, or half of it | `quality: m`, `touch scenes.py`, render all, check the heights |
| A slide's number or proof copied as read | Recompute, re-derive; correct a slide error out loud |
| A teacher's name or a slide footer on screen or in the narration | Never |
| An out-of-scope topic given a scene | One sentence at most |
| An `in_slides: false` pattern mixed into the slides' parts | Its own part, announced as coming from the past papers |
