# exam-forge

Turn a course's PDFs into new practice exams with their corrections, step-by-step
lecture pages, and narrated video lectures.

exam-forge is a Claude Code plugin plus a small CLI, `forge`. Claude does the judgment:
what a past paper tests, which questions to ask, how to explain a chapter. `forge` does
the exact parts: it runs the exam's code, recomputes every number in the correction,
typesets the PDFs and renders the lectures.

| A generated exam paper (`sujet.pdf`) | Its correction (`corrige.pdf`) |
|---|---|
| ![First page of a generated exam paper for the toy course](docs/img/exam-sujet.png) | ![The same page in the correction, with a solution box under every question](docs/img/exam-corrige.png) |

![A lecture page: a scatter plot with its least-squares line and squared residuals](docs/img/lecture-widget.png)

*A lecture widget, from `forge lecture gallery`: drag a point and the line, R² and the
squares follow.*

The screenshots come from [`examples/toy-course/`](examples/toy-course/): STAT101 Basic
Statistics, a small course written for this repository. It has three chapters, two past
finals with corrections and three TD exercise sheets with theirs, and it is already ingested.

## What it makes

- **Exams.** `/exam-forge:exam final -d 3` writes a new paper in the style of the course's
  past papers (the annales). It keeps their structure and their mix of written and code
  questions, and draws themes and question patterns as often as they occur in the real
  papers. The contexts and the data are new. You get `sujet.pdf`, the blank paper,
  `corrige.pdf`, which has a solution box and a marking scheme under every question, and
  `indices.pdf`, one hint per question for a student who is stuck. Difficulty goes from 1
  to 10, and an exam can be restricted to some chapters, to some sources (past papers,
  slides, TD sheets) or to your own instructions.
- **Lectures.** `/exam-forge:lecture 2` turns chapter 2 into one self-contained HTML page.
  You step through it with the arrow keys: definitions, derivations line by line, worked
  exam questions, and interactive widgets such as the regression above. There are 15
  widgets, from a boxplot to k-means.
- **Videos.** `/exam-forge:video <topic>` makes a 15–20 minute narrated lecture in the
  style of 3Blue1Brown: maths coloured by role, pictures that move while the voice
  explains them, chapter markers and subtitles, timed to a local voice. Every sentence of
  the narration is transcribed back and compared with the script before it is used, and
  every scene's frames are looked at before the video is handed over.

### What "checked" means

Every number in a generated exam comes out of Python code. For each printed value, Claude
writes a check that recomputes it by a second route: a loop against a vectorised formula,
a simulation against a closed form, pandas against NumPy. `forge verify` runs every check
and enforces the rules mechanically: every printed value is the target of a check, no
check compares a value with itself, every code answer is checked on the exam data and on
a hand-made edge case, and all randomness comes from one seed. `forge render` refuses an
exam until `forge verify` passes, and has no option to skip that. It typesets only what
verify checked: it refuses if `exam.py`, `spec.yaml` or the course changed since, and if
the exam's code gives other values the second time it runs.

Then a fresh Claude sits the blank paper, in a folder that holds only what a student
gets: the paper, its figures and the reference card. `forge exam sit` scores its answers
against the verified values and runs its code through the same checks. The exam skill
then goes through every disagreement: a prompt that reads two ways is reworded, a wrong
solution is fixed, and a slip of the sitter is noted in `sit.notes`.

This catches wrong arithmetic, mistyped numbers, broken reference code and some ambiguous
prompts. It does not prove that the exam is good. Whether a question is clear, fair, at the right level and
tests the right skill is Claude's judgment, not a proof. **Read the paper and the
correction before you hand them out.**

## The app

`exam-forge` is a terminal app for the whole flow, so that you never type a `forge` command:
you point it at your course folders, it builds the course pack, and it makes exams. It runs
the same `forge run` and `forge` commands as the rest of this page, one at a time, and shows
what they print. You need the [requirements](#requirements) below and Claude Code, logged in.

**Install it** with the `tui` extra (Textual), as a command:

```bash
uv tool install --force 'exam-forge[tui] @ git+https://github.com/ObvMamut/exam-forge'
```

or, from a clone, `uv tool install --editable '.[tui]'` (the command follows your edits to
the clone). Both install `exam-forge` and `forge`, replacing a `forge` installed before. To
stay inside a clone instead of installing, run `uv sync --extra tui` in it, then
`uv run --project <clone> exam-forge` from your course folder (`--project` does not change
the folder). `forge tui` opens the same app, and prints one line saying what to install when
Textual is missing.

**Open it in your course folder**, the folder that holds your PDFs and where `course/` and
`exams/` are written:

```bash
cd ~/my-course
exam-forge
```

It opens on the Exams tab when `course/` holds a pack, on Sources when it does not. Tabs:
`F1` Sources, `F2` Exams, `F3` History; `Ctrl+G` generates from anywhere; `Ctrl+Q` quits.

1. **Sources.** Three lines: *Lectures* (notes, slides, labs), *Past exams* (past papers with
   their corrections) and *TD sheets* (exercise sheets with their corrections). Each takes
   folders or files, separated by `;` (press Enter), or **Browse** to pick them. The workspace
   folder itself, the course pack and `exams/`, where the generated exams go, are refused:
   keep your past papers in a folder of their own. The table lists every PDF and
   notebook with its status since the last build: `new`, `changed`, `unchanged` or `removed`.
   **Build course index** asks first (it reads the new and changed files with Claude, on your
   subscription, and can take a large part of a weekly limit), then runs `forge run ingest`
   with your folders and `forge index build`, and ends with the chapters it found and how many
   patterns each has. Later builds read only what is `new` or `changed`. The *Model* line
   (default, `sonnet` or `opus`) is the model every run asks for.
2. **Exams.** Pick the kind (`final`, `midterm`...), tick the chapters and the sources to
   draw from (none ticked: all; *TD sheets* means the patterns practised in the TD sheets,
   asked by a past paper or not), set the difficulty with `-` and `+` (1 to 10; the course's
   definition of the level is shown beside it), add instructions in your own words, and press
   **Generate**. The line `$ forge run exam final -d 8 --chapters 1 ...` under the form is
   the command it will run. *Blind sit* is on by default: a second, fresh Claude sits the paper
   and its answers are scored (turn it off to skip that step). While it runs you see one line
   per step. At the end, a card gives the exam folder, the verify line, the blind sit's counts
   and the tokens, with buttons to open `sujet.pdf`, `corrige.pdf`, `indices.pdf` and the
   folder.
3. **History.** Every exam of `exams/history.json`, newest first: date, kind, difficulty
   (`d8/10`), chapters, whether it was sat, tokens in and out, minutes. `Enter` opens its folder.

```
 Sources  [Exams]  History
 Kind          final
 Chapters      None ticked: every chapter.
               [ ] 1. Mean and variance   [x] 2. Simple linear regression   [ ] 3. ...
 Draw from     None ticked: every source.
               [x] Past exams   [ ] TD sheets: patterns practised in the TD sheets
 Difficulty    [ - ]  8/10  [ + ]   Multi-step derivations, results not given ...
 Instructions  more code, no figure in exercise 2
 Blind sit     [on]   Model  default   Seed  random
 $ forge run exam final -d 8 --chapters 2 --sources exams --instructions "more code, ..."
 [ Generate ]                                       ^q Quit  f1 Sources  f2 Exams  f3 History
```

**The workspace file.** The app remembers your folders and your model in `exam-forge.yaml`,
which it writes in your course folder the first time you change one of them. A role is one path or a list of paths (folders or files,
relative to the folder when inside it):

```yaml
lectures: [pdfs/slides, pdfs/notes.pdf]
exams: [pdfs/papers]
td: [td]
course: course      # where the course pack is
model: ""           # "" is your Claude Code default; sonnet or opus
```

A file that is not a workspace stops the app with one line and is left as it is.

**A pack built before `sources/inputs.json` existed** (before the folders had roles) has no
record of the files it was built from, so every file shows as `new` and a Build would read
the whole course again. When the pack was built from the files you gave, press **Mark the
current files as indexed** instead: it runs `forge sources record` and the files show as
`unchanged`; from then on a Build reads only what changes. It records whatever the roles list
now, so give exactly the files the pack was built from.

**What a run costs, and where it shows.** A Build and a Generate are Claude Code sessions on
your subscription, within its usage limits: nothing else is charged. A Build reads every new
or changed document, so the first one is the largest step; a Generate on the toy course takes
about 12 minutes. The numbers are shown, never estimated: the last lines of the log, and the
result card, give `tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s` (input
includes the cached tokens). The same figures are saved in `run.json` in the exam folder
(`course/run-ingest.json` for a Build), in the History tab, and in the exam's entry of
`history.json`. They count the session that wrote the exam; the blind sit is another session
and is not counted. Choose a smaller scope (a chapter, one source) to make a run shorter. A
scope too thin to fill the kind's paper (one pattern fills at most two questions, and the
paper needs its share of code questions) is refused before the session starts, at no cost:
the log says what is missing.

**Cancel.** **Cancel** in the run view, or `Ctrl+Q` and its confirmation, stops the run. The
exam's plan is removed from the history unless the exam was already recorded, and its folder
too if nothing was written in it yet (a folder with files in it stays, for you to look at or
delete); no `run.json` is written, and an interrupted Build keeps the old record of the
files, so the next one starts again from it.

**Try it on the toy course.** Copy it out of the checkout (see below), write the file below
as `exam-forge.yaml` in the copy and run `exam-forge`. It opens on Exams, with the pack's three
chapters and, under *Draw from*, past exams and TD sheets. The toy pack is of the kind above,
built before the record existed: on Sources, **Mark the current files as indexed** records the
three PDFs, and the table shows them `unchanged`.

```yaml
lectures: [course.pdf]
exams: [annales.pdf]
td: [td.pdf]
```

## Requirements

- **Linux or macOS.** `forge verify` times the exam's code with Unix signals, so native
  Windows is not supported (WSL is Linux).
- **Claude Code**, logged in with a Claude subscription.
- **[uv](https://docs.astral.sh/uv/)**. It also installs Python 3.12 or later if needed.
- **TeX Live** with XeLaTeX and latexmk, to typeset exams.
- **poppler** (`pdftotext`, `pdfinfo`, `pdfimages`, `pdftoppm`), to read PDFs and check exam
  layouts.
- **Node.js 22 or later**, to render lecture maths and check lecture pages. The check
  also needs **Chromium**.
- For videos only: **ffmpeg**, **dvisvgm** and the `video` extra (manim).
  `forge setup-video` installs the voice engine (piper) and the transcriber
  (faster-whisper) in their own environments.

## Install

```bash
uv tool install git+https://github.com/ObvMamut/exam-forge
```

Then, in Claude Code:

```
/plugin marketplace add ObvMamut/exam-forge
/plugin install exam-forge@exam-forge
```

On Claude Code 2.1.275 or later, `/plugin install exam-forge --marketplace ObvMamut/exam-forge`
does both steps at once.

For videos, install the extra, then set up the voice:

```bash
uv tool install --force 'exam-forge[video] @ git+https://github.com/ObvMamut/exam-forge'
forge setup-video        # checks ffmpeg, LaTeX, dvisvgm, manim; installs piper and the
                         # transcriber; downloads the voice and the transcriber's model
```

`forge setup-video` puts each engine in its own virtual environment under
`~/.cache/exam-forge/tts/` (`$FORGE_TTS_CACHE` moves it); the first run downloads about
1.5 GB for the transcriber's model. `forge video tts` synthesises one clip per sentence
and has faster-whisper transcribe it on the CPU: a clip that does not match its sentence
is synthesised again, and after three failed tries the command exits 1 and names the
sentence. `forge video tts --no-qc` skips that check; the next run without it checks the
clips it made. A take with no sound, or too quiet to use (a peak below about −42 dBFS),
is made again with the next seed, check or not, and after three such takes the command
exits 1 and names the sentence. A clip is cached by
its spoken text, the engine and its revision, the voice, seed, speed, `lang:` and a
`steps:` other than the engine's default, so changing any of them, or an engine update
that changes its sound, makes the clips again.
The transcriber also times each word it hears: `timings.json` gives, under each
sentence, the start of each written word (aligned to the heard words as the check aligns
them; a word it cannot match is placed by its position in the sentence and marked
`est`), for cues on a word inside a sentence (`self.at(k, word="réciproquement")`). A
project whose clips were checked before word times were kept has them heard once more,
never synthesised again, at the next `forge video tts`: about one second of CPU time per
second of narration with the default model (44 s of narration in 45 s on a 20-thread
CPU, word times adding about 13 %), so 15 to 20 minutes for a 20-minute lecture. Under
`--no-qc` words are not timed, and a word cue is placed by its position in the sentence.
The command ends with each scene's length and words, then two paces in words per minute:
the spoken pace (over the sentences only) and the overall pace (pauses included), from
which a lecture's length is budgeted. The check listens for the language in `lang:` of
`video.yaml` (`fr`, `fr-FR` and `FR` are all French), or else the one in the voice name
(`fr_FR-siwis-medium`: French). In French and English both texts are read into words,
numbers, minus signs and powers the same way, so what the transcriber writes as digits
or symbols matches the narration in words: `30 %` and `trente pour cent`, `0,45` and
`zéro virgule quarante-cinq` (or `quatre cinq`; the digits after the comma count as
written or said, so `1,20` is `un virgule vingt`, not `un virgule deux`), `σ²/n` and
`sigma au carré sur n`, `10³` and `dix puissance trois`, `3/4` and `trois quarts`, `XIXe`
and `dix-neuvième`, `2015-2019` and `deux mille quinze à deux mille dix-neuf`, `±` and
`+/-` and `plus ou moins`. A French number the transcriber writes apart is one number
where the grammar allows it: `20 et 1` is `vingt et un`, `4 20 10` `quatre-vingt-dix`,
`60 10` `soixante-dix`, `1000 200` `mille deux cents`, `2000 20` `deux mille vingt`,
`1000 et 1` `mille et un`, but `20 et 2` stays two numbers. A clip whose numbers, minus
signs and powers differ from the sentence's, in value or in order, fails whatever else
matches; so does one whose variables differ. A variable is a letter said as a letter
(`n` in `prenons n observations`, `ène`, `ixe`, `i grec`) or a Greek letter (`mu`, `μ`;
`xi`, `ksi` and `ξ` alike), with its marks: `x barre` (`x̄`, `xbarre`, `xbar`) is not
`x`, and `f'`, `x'` and `t*` are `f prime`, `x prime` and `t étoile`. Where the sentence
has a Greek letter, the transcriber's usual spellings of it count as that letter
(`téta`, `rô`, `fi`, `psy`, `ki`, `to`, `nue`, `mue`, `éta`), and nowhere else. The transcript is
aligned to the sentence as the word error rate aligns them, and each variable must be
heard in its place, as that letter, its name or a word that sounds like it (`cas` for
`k`, `haine` for `n`, `dé`, `elle`), which then counts as said in the word error rate
too; such a word said elsewhere in the sentence does not count (`dans ce cas, k vaut
trois` heard `dans ce cas, vaut trois` fails), and a letter heard where the sentence has
none fails too (`l x` for `l'x`). Letters heard glued are the letters the sentence says
side by side (`bx` for `b x`, `IID` for `i.i.d.`), and so are two with `indice` between
them, which may go unheard: a heard `xi` is `x indice i` where the sentence says that,
and the Greek letter where it says `xi`. Two letters written glued next to a sign or a
spoken operator are a product (`a plus bx`, `ab égale 5`), so `ab` heard `ac` fails. A
letter's ordinal is that letter, however written: `n-ième`, `n-ème`, `nième`, `énième`
and `ène-ième` are `n`, `ième` is `i`, `ème` alone is `m`; in English `nth`, `kth` and
`ith` are `n`, `k` and `i`.
These are not variables: an elided letter (`l'`, `n'`, `d'`, `qu'` before a vowel or
an `h`, `d'1`; in English the `'s`, `'t` and `'re` of a contraction), but a letter
after an elision is one (`l'x`, `d'n`) and so is a letter before a prime; `à`; the `y`
of `il y a`, `n'y`, `s'y` and `on y`, and before a verb such as `paraît`, `figure` or
`reste` (`son erreur y paraît`; but `y égale`, `y chapeau`, `de y`, `en y` and `la
variable y vient` hold the variable); the `t` of `a-t-il`, the `n` of `n°`; `e`, the
constant. After a number, `h`, `m`, `s`, `g` and `l` are a unit when no formula follows
(`20 h`, `2 h 30`, `5 m de haut`), and `x` is the times sign (`10 x`, `2x3`): not
variables, but they must be heard all the same, as the letter or its word (`5 mètres`,
`dix fois`), or the clip fails with `units differ`; before a formula they are variables
(`2x + 3`, `3 s plus 1`). `a`, and in English `i`, are variables only in a maths
context: `soit a`, `on note a`, `notons a`, `posons a`, `on appelle a`, `somme sur a`,
`a fois`, `a et b`, `a x plus b`, `a plus b`, `a > 0`, `a²`, `a au carré`, `a au cube`,
`a puissance n`, `égale a`, `a chapeau`; after `le coefficient`, `le paramètre`, `la
constante`, `la variable`, `la pente` or `le réel` unless what follows is the verb's
(`la pente a est positive`, but `le coefficient a été estimé`, `la variable a une
loi`); `let a`, `denote by a`, `the variable a`, `sum over a`, `a is`, `a and b`, `for
i`, `i-th`, `x sub i`, `x_i`, `sum over i`, `i equals`; never after `il`, `on`, `y` or
`qui` (`il a x points`, `on a x égale deux`), nor in `a priori`. Elsewhere (`la
fonction a`, and in English `observation i`) they are words, so a dropped one is caught
only by the word error rate. `égal à x` sounds as `égale a
x`, so its `à` may go unheard. A dotted abbreviation reads as its letters, which are
variables: `U.S.A.` heard `USA` fails, and `e.g.` holds a `g`, so give it a
`pronunciation:` entry (`U.S.A.: u, esse, a`, or the words to say). Such a failure
reads `variables differ: expected k, heard none` (the letters where the two texts part,
`none` for nothing). Listen to the take: when it drops or changes the letter, reword
the sentence so the letter stands next to a word that carries it (`le paramètre k`,
`n observations`, `x indice i`) and synthesise again; when it says a spelt term,
spell it in `pronunciation:` (`k-nn: ka-ène-ène`); add a `qc_accept:` entry only when
the text heard is the same reading. A dash is a minus by what stands around it: `n-1`,
`n - 1`, `-1,96`, `x - μ`, `x̄ - μ`, `θ chapeau - θ` and `(a+b) - c` hold one, like
`n moins un`; `Covid-19`, `écart-type` and the range `12-15` do not. A
power is said with `au carré`, `au cube` or `puissance` and written with `²`, `³` or `^`:
`sigma deux` does not match `σ²`, nor `sigma au carré` a bare `σ2`, nor
`dix puissance moins trois` the `10 - 3` of `dix moins trois` (the `khi-deux` test is
the exception: `χ²`, `χ2` and `khi carré` all read `khi deux`). `un` and `une` are
always the number 1, so a dropped article fails. When a clip says its sentence right
but the transcriber writes it another way that the check rejects (a bare `σ2` for
`sigma au carré`, `0,3` for `trente pour cent`), the error prints a `qc_accept:` entry to
paste into `video.yaml` (the sentence and the text heard; none for a silent take, which
no entry clears): listen to the take first, and never list one that says a different
word or number. A `pronunciation:` entry that
spells letters (`k-nn: ka-ène-ène`, `i.i.d.: i, i, dé`) lets the transcript write them
glued, spaced or dotted (`KNN`, `K N N`, `k.n.n.`) or joined by `et`, `and` or `&`
(`K&N`, `K et N`); the term is then a variable, which must be heard in its place. An
entry that rewrites a variable (`thêta: téta`) keeps it one: its spoken form heard in
its place is that variable, and its marks must still be heard (`thêta chapeau` heard
`téta` fails). In other languages digits are
compared as digits: write such a number in digits in the narration and give its spoken
form in `pronunciation:`.

`/exam-forge:video` settles the voice once per course with you: the engine and voice
(see [Voice engines](#voice-engines)), its `speed` (chosen by ear on the `forge video
voice-test` page; 1.0 for an engine without pace control), the language, and for
`omnivoice` the decoding `steps` when the voice was chosen at a count other than its
default. It runs
`forge setup-video --engine <engine> --voice <voice>` and writes them into
`videos/voice.yaml`. On the course's first video, before planning it, it voices four
representative scenes in a throwaway project and records the `overall pace` line that
`forge video tts` prints (sentence pauses included) as `# overall pace: N words per
minute`. Word budgets follow from that pace (15 to 20 minutes: 15×N to 20×N words): the
narration is trimmed or extended to fit, and `speed` is never changed afterwards. Each
video's `video.yaml` copies the voice, so that every video of a course sounds the same;
`videos/pronunciation.yaml` (the engine's reading traps, added when the check shows a
misread term) and the role colours and decimal separator of `videos/video_style.yaml`
are shared the same way. A video's scenes can live in several files (`file:` per scene),
sharing one `common.py`, so that several authors write a long video's parts at once.
`forge setup-video` alone fetches piper's French voice. The skill has been proven end to
end with `piper` and `fr_FR-siwis-medium` at `speed: 0.8` (152 words per minute overall).

### What the transcript check guarantees

A clip passes when at most a fifth of its words differ from the sentence (`qc_max_wer:
0.2`): one wrong ordinary word passes in any sentence of five words or more, two in a
sentence of ten. Within that tolerance, these must still be heard exactly, in their
place, or the clip fails whatever its word error rate:

- numbers, in value and order (`un` and `une` included, and `premier`, `first`);
- signs: minus signs, `plus ou moins`, and powers (`au carré`, `²`);
- variables, with their marks and indices (`x barre`, `θ̂`, `x indice i`), Greek letters
  and units after a number (`5 m`, `20 h`);
- spelt terms (a `pronunciation:` entry in letter names, `k-nn: ka-ène-ène`);
- opposites: a word of the language's table heard as its opposite (`inférieur` /
  `supérieur`, `croissant` / `décroissant`, `gauche` / `droite`, `minimum` / `maximum`,
  `pair` / `impair`, `ligne` / `colonne`, `sur` / `fois` between two maths terms; in
  English `less` / `greater`, `left` / `right`, `row` / `column`...), in its place or
  anywhere in the clip, fails as `opposite word: expected « inférieur », heard
  « supérieur »`;
- negations: `pas`, `jamais`, `aucun`, `non`, `ni`, and in English `not` (`n't`), `no`,
  `never`, `neither`, `nor`, each heard as often as written (`ne` alone does not count,
  nor the noun `pas` of `le pas de gradient`).

Everything else is left to the tolerance: ordinary nouns, verbs and adjectives, so a
wrong class name such as `survie` for `décès` passes, and so does word order outside
maths terms (`les survivants et les décès` heard `les décès et les survivants`, in a
sentence of ten words or more). The
author has two tools. `opposites:` in `video.yaml` adds the chapter's own groups of words
that must not be swapped, on top of the table: list the antonyms an exam answer depends
on, such as class names and the two sets of a split (`opposites: [[survie, décès],
[apprentissage, test]]`; each group two words or more, plural `s` included). `qc_accept:`
lists a transcript that says the sentence right in a notation the check does not read.

`forge setup-video --engine <engine> [--voice <voice>]` installs one of these engines in its
own environment, fetches its voice and loads the model once, so every download happens
there and `forge video tts` runs offline. Nothing needs an account or a token.

| Engine | Runs on | Pace (`speed:`) | Voice | Code licence | Weights licence |
|---|---|---|---|---|---|
| `piper` (default) | CPU | yes | a piper voice, e.g. `fr_FR-siwis-medium` | GPL-3.0-or-later | the voice's own: see its model card |
| `omnivoice` | GPU (about 2.3 GB) or CPU | yes | a reference voice | Apache-2.0 | CC BY-NC: **non-commercial use only**; its audio tokenizer: Boson Higgs Audio 2 Community License |
| `qwen3` (0.6B) | GPU (about 3.6 GB) or CPU | no: `speed: 1.0` | a reference voice | Apache-2.0 | Apache-2.0 |
| `xtts` (XTTS-v2) | GPU (about 3.1 GB) or CPU | yes | a reference voice | MPL-2.0 | Coqui Public Model License 1.0.0: **non-commercial use only** |
| `pocket` | CPU | no: `speed: 1.0` | its own French voice `estelle` | MIT | CC BY 4.0 |

`forge setup-video --engine <engine>` prints the engine's licences before it installs
anything, and `forge setup-video --help` lists them for every engine. Read the weights'
licence when you choose:

- **XTTS-v2:** forge does not accept the Coqui Public Model License 1.0.0 for you. Its
  text is the `LICENSE.txt` of the pinned weights
  (<https://huggingface.co/coqui/XTTS-v2/blob/6c2b0d75eae4b7047358e3b6bd9325f857d43f77/LICENSE.txt>),
  also readable at <https://tts-hub.github.io/cpml/>. Pass `--accept-licence` once, or
  set `COQUI_TOS_AGREED=1` yourself. Your acceptance (the licence, its address and the
  date) is recorded in `~/.cache/exam-forge/tts/xtts/licence-accepted`. Without it,
  `forge setup-video` stops before installing, the `xtts` worker refuses to run, and
  `forge video voice-test` skips `xtts`.
- **OmniVoice:** its model card states CC BY-NC without a version. Its weights also hold
  an audio tokenizer, Higgs Audio 2, under the Boson Higgs Audio 2 Community License
  (<https://huggingface.co/k2-fsa/OmniVoice/blob/3fc979d1cd72492cd679c5ac2611e0d7ac047ba1/audio_tokenizer/LICENSE>),
  which is based on Meta's Llama 3 licence and binds whoever uses the model. It asks for
  three things:
  - When a product or service that uses it is made available, it asks for a prominent
    "Built with Higgs Materials licensed from Boson AI…" notice on a related website, page
    or documentation, with a copy of the licence.
  - Above 100,000 annual active users, it asks for an expanded licence from Boson AI.
  - Every use must follow Meta's acceptable-use policy for Llama 3.

`setup-video` checks `--voice` before installing anything. A reference voice needs one of
the cloning engines below, so `--voice cml-fr-296-m` alone (which means piper) stops with a
line saying to add `--engine`.

`omnivoice`, `qwen3` and `xtts` clone a short reference recording. Four are registered, all
French speakers of the CML-TTS dataset as published in
[kyutai/tts-voices](https://huggingface.co/kyutai/tts-voices) (CC BY 4.0): `cml-fr-296-m`,
`cml-fr-4724-m` (male), `cml-fr-2154-f`, `cml-fr-6318-f` (female). `--voice` fetches one,
checks its SHA-256 and writes its transcript next to it in
`~/.cache/exam-forge/tts/voices/`; without `--voice`, all four are fetched. The repository
holds no audio and no weights. A video in a cloned voice needs `lang:` in `video.yaml`,
since the voice name does not say the language:

```yaml
engine: omnivoice
voice: cml-fr-296-m
speed: 1.1
lang: fr
steps: 32    # optional: OmniVoice's decoding steps, 4 to 64 (default 16)
```

`steps:` is for an engine whose worker has a step count, OmniVoice only; `forge video tts`
refuses it for another engine, and its first line names the count when it is not the default.
Compute is proportional to the step count: on an RTX 3050 Laptop GPU, 0.28 s of GPU per
second of speech at 16 steps, 0.54 at 32 (see below). Leave it out for the default:
clips made at the default keep their cache keys whether `steps: 16` is written or not,
and any other count makes them again.

These voices ask for a credit line. So do piper's voices and the weights of three engines:

- **Piper voices:** `fr_FR-siwis-medium` is CC BY 4.0 (the SIWIS and Hi-Fi TTS datasets).
  `en_US-lessac-medium` was trained on data licensed for research purposes only. Any
  other piper voice gets a line pointing to its model card.
- **OmniVoice and Pocket:** their weights are under CC BY-NC and CC BY 4.0.
- **XTTS-v2:** the Coqui licence asks that the address of its terms go with what XTTS-v2
  says.

`forge video assemble` keeps these lines in a block of the video's `CREDITS.txt`, from
`# forge: voice and engine` to `# forge: end`:

- each line names its source, its licence and the licence's address;
- the block is replaced in place, or added after your own lines;
- when nothing asks for a credit, the block is taken out;
- lines outside the block stay as you wrote them, with their line endings.

Mind the weights' licence before publishing: OmniVoice and XTTS-v2 are for non-commercial
use only.

Each engine environment pins its packages (torch 2.11.0, whose PyPI wheels are built for
CUDA 13: an NVIDIA driver recent enough for CUDA 13 is needed for the GPU). The weights
are pinned too, to the Hugging Face revisions every measurement below was made with:
`REVISION` in `src/forge/video/workers/omnivoice.py`, `qwen3.py` and `xtts.py`. Pocket's
are pinned by the `pocket-tts` version.

To move a pin:

1. Set `REVISION` to the new commit hash, and the engine's `revision` in
   `src/forge/video/engines.py` to name it (a test checks that the two agree). That
   `revision` is part of every clip's cache key, so the clips are made again. The
   licence addresses forge prints follow the pin. The two in this README do not: a test
   fails until you update them.
2. Run `forge setup-video --engine <engine>` to fetch it; the `xtts` worker also makes a
   fresh writable copy.
3. Check the voice again before using it for a course: the takes change with the weights.

The first `forge setup-video --engine ...` downloads the engine's weights from Hugging
Face: about 3.1 GB (OmniVoice), 2.4 GB (Qwen3), 1.8 GB (XTTS-v2, plus a 1.8 GB writable
copy that coqui-tts needs) or 0.9 GB (Pocket).

Without a usable GPU, a worker says so and runs on the CPU, where a lecture takes hours.
If the GPU runs out of memory, the worker prints the error and then the lighter engines.

What a lecture costs, measured with `omnivoice`, voice `cml-fr-296-m`, `speed: 1.1` (about
150 spoken words per minute) and the worker's default 16 decoding steps, on an RTX 3050
Laptop GPU (4 GB):

- **GPU time:** 0.28 s per second of speech when the GPU runs at its full power limit.
  A 2,800-word lecture then takes about 6 minutes.
- **When the laptop caps the GPU:** about 0.9 s per second of speech, so 18 to 20 minutes
  for the same lecture. This happened here at 20 W instead of 35 W, with thermal slowdown,
  while other jobs kept the CPU busy. `nvidia-smi -q -d POWER,PERFORMANCE` shows whether
  the GPU is capped.
- **Memory:** OmniVoice peaks at 2.3 GB of VRAM.
- **Why 16 steps:** the model's own default is 32 decoding steps. Measured on eight test
  sentences × three seeds:
  - 16 steps halve the compute: 0.28 s per second of speech, against 0.54 at 32.
  - The UTMOS22 naturalness predictor averages 3.81, 3.79 and 3.77 at 32, 24 and 16 steps.
  - Paired against 32 steps, the 95 % interval of every predictor (UTMOS22, NISQA-TTS,
    DNSMOS) contains 0. So 16 steps is not shown worse, and not shown equivalent either.

  The transcript check does not rank steps or speeds: its pass counts are not monotone
  and one sentence drives them. `NUM_STEP` in `src/forge/video/workers/omnivoice.py` sets
  the default; the engine's `revision` names it too. A video asks for another count with
  `steps:`, and `forge video voice-test --steps N` makes its listening page at one.
- **The transcript check:** it then runs on the CPU. It took 45 s for a 12-sentence test
  narration.

`forge video voice-test <outdir> [--engines a,b] [--voices x,y] [--lang fr|en] [--steps N]`
helps to choose by ear (`--steps` goes to the engines that have a step count, the others
read as usual). Every installed engine (or those named) reads built-in test texts with each
voice it takes (every reference voice for a cloning engine, its own voice otherwise): three
hard sentences (indices and an estimator, numbers, a formula and a question), a one-word
and a three-word sentence, and a five-sentence paragraph. Each sentence goes through the
transcript check of `forge video tts`, with its retries, and the clips of each text are
brought to one loudness. `index.html` plays them under letters, shuffled in each section,
with no key and no external reference (it works from `file://`); `key.json` maps the
letters to engines, voices and step counts, and `REPORT.md` gives each candidate's
measurements: check results, retries, words per minute, GPU time and memory.

## Try it on the toy course

Clone the repository, then copy the toy course out of the checkout and run an exam:

```bash
git clone https://github.com/ObvMamut/exam-forge
cp -r exam-forge/examples/toy-course ~/toy-course && cd ~/toy-course
forge run exam final -d 2
```

This writes `exams/<date>_final_d2/` with `sujet.pdf`, `corrige.pdf`, `indices.pdf`,
`verify.log`, which starts with `OK:`, and `sit.log`, the blind sit's scores. On the toy course, one run took about 12 minutes.

The toy course has TD sheets (`td.pdf`, typeset from `src/td.tex`), so the other features
can be tried on it too. These commands only read the pack, so they cost nothing:

```bash
forge exam stats final --sources td      # what the three sheets practise; three skills no paper asks
forge exam brief final --chapters 3      # what the exam skill plans from, for chapter 3
forge index build                        # the search index, course/index/ (not committed)
forge search "margin of error" --kinds td -k 2
```

A scoped exam: `forge run exam final -d 8 --chapters 3 --sources exams,td`. The app of the
previous section does all of this with buttons.

## Usage

Work in a folder that holds your course PDFs. Claude writes everything there.

| In Claude Code | What it does | Output |
|---|---|---|
| `/exam-forge:ingest` | reads the PDFs (notes, slides, past papers, TD exercise sheets) and notebooks, finds the chapters and past papers, maps every past question to a skill and every TD exercise to the skill it practises | `course/` |
| `/exam-forge:exam final -d 5` | a new exam of kind `final` at difficulty 5; also `--seed N`, `--course <dir>`, and a scope: `--chapters 1,2`, `--sources exams,slides,td`, `--instructions "more code"` | `exams/<date>_final_d5/` |
| `/exam-forge:lecture 2` | a lecture on chapter 2, or on a topic: `/exam-forge:lecture "linear regression"` | `lectures/02-<slug>/index.html` |
| `/exam-forge:video <topic>` | a narrated video on a chapter, a lecture or a topic | `videos/NN-<slug>/lecture.mp4` and `.srt` |

`/exam-forge:ingest` takes files too: `/exam-forge:ingest notes.pdf annales.pdf labs/`.
Run it again after new past papers arrive. It keeps the pattern ids of unchanged skills,
so the exam history stays valid.

It also takes the three folders of a course by role, `--lectures DIR` (notes, slides,
labs), `--exams DIR` (past papers with their corrections) and `--td DIR` (TD exercise
sheets with their corrections), each optional. Each option may repeat and name a file as
well as a folder, for roles that share a folder:

```bash
forge run ingest --lectures lectures --exams annales --td tds
forge run ingest --lectures pdfs/slides --lectures pdfs/notes.pdf --exams pdfs/papers.pdf
```

The folder gives each file a strong hint of what it is. The run starts with
`forge sources scan`, which lists every PDF and notebook with its role and whether it is
`new`, `changed`, `unchanged` or `removed` since the last run, and reads only the `new` and
`changed` ones, keeping the ids of the rest. Its last step, `forge sources record`, saves
each file's role and checksum in `course/sources/inputs.json` (paths relative to the
folder that holds `course/`, so the folder can move). A run that stops early leaves the old
record, and the next one starts again from it.

### From the terminal

```bash
forge run exam final -d 5
```

To restrict an exam to some chapters, to some sources of questions (`exams`: asked by past
papers, `slides`: taught this year, never asked, `td`: practised in the TD sheets, asked by a
paper or not) or to follow your own instructions, add the arguments; the quotes matter:

```bash
forge run exam final -d 8 --chapters 1,2 --instructions "more code, no figure in exercise 2"
```

The exam keeps the kind's structure (exercises, points, duration), and its themes and
questions come only from those chapters, drawn from the papers of every kind. The scope is
written under `scope:` in `spec.yaml` and checked by `forge verify`; the report says how
each instruction was applied, or why not. A scope whose patterns cannot fill the kind's
paper (`forge exam brief` prints the `capacity:` line) is refused before claude starts.

`forge run exam [args]` runs the exam skill headless with `claude -p`, in the current
folder; `forge run ingest [args]` runs the ingest skill. The run may use `forge` and
`pdftoppm` commands and Claude's file tools (ingest: only the `forge` commands its skill
runs), and may not run `forge run` again. It prints one line per step (`→ forge verify
…`, then `✓` or `✗`), the skill's report, and what the run used:
`tokens: 41.2k input (35.0k cached), 6.1k output · 12 min 47 s`, also saved in
`run.json` in the exam folder (ingest: `course/run-ingest.json`) and in the exam's
history entry; a last line `run: <path>` names that file. `--model sonnet` (or `opus`, or a full model name), before
the skill (`forge run --model opus exam final`), picks the model; without it, your Claude Code default. Ctrl-C stops the run, writes no `run.json`, and
cancels the plan of the exam it reserved unless the exam was already recorded (its folder
goes too when nothing was written in it yet). A run that ends
before its exam is recorded (claude's error, the usage limit, a crash) failed: it says why,
cancels its plan the same way, writes no `run.json` and exits non-zero. The lecture
and video skills run `node`, `python3` or `ffmpeg` for their checks, so run them inside
Claude Code.

### Difficulty

`-d` goes from 1 to 10; the default is 5. The structure, the number of questions, the
points and the written/code mix stay the same at every level. Only the questions change.

| Level | The questions |
|---|---|
| 1 | Everything given: one formula per question, results given ("show that"), code signature and skeleton given. |
| 2 | Direct application, heavy guidance, results given. |
| 3 | Direct application, light guidance, most intermediate results given. |
| 4 | Slightly easier than the real papers. |
| 5 | Like the real papers. |
| 6 | Slightly harder than the real papers: one multi-step question, fewer results given. |
| 7 | Several multi-step questions, results not given, less scaffolding, code with a loop or an edge case. |
| 8 | Multi-step derivations, results not given ("compute"), little scaffolding, harder code, one question from an adjacent chapter. |
| 9 | No guidance at all: derivations and code without signatures, one question mixing two of the tested chapters. |
| 10 | Challenge: longer chained problems, a short proof not done in class, edge-case code. |

These definitions live in `course.yaml` under `difficulty`, so each course can word them
its own way (in its own language). `forge exam brief <kind> -d 8` and `forge exam stats
<kind> -d 8` print the course's definition of a level. A course pack that still has the older five-level map keeps working:
`forge course check` warns, and each level of 1 to 10 is read from the nearest old entry.
Exams written on the older 1-5 scale keep their level: `spec.yaml` has `scale: 10` for the
new scale and no `scale` for the old one. See the [change note](#change-notes) to move an
existing course to ten levels.

### The `forge` CLI

The skills call these commands. You can also run them yourself.

| Command | What it does |
|---|---|
| `forge pages <pdf> <outdir>` | extract a PDF page by page, with an index that flags slide overlays and pages that are only a picture |
| `forge split <course>` | cut the sources into one text file per document, per `sources/manifest.yaml`; slide decks page by page, overlays dropped, transcripts added |
| `forge nb2txt <notebook.ipynb>` | a notebook as text, outputs dropped |
| `forge course check <course>` | validate `course.yaml`, the manifest and `blueprint.json` |
| `forge blueprint md <course>` | write `blueprint.md`, the readable version of the blueprint |
| `forge sources scan [--course DIR] [--lectures PATH]... [--exams PATH]... [--td PATH]... [--json]` | every PDF and notebook under the folders (or the files) given with its role and its status against `sources/inputs.json`: `new`, `changed`, `unchanged`, or `removed` (recorded, gone from a folder given now); each option repeats and takes a folder or a file; exam-forge's own output (the course pack, a folder holding `history.json`, an exam folder with `spec.yaml` and `exam.py`) is skipped under a folder and refused as a role |
| `forge sources record [--course DIR] [--lectures PATH]... [--exams PATH]... [--td PATH]...` | write `sources/inputs.json` (path, role, sha256) from the folders and files; the ingest skill's last step; the roles not given keep their entries |
| `forge blueprint inventory <tsv> [--course DIR]` | check the ingest skill's item inventory (doc, item, points, kind): points and missing numbers per exercise; with `--course`, that each item is exactly one occurrence of a pattern of its kind |
| `forge exam brief <kind> [-d N] [--chapters 1,2] [--sources exams,slides,td]` | what the exam skill plans from, short: the course's language, the definition of difficulty N, the structure of the real papers of that kind (as `forge exam stats`), the scope and its themes, the chapters, one line per candidate pattern (frequency per kind, `TD: n`, marks, the last exams using it), their capacity against the kind's item count and code share (exit 1 when they cannot fill an exam of the kind) and the docs to read whole; it reads the blueprint, never the search index |
| `forge exam brief <kind> --patterns id,id [--chapters 1,2] [--sources ...]` | the details of the patterns an exam plan chose: description, first three pitfalls, refs, TD exercises, and their chapters' notation and out-of-scope topics, each chapter once; an unknown pattern, one marked out of scope, or one outside the given scope is an error |
| `forge index build [--course DIR] [--force]` | cut every document of the course pack into chunks (a slide page, a past paper's or a TD sheet's exercise or item, a block of a lab) with their chapters and write the search index, `course/index/`; it says `up to date` and writes nothing when no document, `blueprint.json` or manifest changed |
| `forge search "<words>" [--chapters 1,2] [--kinds slides,td,exams,chapter,lab] [-k 6] [--max-chars 6000]` | the chunks that best match the words (BM25, accents and stop words ignored, French and English), each under `== <doc> <loc> (<kind>, ch. N) score S`; local and deterministic, no model and no network; refuses (`index missing or stale: run forge index build`) when a document changed since the index was built |
| `forge exam stats <kind> [-d N] [--chapters 1,2] [--sources exams,slides,td]` | with `-d`, first the course's definition of difficulty N; then the real papers of that kind (with `--chapters` or `--sources`: the patterns of those chapters from the papers of every kind, with their frequency per kind): structure, written/code mix, themes, pattern frequencies, and the patterns the last 3 exams use (exams being written included) |
| `forge exam selfcheck <exam>` | static checks of an exam's `spec.yaml` and `exam.py`, before verify; with `--course`, also no out-of-scope pattern, and warnings about a past paper's wording or function names and library functions the course never shows |
| `forge verify <exam>` | run every check, write `verify.log`, exit 1 on errors |
| `forge exam sit <exam>` | a fresh `claude -p` sits the blank paper with only Read and Glob, outside the workspace; its answers are scored into `sit.json` and `sit.log`, each run kept as `sit-<k>.json` and `sit-<k>.log` (`--reply FILE` re-scores a saved reply) |
| `forge render <exam>` | compile `sujet.pdf`, `corrige.pdf` and `indices.pdf`; refuses an exam unless the last `forge verify` passed on the same sources, course and values |
| `forge history reserve <exam> ... -d N [--scale 10] [--chapters 1,2] [--sources ...]`, `forge history cancel <exam>`, `forge history add <exam>`, `forge history recent` | reserve the directory and the plan of an exam being written, drop a plan, record generated exams, list the recent ones |
| `forge run [--model NAME] exam\|ingest [args]` | run the exam or ingest skill headless with `claude -p`; progress, tokens and time (`run.json`); everything after `exam` or `ingest` goes to the skill, but `-h` or `--help` there prints this command's help, and `--model` there is refused (it goes before the skill): neither starts a session |
| `forge tui`, `exam-forge` | open the terminal app in this folder (Sources, Exams, History); needs the `tui` extra, see [The app](#the-app) |
| `forge lecture build <dir>` | build `index.html` from `lecture.json` |
| `forge lecture gallery <outdir> [--lang en\|fr]` | a page showing every widget with its defaults (default: English) |
| `forge lecture check <dir> [--course DIR] [--people FILE] [--shots DIR] [--size WxH]` | the checks of a built lecture, one line each: `widgets` (each viz step's params, an unknown one included), `sources` (no person of the course named), `refs` (every slide reference is a page the course pack keeps), `links` (nothing loaded from the network), `page` (steps through the page in headless Chromium at 1280×900 and 1024×700, or each `--size` given: blocks too wide, widget text crossing its drawing's edge or under 10 px, steps over two screens tall); `--shots` keeps a screenshot of every state, one folder per size |
| `forge video tts\|render\|assemble\|frames\|build <dir>` | the video pipeline, step by step or all at once |
| `forge video check <dir>` | which scenes move and which are static slides, with play counts and the total duration |
| `forge video kit [module\|block]` | the animation kit's blocks: constructors, trackers, methods, docstrings |
| `forge setup-video` | check the video toolchain, install the voice engine and the transcriber, download the voice |

`forge exam brief`, `forge exam stats`, `forge index build`, `forge search`, `forge verify`,
`forge exam sit` and `forge render` take `--course <dir>`; the default is `./course`.

## The course pack

`/exam-forge:ingest` writes the course pack, the folder every other skill reads:

```
course/
  course.yaml               # name, code, language, exam formats, difficulty, labels
  sources/manifest.yaml     # every document: id, kind, PDF and pages (or notebook), meta
  sources/inputs.json       # with --lectures/--exams/--td: each input file's role and checksum
  sources/pages/<pdf>/      # the PDFs page by page
  sources/docs/<id>.txt     # one text file per document
  sources/transcripts/<id>/ # slides that are pictures, transcribed to LaTeX
  refcard.pdf               # only if the exams come with a reference card
  blueprint.json            # chapters, exercise themes, question patterns
  blueprint.md              # the same, for people to read
  index/                    # the search index of forge index build: rebuilt, never edited
```

Each document has a kind: `chapter`, `slides`, `exam_subject`, `exam_correction`,
`refcard`, `lab`, `td`, `td_correction` or `other`. A past paper's meta gives its exam kind
and year; a slide deck's gives its chapter; a TD sheet's gives the chapter it practises,
and its correction's also the id of its sheet (`sheet`).

Slide decks need two extra steps. Beamer repeats a slide once per build (`\pause`):
`forge pages` flags those earlier builds and `forge split` drops them. A proof pasted
into a slide as a picture has no text to extract: `forge pages` flags the page, Claude
reads its image and writes it out in LaTeX under `sources/transcripts/`, re-deriving
every line, and `forge split` adds the transcript to the deck's text.

`blueprint.json` maps every item of every past correction to a **pattern**: one skill,
such as "least-squares coefficients" or "a confidence interval for a proportion". Each
pattern records where it occurs, its pitfalls and where the course teaches it. Exams draw
themes and patterns in proportion to how often they appear in the real papers. From the
slides, the blueprint also records each chapter's notation, the skills the slides teach
that no paper has asked yet, what they mark as out of scope, and the patterns no slide
teaches this year. From the TD sheets, a pattern lists the sheet exercises that practise
it in `td_refs` (`"td03#2"`: exercise 2 of sheet `td03`), and a skill only the sheets
practise is a pattern with `source: td`. `blueprint.md` and `forge exam stats` show the
count as `TD: n`; the sheets never count in how often a paper asks a skill.

The exam skill does not read the whole pack. `forge exam brief` gives it the structure,
the themes and one line per pattern it may draw; once it has chosen its patterns,
`forge exam brief --patterns` gives their details and their chapters' notation, and
`forge search` finds the slide pages and TD exercises that taught each one, and the code
of the labs. It reads one past paper in full, for the
style. The index behind `forge search` is a plain file in `course/index/`, built in
seconds by `forge index build`, which the skill runs first.

`course.yaml` of the toy course, shortened:

```yaml
name: Basic Statistics
code: STAT101
language: en
formats:
  final:
    duration: 1h
    total_points: 20
    exercises: 2
    header:
      course_line: "STAT101 - Basic Statistics"
      title: "Final examination"
      rules: "Calculator allowed. No other documents except the reference card."
difficulty:
  1: "Everything given: one formula per question, results given (\"show that\") ..."
  5: "Like the real papers."
  10: "Challenge: longer chained problems ..."
```

## Your course materials stay local

The course pack, exams, lectures and videos are written in your working folder. The
skills tell Claude never to copy any of it into this repository or any other git
repository. `forge` makes no network calls, except `forge setup-video`, which
installs the voice engine and the transcriber from PyPI and downloads the voice and the
transcriber's model from Hugging Face. The course text that Claude reads goes to Claude
as part of your Claude Code session, like any file you open there.

The skills tell Claude to keep personal data out of what it writes: no student names,
numbers or e-mails from lab notebooks, and no teacher names in lectures.

## Costs: none beyond your Claude subscription

Every AI step is Claude Code. The slash commands run in your session, and `forge run`
runs `claude -p`. Both use the account you are logged in with, within your
subscription's usage limits. `forge run` removes the variables that would switch claude
to API billing or another provider (`ANTHROPIC_*`, `CLAUDE_CODE_USE_*`,
`CLAUDE_CODE_API_KEY_*`), so a key left in your shell is not used. It cannot change your
settings files: if they set an `apiKeyHelper` or an API key, Claude Code uses it.
`forge exam sit` also runs `claude -p` on your subscription, the same way: one call per
sit. A `forge run` prints what it used (`tokens: ... · 12 min 47 s`) and saves it in
`run.json`; the blind sit's own session is not in that figure.

Everything else is free and runs on your machine: the checks, XeLaTeX, the lecture
build, manim, piper and faster-whisper.

## Change notes

**Difficulty on ten levels, scoped exams, TD sheets (the app release).** For a course you
already ingested:

- *Difficulty.* `-d` now goes from 1 to 10. A `course.yaml` with the old five-level
  `difficulty` map keeps working: `forge course check` prints a warning, and a level of 1
  to 10 reads the nearest old entry (`-d 9` reads the old level 5, then adds the 10-level
  wording that goes beyond it). To migrate, replace the map with ten entries, 1 to 10, where
  5 is "like the real papers" (the toy course's `course.yaml` has them; write them in your
  course's language): your five old texts fit the levels 1, 3, 5, 7 and 8, and you write the
  levels between them. `forge course check` then prints no warning. Any other set of keys is
  an error.
- *Old exams* keep their number: an exam folder whose `spec.yaml` has no `scale` is on the
  old 1-5 scale and verifies, renders and lists as before; its `history.json` entry shows as
  `d3/5`. New exams write `scale: 10`.
- *Verify again after a migration.* Each exam's `verify.state` holds the hashes of the
  `course.yaml` and `blueprint.json` it was verified against. Rewriting the difficulty map to
  ten levels, or re-ingesting (to add TD sheets), changes them, so `forge render`,
  `forge exam sit` and `forge history add` refuse the exams made before (`... changed after
  verify.log: run forge verify first`) until `forge verify <exam>` runs again: local and free,
  no Claude session.
- *TD sheets* are a new document kind (`td`, `td_correction`) and a source of questions. A
  pack without them loads unchanged; add them with `/exam-forge:ingest --td <folder>`.
- *Scoped exams* (`--chapters`, `--sources`, `--instructions`) are new options; an exam
  without them is written as before.
- *Ingest by folder role* records the files it read in `sources/inputs.json`. A pack built
  without it still works; the app offers **Mark the current files as indexed**, and the
  first `forge run ingest --lectures ... --exams ...` on such a pack reads all of the files
  again.
- *The search index* (`course/index/`) is built by `forge index build`, which the exam skill
  runs first; it is generated output, so keep it out of git.

**Lecture widgets and player (v2).** Defaults a lecture may notice:

- `confusion-matrix`: the axis titles are "True class" and "Predicted class" ("Actual" and
  "Predicted" before), in French "Classe réelle" and "Classe prédite" ("Réel" and "Prédit"
  before). In French the cells are VP, FP, FN and VN, the French convention (TP and TN
  before); the `labels` keys `TP`, `FP`, `FN` and `TN` rename them.
- `contingency-simpson`: the pooled sentence gives the winner's rate first.
- `scatter-regression`: the R² readout shows R² = 1 − SSE/SST.
- French widget text has a narrow no-break space before ; : ! ? and », after «, and
  before % in `kmeans-stepper` (24,3 % in French, 24.3% in English as before). A percent
  sign never leaves its number for the next line.
- Every widget takes `labels` (its words, by key), `lang` and `decimal`. With
  `decimal: ","` a number's decimal point is a comma, and a list of numbers is separated
  by " ; " ([1,5 ; 2]); a list of anything else keeps its comma ([a, b]).
- `forge lecture check` reports a widget param no widget key matches as an error, with the
  valid keys.
- A viz step whose widget and caption do not fit the screen keeps its drawing at 0.75 of
  its size or more, and its text at 10 px or more. From 1100 px of width it puts the
  widget's controls beside the drawing. What still does not fit scrolls.
- Under 1100 px of width (a 1024 px laptop) a step's kind (Definition, Example…) goes
  above it instead of in a left column, so the step gets the width it has at 1280 px.
- A step taller than the screen: → (↓, Space, the next button, a swipe) scrolls it first,
  ← scrolls back up before leaving it, and a fade with ↓ at the bottom edge and « · ↓ »
  after the step counter show that more is below.

## Development

```bash
uv run pytest                        # skips the slow, network and browser tests
uv run pytest -m slow                # needs manim, dvisvgm, ffmpeg and forge setup-video
uv run pytest -m network             # checks the reference voices' hashes against their URLs
uv run pytest -m browser             # whole lectures in headless Chromium (minutes); needs node and Chromium
node --test tests/js/*.test.mjs      # widget tests
```

The default run keeps two quick browser tests: one widget (the histogram's defaults) and
one page (`forge lecture check` on a short lecture). They skip without node or Chromium.

On Node 25, `node --test tests/js/` fails: pass the files, as above.

`tests/test_no_leak.py` guards the repository against course material. It reads the
forbidden terms, one per line, from `.leak-terms` at the root. That file is gitignored,
and the test skips without it.

## License

MIT
