## Project overview

Orbitool: a Windows desktop GUI (PySide6, HDF5 workspaces) for Thermo Fisher
mass-spec (`.RAW`) data — denoise → peak shape → calibration → peak fitting →
formula / mass defect / time series — for atmospheric and environmental chemistry
researchers. Maintained by Shanghai Jiao Tong University with partners in China,
France and Finland.

## Development commands

uv-managed (Python 3.14, `uv.lock`). `docs/dev/development.md` is the only source
for the setup build (Cython extensions — required before imports or tests work),
the test command, running the app, UI code generation and packaging. Read it first.

## Repository layout

- `Orbitool/` — `base/` (HDF5 serialization), `models/` (domain logic), `UI/`
  (PySide6), `utils/` (runtime utilities, Thermo RAW readers)
- `tools/` — build/dev tooling (pyuic, Cython); unrelated to `Orbitool/utils/`
- `notebooks/` — experiments · `resources/` — icons
- `docs/` — `guide/` (user manual, entry `docs/guide/index.md`), `dev/`, `agents/`

## Notes

- Reply in the user's language
- A pitfall that lives in one file belongs in that file's comments/docstring, not
  here; AGENTS.md holds cross-cutting traps and pointers only
- Comments are a last resort — if code can express it, write the code. Aim for a
  file with none; keep one to two lines; go longer only for a severe trap that
  earns every line
- Never commit data: `*.RAW`, `data/`, `*.Orbitool` are gitignored while
  `models/*/tests/` fixtures are tracked, so ignore added data/CSV paths one by
  one — never all CSVs
- Judge a test run by its exit code (`$LASTEXITCODE`); never pipe `pytest` through
  `Select-Object -Last N`, which hides tracebacks
- Past simple quoting or globbing, write a short Python script and run it with
  `uv run python`; for plain searches use `rg -m N 'pattern'` in single quotes
- Code and docs land together in one change: `docs/guide/` for behaviour,
  `docs/dev/` for commands and builds, plus `readme.md`, `GLOSSARY.md` or
  `docs/adr/` where they describe what changed. `docs/dev/` states contracts and
  entry points, not mechanics — even for a framework doc — so point at the
  authoritative `file`/`symbol` — a relative link or backticked path, never a line
  number — and leave the reason in the code's docstring. `docs/guide/` is exempt:
  it keeps its own account of the workflow, for readers who do not read code
- Every UI operation needs a visible control; implicit gestures (double-click
  magic, hotkey-only) are not allowed
- Respect the existing UI layout and order: place new controls where their
  related controls already sit, keep the surrounding order, and confirm the
  exact position when it is ambiguous instead of inventing a new placement
- Tab background work (`ui_task`/`background`, modes, error and abort contracts):
  see `docs/dev/ui-tasks.md`
- Logging (level, TAG, what to log): see `docs/dev/logging.md`

## Agent skills

- Issues: markdown under `.scratch/<feature>/` — `docs/agents/issue-tracker.md`
- Triage labels: `docs/agents/triage-labels.md`
- Domain docs: root `GLOSSARY.md` + `docs/adr/` — `docs/agents/domain.md`
