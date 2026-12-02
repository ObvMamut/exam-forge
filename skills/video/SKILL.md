---
name: video
description: Use when the user wants a narrated video lecture (voice-over, animated maths, subtitles) on a topic or chapter of a course pack, or wants an existing video's narration, timing, scenes or frames fixed and re-rendered.
---

# Narrated video lecture

## Overview

`/video <topic>` makes an 8–12 minute narrated lecture: a voice reads your script, manim
animations follow the voice sentence by sentence, and subtitles come from the script.
`forge` does the exact parts (speech synthesis, rendering timed to the audio, assembly,
subtitles, keyframes). You do the judgment: what to teach, how to say it, what to show,
and checking every frame.

A video is only as good as its worst frame. Overlapping text, a formula cut at the edge
or a LaTeX glyph error is visible to every viewer for the whole scene: you view every
keyframe and fix what you see before you report.

**Arguments:** `<topic>`: a chapter number, a lecture folder name (`NN-slug`) or a topic
in words. The course pack is `course/` in the current directory unless `--course` names
another directory. Output: `videos/NN-slug/` in the current directory.

## Hard rules

- **Everything you write goes in `videos/NN-slug/`** (scratch files in your scratchpad).
  It holds private course material: never copy any of it into a git repository.
- **Never quote personal data** from lab docs: names, student numbers, e-mails.
- **Notation is the course's**: the symbols, names and conventions of its sheets and
  corrections, never a textbook's. Narration language = `course.yaml` `language`.
- **Lab docs:** a `statement` variant gives exercise text only; code style comes from
  `student` and `solution` variants.
- **Every number on screen is recomputed** (Python), never copied blind. When a
  correction is itself wrong (its pattern's `pitfalls` flag it), teach the right version.
- **No report before every keyframe has been viewed** (step 6).

## 0. Toolchain and voice

The narrator speaks the course's language. Pick the voice from `course.yaml` `language`:

| `language` | voice |
|---|---|
| `fr` | `fr_FR-siwis-medium` |
| `en` | `en_US-lessac-medium` |
| any other | a `medium` voice of that language from the piper voice list (`voices.json` of `rhasspy/piper-voices` on Hugging Face), named `<locale>-<name>-medium`, e.g. `de_DE-thorsten-medium` |

```bash
forge setup-video --voice <voice>   # must exit 0; it downloads the voice once
```

If a tool is missing, stop and tell the user the command it prints (some need root).

## 1. Outline

Pick `NN-slug`: `NN` = the blueprint chapter number of the topic (`chapters[].n`, two
digits), `slug` = the topic in kebab-case in the course's language.

- **If `lectures/NN-*/lecture.json` exists, it is the outline**: follow its steps in
  order, with the same examples, exam steps and traps.
- **Otherwise build the outline from the course pack:**
  1. the chapter doc(s) of the topic (`sources/docs/chNN.txt`), for definitions,
     notation and the running example;
  2. the lab docs in the chapter's `doc_ids`, for the practical side;
  3. the blueprint patterns with this `chapter`, most frequent first, with their
     `pitfalls`;
  4. the correction items in those patterns' `occurrences`: open
     `sources/docs/<doc>.txt` and read each item and its solution.

  A topic the chapter docs do not cover (a chapter added for it in the blueprint) is
  built from its lab and correction docs plus standard material, written in the
  course's notation.

The outline, in this order:

| Part | Content | Share |
|---|---|---|
| Title | what the video covers, in one breath | 20–30 s |
| Intuition | the problem on one running example, before any formula | ~15 % |
| Formulas | definitions and results built up one line at a time; the derivation of each result an exam asks to show | ~35 % |
| Worked examples | 1–3 real correction items, numbers and wording from the papers, solved step by step | ~25 % |
| Traps | the blueprint pitfalls of the topic, one line each | ~10 % |
| Summary | the 3–4 things to remember | 20–30 s |

Every pattern with two or more occurrences gets screen time. Write the outline as a
list of scenes (one idea each) before writing any narration.

## 2. Script: `video.yaml`

```yaml
title: <topic title>
voice: <voice>         # the voice of step 0, from course.yaml language
quality: m             # 720p; h = 1080p
length_scale: 1.25     # speaking pace: > 1 is slower (1.0 = the voice's default)
scenes:
  - id: s01-intro      # sNN-<slug>: scenes play in file order
    cls: Intro         # the scene class in scenes.py
    narration: >-
      First sentence.
      Second sentence.
```

**Narration is written as it is spoken**, in the course's language:

- Numbers, symbols and formulas in words: "x indice i", "pi de x", "un demi",
  "zéro virgule quarante-cinq", "trente pour cent" in French; "x sub i", "pi of x",
  "one half", "zero point four five", "thirty percent" in English. No digits, symbols,
  Greek letters, code or abbreviations: the voice misreads them and they end up in the
  subtitles.
- One idea per sentence. A sentence ends with `.` `?` or `!` and a space: each sentence
  is one subtitle cue **and** one animation cue (step 3). No abbreviation with a period
  ("e.g.", "c.-à-d."): it splits a cue in two.
- Use `>-` blocks (a `:` in plain YAML text breaks the file).
- Budget: about 140 words per minute, 8–12 min in total, every scene 20–60 s.

**Measure before writing any scene.** Durations come from the real voice, not from
word counts:

```bash
forge video tts videos/NN-slug
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); [print(f"{k:28s}{v:6.1f}") for k,v in d.items()]; print("total", round(sum(d.values())/60, 2), "min")' videos/NN-slug/durations.json
```

Every scene 20–60 s and the total 8–12 min (aim for 9–11.5: rendering never shortens
a scene). Fix the words, then re-run. **Settle the narration now**: any later edit of
`video.yaml` re-synthesises every scene and makes every render stale.

## 3. Scenes: `scenes.py`

Start from this header. It sets the LaTeX template, the palette, and a `Lesson` base
class with sentence cues and an automatic layout check.

```python
from pathlib import Path

import numpy as np
from manim import *

from forge.video.pipeline import load_spec, split_sentences
from forge.video.scene_base import NarratedScene

# T1 + lmodern: accents, and text-mode < > print as < > (the default prints ¡ ¿).
TEMPLATE = TexTemplate()
TEMPLATE.add_to_preamble(r"\usepackage[T1]{fontenc}\usepackage{lmodern}")
config.tex_template = TEMPLATE

ACC, GOOD, BAD, MUTED = YELLOW, GREEN_C, RED_C, GREY_B   # + one colour per topic object
BODY, SMALL = 34, 28                                      # font sizes; never below 24
SPEC = load_spec(Path.cwd())                              # manim runs in the video dir
TEXTLIKE = (Text, MarkupText, SingleStringMathTex, DecimalNumber)


class Lesson(NarratedScene):
    """NarratedScene + sentence cues + a layout check after every play()."""

    def setup(self):
        scene = next(s for s in SPEC.scenes if s.cls == type(self).__name__)
        sentences = split_sentences(scene.narration)
        total, done, self.cues = sum(map(len, sentences)), 0, []
        for s in sentences:  # same timing model as the subtitles
            self.cues.append(self.budget * done / total)
            done += len(s)
        self._seen = set()

    def at(self, k):
        """Wait until sentence k (0-based) of this scene's narration starts."""
        dt = self.cues[k] - self.renderer.time
        if dt >= 1 / self.camera.frame_rate:
            self.wait(dt)

    def play(self, *args, **kwargs):
        super().play(*args, **kwargs)
        self.check_layout()

    def check_layout(self):
        """Print LAYOUT warnings: text off-frame, or text overlapping text."""
        found = {}

        def walk(m):
            if isinstance(m, TEXTLIKE):
                found[id(m)] = m
            else:
                for sub in m.submobjects:
                    walk(sub)

        for m in self.mobjects:
            walk(m)
        # A Tex parent has no fill of its own: look at its glyphs.
        texts = [t for t in found.values() if max(
            (g.get_fill_opacity() for g in t.family_members_with_points()), default=0) > 0.05]
        label = lambda t: getattr(t, "text", None) or getattr(t, "tex_string", None) or type(t).__name__
        w, h = config.frame_width / 2 - 0.1, config.frame_height / 2 - 0.1
        boxes = [(t, t.get_corner(DL), t.get_corner(UR)) for t in texts]
        for t, lo, hi in boxes:
            if (lo[0] < -w or hi[0] > w or lo[1] < -h or hi[1] > h) and id(t) not in self._seen:
                self._seen.add(id(t))
                print(f"LAYOUT {type(self).__name__} t={self.renderer.time:.1f}: off-frame {label(t)!r}")
        for i, (a, alo, ahi) in enumerate(boxes):
            for b, blo, bhi in boxes[i + 1:]:
                ix = min(ahi[0], bhi[0]) - max(alo[0], blo[0])
                iy = min(ahi[1], bhi[1]) - max(alo[1], blo[1])
                if ix > 0.05 and iy > 0.05 and (id(a), id(b)) not in self._seen:
                    self._seen.add((id(a), id(b)))
                    print(f"LAYOUT {type(self).__name__} t={self.renderer.time:.1f}: "
                          f"overlap {label(a)!r} / {label(b)!r}")


def header(text):
    # Pango prints ' as a straight typewriter quote: use the typographic one.
    t = Text(text.replace("'", "\u2019"), font_size=38, weight=BOLD).to_edge(UP, buff=0.35)
    rule = Line(LEFT, RIGHT, color=ACC, stroke_width=3).set_width(t.width + 0.4)
    return VGroup(t, rule.next_to(t, DOWN, buff=0.12))
```

One scene per `video.yaml` entry, named as its `cls`:

```python
class Threshold(Lesson):
    def construct(self):
        self.add(header("Decision threshold"))
        self.at(0)                       # sentence 0 starts
        self.play(Create(axes), Create(curve), run_time=2)
        self.at(1)                       # sentence 1: the animation that illustrates it
        self.play(Write(rule))
        ...
        self.finish()                    # always last: holds the frame to the end of the voice
```

- **Sync:** call `self.at(k)` before the animation that shows sentence `k`. Keep each
  beat's animations shorter than its sentence (`run_time` 1–2 s); otherwise later beats
  drift and the scene outlasts its narration. The last beat ends at least 1 s before the
  voice does (a short `FadeIn`, not a `Write`): the end keyframe is the last frame.
- **Layout:** header at the top; content in y ∈ [−3.7, 2.8], x ∈ [−6.8, 6.8]. Position
  with `next_to`, `arrange`, `to_edge`, `align_to`. At most ~6 text lines on screen:
  fade a block out before the next one takes its place.
- **Text:** `Tex` for any line that mixes words and maths (one font, one baseline),
  `MathTex` for formulas, `Text` only for headers. Two-line `Tex`: `\\` with
  `tex_environment="flushleft"`. LaTeX wraps a line that is too long on its own, so
  keep lines short (about 60 characters at `BODY`) or break them yourself. No « » in
  `Tex` (they print as ≪ ≫).
- **Lists:** one `Tex(*parts, tex_environment="flushleft")` with a `\\[6pt]` after
  each item, then reveal `tex[i]` part by part. Separate rows put together with
  `arrange()` are spaced by their glyphs' bounding boxes, so the gaps come out uneven.
- **Colours:** one palette at the top of the file, one meaning per colour for the whole
  video (e.g. each class or group, highlight, correct, error). A colour that stands for
  a group never marks anything else (a sign, a parameter value). Shaded zones and bars
  behind points get `set_z_index(-1)`, or they cover the points.
- **Show, don't list:** `Axes` + `plot` for curves, `DashedLine` for thresholds,
  `MathTable`/`Table` for tables (highlight a cell with `get_highlighted_cell`, then
  `self.add_foreground_mobject(table.get_entries())` so the numbers stay on top),
  `Code` for code (reveal `code.code_lines[i:j]`), `ValueTracker` + `always_redraw`
  for a parameter that changes, `Brace` for groups, animated moves for procedures.
- **Don't index MathTex glyphs** (`eq[0][4]`): split the formula into several
  `MathTex` and position those.

**Preview before the full build** (last frame and LAYOUT warnings, ~1 min for all
scenes). Run manim with the Python of the `forge` that passed `setup-video`, one media
dir per process (parallel runs sharing a dir corrupt each other's LaTeX):

```bash
# forge run through `uv run forge` in its repo: PY="uv run --project <repo> python"
PY="$(dirname "$(readlink -f "$(command -v forge)")")/python"   # an installed forge
$PY -c 'import manim' || echo "wrong Python: no manim"
cd videos/NN-slug
FORGE_SCENE_DURATION=<seconds from durations.json> $PY -m manim -ql -s --disable_caching \
    --media_dir <scratch>/pv/<Cls> scenes.py <Cls> 2>&1 | grep -E "LAYOUT|Error"
```

View each `<scratch>/pv/<Cls>/images/scenes/*.png`. Fix every LAYOUT warning and
every error before step 4.

## 4. Build

```bash
forge video build videos/NN-slug
```

It writes `audio/`, `render/`, `build/`, `lecture.mp4`, `lecture.srt` and
`frames/<id>_{mid,end}.png`. Keep the build log: grep it for `LAYOUT`.

## 5. Check timing

```bash
cd videos/NN-slug
ffprobe -v error -show_entries format=duration -of csv=p=0 lecture.mp4   # 480–720 s
grep -c -- '-->' lecture.srt                                             # > 0
for f in render/s*.mp4; do id=$(basename "$f" .mp4)
  echo "$id $(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")"
done                                     # each <= its durations.json value + 0.1
```

A render longer than its audio leaves silence at the end of the scene: shorten that
scene's animations.

## 6. View every keyframe

Open **every** `frames/<id>_mid.png` and `frames/<id>_end.png` with the Read tool. For
each, check: no text overlaps text or a curve label, nothing cut at an edge, every
formula renders (no `¡`, no missing glyph, no raw LaTeX), colours keep their meaning,
the frame illustrates its narration.

Then check sync on one 30 s stretch: take 4–6 consecutive cue start times from
`lecture.srt`, grab a frame one second after each, and check each shows what its
sentence says:

```bash
ffmpeg -loglevel error -ss <cue start + 1 s> -i lecture.mp4 -frames:v 1 <scratch>/cue_<n>.png
```

A mid frame often lands in the middle of a transition, and a scene's busiest state can
fall between mid and end. Grab extra frames with the same command at the cues of those
sentences, and view them like the keyframes.

**Fix loop.** Edit `scenes.py`, then re-render **only** the changed scenes and
reassemble:

```bash
forge video render videos/NN-slug --scene <id>     # once per changed scene
forge video assemble videos/NN-slug
forge video frames videos/NN-slug
```

Do not run `build` after editing `scenes.py`: every render depends on `scenes.py`, so
`build` re-renders all scenes. View the new frames of every scene you touched.

A narration fix is `forge video tts`, then the same three commands for the scenes whose
narration changed. `tts` re-synthesises every scene and the voice is not deterministic
(durations move by 1–2 %); `assemble` pads each scene to the longer of video and audio,
so the untouched scenes stay in sync.

## 7. Report

Tell the user: the path of `lecture.mp4`, its duration, the number of scenes and
subtitle cues, the outline (scene titles), the sources used (doc ids), what you fixed
after viewing the frames, and anything you could not fix.

## Common mistakes

| Mistake | Fix |
|---|---|
| Scenes written before measuring the voice | `forge video tts` and fix durations first |
| Digits, symbols, Greek letters in the narration | Write them as spoken |
| "e.g." or "c.-à-d." in the narration | Its period splits the cue: rephrase |
| Default LaTeX template | The T1 header: otherwise `<` prints as `¡` |
| French guillemets in `Tex` | They print as ≪ ≫: use plain quotes or none |
| Parallel manim runs sharing a media dir | "latex failed" / "does not support converting .dvi": one media dir each |
| Text placed with absolute y for every line | `next_to` / `arrange`; let LAYOUT warnings catch the rest |
| Animations longer than their sentence | Scene outlasts the voice: shorter `run_time` |
| `build` after a one-scene fix | Re-renders everything: `render --scene`, `assemble`, `frames` |
| Narration edited after the first build | Every scene re-synthesised: settle the script in step 2 |
| Only some frames viewed | All mid and end frames, plus one sync stretch |
| End frame caught mid-animation | The last beat finishes 1 s before the voice: short `FadeIn` |
| A `Tex` line wraps to a third line | Shorter line, or your own `\\` |
| List rows unevenly spaced | One multi-part `Tex` with `\\[6pt]`, not `arrange()` |
| A correction's number copied with its typo | Recompute; the pitfalls flag known errors |
