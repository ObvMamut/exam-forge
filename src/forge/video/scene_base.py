"""Base class for narrated scenes, timed on the measured narration.

``forge video render`` runs manim in the video project with
``FORGE_SCENE_ID=<id>``. ``Lesson`` reads that scene's sentence starts from
``timings.json`` as ``cues`` and its length as ``budget``; animations are then
placed on the sentences::

    class Mean(Lesson):
        def construct(self):
            eq = tex(r"\\bar x = \\frac{1}{n}\\sum x_i", roles={r"\\bar x": "data"})
            self.beat(1, Write(eq))     # written during sentence 0, done when 1 starts
            self.at(2)                  # hold until sentence 2 starts
            self.play(self.camera.frame.animate.scale(0.6).move_to(eq))
            self.finish()               # hold the last frame until the voice ends

A scene that continues the previous scene's picture rebuilds it: it builds
the blocks again and ``settle``s the animations that brought them there
(``bars.to_proportions()``, ``knn.grow(4)``, ``reveal_*()``), which applies
them before the first frame, with no frame written and no time spent, so the
cut shows no earlier state.

Rendered alone with ``manim`` (no ``FORGE_SCENE_ID``) a scene has one cue at 0
and no budget: ``at`` does not wait, every beat (``beat(0, ...)`` too) lasts
``DEFAULT_BEAT``.

A layout check runs in ``at``, ``beat`` and ``finish``: text outside or cut by
the camera frame (after a zoom or pan, a formula part by part, and other text
only when centred in the view), and text overlapping text. Its findings and late cues are printed once, at the end
of the scene, to stderr: one line per finding, starting ``LAYOUT <id>`` or
``LATE <id>``.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from itertools import combinations
from pathlib import Path

from manim import (
    DL, UR, Animation, DecimalNumber, MarkupText, MathTex, Mobject, MovingCameraScene,
    SingleStringMathTex, Text, config,
)
from manim.animation.animation import prepare_animation

from forge.video.qc import written_words
from forge.video.spec import SceneTiming, SentenceTiming, read_timings
from forge.video.style import apply_style

__all__ = [
    "DEFAULT_BEAT", "FRAME_TOLERANCE", "Lesson", "NarratedScene", "TEXTLIKE",
    "cues_of", "late_by", "layout_issues", "run_time_to", "scene_timing", "wait_before",
]

# Mobjects the layout check treats as one block of text; it does not look
# inside them (a MathTex is a SingleStringMathTex).
TEXTLIKE = (Text, MarkupText, SingleStringMathTex, DecimalNumber)

# Overlap, in scene units, below which two texts only touch.
MIN_OVERLAP = 0.05
# Distance to the frame edge, in scene units at the default zoom, that counts
# as cut: glyphs flush with the edge look cropped.
EDGE_MARGIN = 0.1
# Run time of a beat when the scene is rendered outside the pipeline.
DEFAULT_BEAT = 1.0
# How far, in scene units, the camera frame may drift from the default one
# and still count as unmoved.
FRAME_TOLERANCE = 0.01

Box = tuple[float, float, float, float]  # x0, y0, x1, y1


# --- cue arithmetic (pure) --------------------------------------------------------


def scene_timing(project: Path, scene_id: str | None) -> SceneTiming | None:
    """The measured timing of ``scene_id``; None outside the pipeline (no id)."""
    if not scene_id:
        return None
    timings = read_timings(project)
    if scene_id not in timings.scenes:
        raise SystemExit(
            f"scene {scene_id!r} has no timing in {project / 'timings.json'}: "
            f"run `forge video tts {project}`"
        )
    return timings.scenes[scene_id]


def _same_word(a: str, b: str) -> bool:
    """Whether ``a`` and ``b`` are the same word, case and Unicode form aside."""
    return unicodedata.normalize("NFC", a).casefold() == unicodedata.normalize("NFC", b).casefold()


def cues_of(timing: SceneTiming | None) -> list[float]:
    """Sentence start times; a single cue at 0 without timing or sentences."""
    if timing is None or not timing.sentences:
        return [0.0]
    return [s.start for s in timing.sentences]


def wait_before(cue: float, now: float, frame_rate: float) -> float:
    """Seconds to wait from ``now`` to ``cue``; 0 when less than a frame is left."""
    left = cue - now
    return left if left >= 1 / frame_rate else 0.0


def run_time_to(cue: float, now: float, frame_rate: float) -> float:
    """Run time of an animation from ``now`` that ends at ``cue``: at least one frame."""
    return max(cue - now, 1 / frame_rate)


def late_by(cue: float, now: float, frame_rate: float) -> float:
    """How far ``now`` is past ``cue``; 0 within one frame.

    manim's clock moves by whole frames, so an animation timed to end at a cue
    may overshoot it by up to one frame.
    """
    over = now - cue
    return over if over > 1 / frame_rate else 0.0


# --- layout geometry (pure) ---------------------------------------------------------


def _against_frame(box: Box, frame: Box, margin: float) -> str | None:
    """"outside", "cut" (across the frame edge or in the ``margin`` band inside it) or None."""
    x0, y0, x1, y1 = box
    fx0, fy0, fx1, fy1 = frame
    if x1 <= fx0 or x0 >= fx1 or y1 <= fy0 or y0 >= fy1:
        return "outside"
    if x0 < fx0 + margin or y0 < fy0 + margin or x1 > fx1 - margin or y1 > fy1 - margin:
        return "cut"
    return None


def layout_issues(
    texts: list[tuple[str, Box]], frame: Box, margin: float = 0.0,
    min_overlap: float = MIN_OVERLAP, moved: bool = False,
    parts: list[list[tuple[str, Box]] | None] | None = None,
) -> list[str]:
    """Texts outside or cut by the frame edge, and pairs of texts that overlap.

    At the default camera frame every text must be fully inside. Once the
    camera has zoomed or panned (``moved``), only texts whose centre is inside
    ``frame`` count: one centred outside is off screen on purpose, as around a
    zoomed region. A text given with its ``parts`` (one list per text, None
    for none: the parts of a formula) is then checked part by part instead:
    a part across the frame edge is cut, a part wholly outside is off screen
    on purpose. ``margin`` is the band inside the frame edge that counts as
    the edge.
    """
    fx0, fy0, fx1, fy1 = frame
    parts = parts or [None] * len(texts)
    in_view = [
        not moved or (fx0 < (box[0] + box[2]) / 2 < fx1 and fy0 < (box[1] + box[3]) / 2 < fy1)
        for _, box in texts
    ]
    shown = [text for text, seen in zip(texts, in_view) if seen]
    issues = []
    for (label, box), pieces, seen in zip(texts, parts, in_view):
        if moved and pieces:
            issues += [
                f"text cut by the frame edge: '{part}'" for part, part_box in pieces
                if _against_frame(part_box, frame, margin) == "cut"
            ]
        elif seen:
            where = _against_frame(box, frame, margin)
            if where == "outside":
                issues.append(f"text outside the frame: '{label}'")
            elif where == "cut":
                issues.append(f"text cut by the frame edge: '{label}'")
    for (la, a), (lb, b) in combinations(shown, 2):
        ix = min(a[2], b[2]) - max(a[0], b[0])
        iy = min(a[3], b[3]) - max(a[1], b[1])
        if ix > min_overlap and iy > min_overlap:
            issues.append(f"text overlaps text: '{la}' / '{lb}'")
    return issues


def _label(m: Mobject) -> str:
    if isinstance(m, DecimalNumber):
        s = f"{m.number}"
    else:
        s = getattr(m, "tex_string", None) or getattr(m, "text", None) or type(m).__name__
    s = " ".join(str(s).split())
    return s if len(s) <= 40 else s[:37] + "..."


def _box(m: Mobject) -> Box:
    return (*m.get_corner(DL)[:2], *m.get_corner(UR)[:2])


def _visible(m: Mobject) -> bool:
    # A MathTex parent has no fill of its own: look at its glyphs.
    return max(
        (g.get_fill_opacity() for g in m.family_members_with_points()), default=0
    ) > 0.05


# --- the scene ---------------------------------------------------------------------


class Lesson(MovingCameraScene):
    """A scene placed on the sentences of its narration; see the module docstring."""

    def __init__(self, *args, **kwargs):
        apply_style()  # before the camera reads the background colour
        super().__init__(*args, **kwargs)
        env_id = os.environ.get("FORGE_SCENE_ID") or None
        timing = scene_timing(Path.cwd(), env_id)
        self.scene_id: str = env_id or type(self).__name__
        self.cues: list[float] = cues_of(timing)
        self._timing = timing
        self.budget: float = timing.duration if timing else 0.0
        self._timed = timing is not None
        self._findings: dict[str, str] = {}  # what -> first report line

    # -- cues

    def _cue(self, k: int, word: str | tuple[str, int] | None = None) -> float | None:
        """Time of cue ``k``, or of ``word`` in sentence ``k``; None for a cue past the
        last one outside the pipeline (where sentences have no words, a word's cue is
        its sentence's)."""
        if word is not None:
            cue = self._cue(k)
            if cue is None or self._timing is None or not self._timing.sentences:
                return cue
            return self._word_cue(k, self._timing.sentences[k], word)
        if -len(self.cues) <= k < len(self.cues):
            return self.cues[k]
        if not self._timed:
            return None
        raise IndexError(
            f"scene {self.scene_id} has {len(self.cues)} sentences "
            f"(cues 0..{len(self.cues) - 1}): there is no cue {k}"
        )

    def _word_cue(self, k: int, sentence: SentenceTiming, word: str | tuple[str, int]) -> float:
        """When ``word`` (or its n-th time, ``(word, n)``) starts in ``sentence``."""
        name, n = (word, 1) if isinstance(word, str) else word
        if sentence.words is not None:
            found = [(w.w, w.start) for w in sentence.words]
        else:  # an old timings.json: the word's place in the sentence, by length
            self._note("WORDS", "timings.json has no word times: word cues are placed by the "
                       "word's place in its sentence; `forge video tts` times the words")
            span, length = sentence.end - sentence.start, max(len(sentence.text), 1)
            found = [(w, sentence.start + span * offset / length)
                     for w, offset in written_words(sentence.text)]
        starts = [t for w, t in found if _same_word(w, name)]
        if len(starts) < n:
            said = f'has no word "{name}"' if not starts else (
                f'has "{name}" {len(starts)} time(s), not {n}')
            raise ValueError(f"scene {self.scene_id}, sentence {k} {said}; its words: "
                             + " ".join(w for w, _ in found))
        return starts[n - 1]

    def _note(self, kind: str, what: str) -> None:
        if what not in self._findings:
            self._findings[what] = f"{kind} {self.scene_id} t={self.time:.1f}s: {what}"

    def until(self, k: int, word: str | tuple[str, int] | None = None) -> float:
        """Seconds left before cue ``k``, at least one frame; with ``word``, before that
        word of sentence ``k`` starts (its first time; ``word=("de", 2)``: its second).

        Outside the pipeline there is no later cue to aim at (one cue, at 0):
        ``DEFAULT_BEAT`` then, so a preview still shows the animations.
        """
        cue = self._cue(k, word)
        rate = self.camera.frame_rate
        if not self._timed and (cue is None or cue - self.time < 1 / rate):
            return DEFAULT_BEAT
        return run_time_to(cue, self.time, rate)

    def at(self, k: int, word: str | tuple[str, int] | None = None) -> None:
        """Wait until sentence ``k`` (0-based) starts, or with ``word`` until that word of
        it does (see ``until``); when already past it, note how late."""
        self.check_layout()
        cue = self._cue(k, word)
        if cue is None:
            return
        rate = self.camera.frame_rate
        if self._timed and (late := late_by(cue, self.time, rate)):
            where = f"cue {k}" if word is None else f"cue {k}, word {word!r},"
            self._note(
                "LATE",
                f"{where} ({cue:.1f}s) reached {late:.1f}s late: "
                "shorten the animations before it",
            )
        if (dt := wait_before(cue, self.time, rate)) > 0:
            self.wait(dt)

    def beat(self, k: int, *animations: Animation, **kwargs) -> None:
        """Play ``animations`` so that they end when sentence ``k`` starts.

        A beat that starts less than a frame before its cue, or after it,
        lasts one frame and is noted: its animation would be a jump cut.
        Outside the pipeline a beat lasts ``DEFAULT_BEAT`` (see ``until``).
        """
        cue = self._cue(k)
        if self._timed and cue - self.time < 1 / self.camera.frame_rate:
            self._note(
                "LATE",
                f"beat {k} starts at {self.time:.1f}s, too late to end at its cue "
                f"({cue:.1f}s): its animations last one frame",
            )
        self.play(*animations, run_time=self.until(k), **kwargs)
        self.check_layout()

    def settle(self, *items: Animation | Mobject) -> None:
        """Apply the animations among ``items`` at once, one after another: each runs to
        its end state with no frame written and no time spent, updaters included.

        For a scene that continues the previous picture: rebuild its blocks, then
        settle the animations that brought them to where the last scene left them,
        before the first ``beat``, even methods that exist only as animations
        (``to_proportions()``, ``grow(k)``, ``reveal_*()``, ``reshuffle(rng)``). Any
        animation works, ``.animate`` and a kit method's ``AnimationGroup`` or
        ``Succession`` too. Like any animation, each one is built when called, from
        the state at that time: ``self.settle(km.assign())`` then
        ``self.settle(km.move())``, not ``self.settle(km.assign(), km.move())``,
        when one must see the other's end.

        What the scene holds is redrawn after each animation. A block not added yet
        (to fade in afterwards) is not: name it among ``items``,
        ``self.settle(knn, knn.grow(3))``, and its parts drawn by updaters are
        redrawn too, so that a ``FadeIn`` copies it as it stays. Naming it does not
        add it.
        """
        blocks = [m for m in items if isinstance(m, Mobject)]
        for animation in (i for i in items if not isinstance(i, Mobject)):
            animation = prepare_animation(animation)
            self.add_mobjects_from_animations([animation])  # what play() would add
            animation._setup_scene(self)
            animation.begin()
            animation.finish()
            animation.clean_up_from_scene(self)
            self.update_mobjects(0)
        for block in blocks:
            block.update(0)

    def finish(self) -> None:
        """Hold the last frame until the narration ends; note a scene that runs over."""
        self.check_layout()
        rate = self.camera.frame_rate
        if (dt := wait_before(self.budget, self.time, rate)) > 0:
            self.wait(dt)
        elif self._timed and (over := late_by(self.budget, self.time, rate)):
            self._note(
                "LATE",
                f"the scene runs {over:.1f}s past its narration ({self.budget:.1f}s)",
            )

    # -- layout

    def _texts(self) -> list[Mobject]:
        found: dict[int, Mobject] = {}

        def walk(m: Mobject) -> None:
            if isinstance(m, TEXTLIKE):
                found[id(m)] = m
            else:
                for sub in m.submobjects:
                    walk(sub)

        for m in [*self.mobjects, *self.foreground_mobjects]:
            walk(m)
        return [t for t in found.values() if _visible(t)]

    def check_layout(self) -> None:
        """Note texts outside or cut by the camera frame, and texts overlapping texts.

        The frame is the camera's current one, so after a zoom the check
        follows the zoomed view, where text centred outside the view is
        cropped on purpose, and a formula (``MathTex``, ``Tex``) is checked
        part by part: a part across the edge is cut, a part beyond it is
        cropped on purpose (see ``layout_issues``). Mobjects removed by the
        last animation are no longer in the scene and are not checked.
        """
        frame = self.camera.frame
        cx, cy = frame.get_center()[:2]
        w, h = frame.width, frame.height
        moved = max(
            abs(cx), abs(cy), abs(w - config.frame_width), abs(h - config.frame_height)
        ) > FRAME_TOLERANCE
        texts = self._texts()
        boxes = [(_label(t), _box(t)) for t in texts]
        parts = [
            [(_label(p), _box(p)) for p in t.submobjects if _visible(p)]
            if moved and isinstance(t, MathTex) else None
            for t in texts
        ]
        margin = EDGE_MARGIN * w / config.frame_width
        for what in layout_issues(
            boxes, (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), margin, moved=moved,
            parts=parts,
        ):
            self._note("LAYOUT", what)

    def tear_down(self) -> None:
        super().tear_down()
        if self._findings:
            print("\n".join(self._findings.values()), file=sys.stderr, flush=True)


# Old scene files subclass NarratedScene and call finish(); they keep working.
NarratedScene = Lesson
