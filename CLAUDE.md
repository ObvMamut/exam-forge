# exam-forge — notes for Claude Code

A Claude Code plugin (`skills/`) plus the `forge` CLI (`src/forge/`). The skills do the
judgement (reading a course, writing an exam, a lecture or a video script); `forge` does
everything that must be exact and repeatable (splitting PDFs, verifying every number,
rendering PDFs, synthesising and checking speech, rendering video). When a skill and the
CLI disagree, the CLI is the contract: fix the skill's wording or add a check to the CLI,
never work around a check in a skill.

## Layout

| Path | What |
|---|---|
| `skills/{ingest,exam,lecture,video}/SKILL.md` | the four skills; each is long and self-contained, read the whole file before editing one |
| `src/forge/cli.py` | argparse entry point; each module adds its subcommands through `register(sub)`; imports stay lazy (start-up is ~40 ms, keep it) |
| `src/forge/course.py`, `blueprint.py`, `sources/` | the course pack: `course.yaml`, the sources manifest (doc kinds include `td` and `td_correction`), the blueprint of patterns (`source: exams\|slides\|td`, `td_refs`); `sources/scan.py` is `forge sources scan\|record`, the input folders by role against `sources/inputs.json` |
| `src/forge/index.py` | `forge index build` and `forge search`: the local BM25 index in `<course>/index/` (generated, gitignored; refuses when stale) |
| `src/forge/run.py` | `forge run`: the exam and ingest skills headless with `claude -p` (stream-json progress, tokens, `run.json`, cancel) |
| `src/forge/exam/` | spec (difficulty 1-10, `scale`, `scope`), `verify`, `selfcheck`, `render` (LaTeX), `sit` (blind solver), `history`, `stats`, `brief` (what the exam skill plans from: the list, then `--patterns` details) |
| `src/forge/tui/` | the terminal app (`exam-forge`, `forge tui`; the `tui` extra): `workspace` (`exam-forge.yaml`), `runner` (forge subprocesses, no Textual), and the Sources, Exams and History tabs; Textual is imported only when the app opens |
| `src/forge/lecture/` | `lecture.json` → offline `index.html`; `check` drives headless Chromium; widgets in `assets/widgets/` |
| `src/forge/video/` | `spec` (`video.yaml`, `timings.json`), `tts` + `qc` (transcript check), `engines` + `workers/` (each voice engine runs in its own venv and never imports `forge`), `scene_base` (`Lesson`), `style`, `kit/` (animation blocks), `render`, `frames`, `assemble`, `check` |
| `examples/toy-course/` | the only course material allowed in the repo: three chapters, two past finals, three TD sheets (`src/*.tex` typeset with `latexmk -xelatex`, then `forge pages` and `forge split` for `course/sources/`) |
| `tests/` | pytest; `tests/js/` for the widgets (node); `tests/fixtures/qc_corpus.tsv` is the transcript check's corpus |

## Commands

```bash
uv sync --extra video --extra tui         # dev env with manim and Textual (the terminal app)
uv run --extra video --extra tui pytest -q   # default run: ~3000 tests, about 12 minutes
uv run --extra video pytest tests/test_tts.py tests/test_qc_corpus.py -q   # run the files you touched first
uv run --extra video pytest -m slow       # renders real scenes; needs manim, dvisvgm, ffmpeg, forge setup-video
uv run pytest -m browser                  # whole lectures in Chromium (minutes)
node --test tests/js/*.test.mjs           # widget tests (pass the files; `node --test tests/js/` fails on Node 25)
```

The test files are named after the module (`test_verify.py`, `test_sit.py`,
`test_video_scene.py`, …): `ls tests` before guessing a name. Read the pytest summary
line (`N passed`), not only the exit code.

## Rules

- **The repository is public.** No course material in any tracked file, commit or
  message: no slide text, past-paper wording, course or teacher names, notebooks, voice
  clips, model weights. Generated output (`course/`, `exams/`, `lectures/`, `videos/`)
  is gitignored. `tests/test_no_leak.py` checks every tracked file against `.leak-terms`
  (untracked; never print it, never commit it). Run it before every push, and scan the
  history of the commits being pushed, not only the final tree.
- **Skills stay general.** An example in a skill uses the toy course or invented data,
  never a real course. Never write the name of a person connected with a course.
- **Checks are the product.** Do not weaken a check, widen a tolerance or add a
  `qc_accept`-style escape to make a case pass; fix the cause, or report it. A check that
  refuses must leave the folder it refused byte-identical.
- **Everything free and local.** No paid or metered API, no account, no key. AI runs only
  through the user's Claude Code login (`forge run`, `forge exam sit` call `claude -p`
  with `run.child_env()`, which strips billing variables).
- **Voice licences:** never pass `--accept-licence` or set `COQUI_TOS_AGREED` on the
  user's behalf. Engine pins and licence URLs live in `video/engines.py` and
  `video/voices.py`; the network test (`-m network`) checks them.
- **Commits** use the user's own git identity, with no AI attribution trailer or line.

## Gotchas

- Claude Code reads this plugin **live from this folder** (a `directory` marketplace):
  editing `skills/` changes the skills of every session that has the plugin enabled, on
  whatever branch is checked out here.
- `forge` on PATH may be a `uv tool` install without the `video` extra: for anything
  that imports manim, use `.venv/bin/forge`.
- A `forge video tts` run talks to its worker over a JSON-lines protocol: do not change
  a worker or the caller's side of that protocol in this checkout while a run is going.
- `pgrep -f "forge video tts"` matches the shell that runs it: check for a running
  synthesis by the worker process, not by the command line.
- `forge run exam|ingest` hands every later argument to the skill: `forge run exam --help`
  starts a real `claude -p` session. Use `forge run --help`.
- Many tests copy `examples/toy-course/`: a change to it moves pinned counts (chunks, patterns
  in the app's summary, `tests/fixtures/golden/stats_toy_final.txt`); `tests/test_td.py`
  builds its TD cases on a copy with the toy's own sheets stripped (`without_td`).
- Manim writes a `media/` cache in the folder it runs from (ignored here).
- Feature work goes in a worktree (`../exam-forge-wt/<task>`), merged into the
  development branch with `--no-ff`; `main` is what is published.
