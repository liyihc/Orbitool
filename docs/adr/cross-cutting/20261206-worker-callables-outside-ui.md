# Keep worker callables outside the UI modules

## Status

accepted

## Context

Every parallel worker is a fresh interpreter, and pickle resolves a callable it
is handed by importing the callable's defining module by name in the child. On
2026-12-04 a worker died while importing matplotlib with
`MemoryError: Unable to allocate output buffer`. The traceback went through the
task's tab module: the UI package, the manager, the workspace, the readers and
pythonnet, then matplotlib — before the worker ran one item. That import cost is
paid *per worker*, so it is multiplied by the configured worker count exactly
when the machine's Windows commit limit is tight.

Moving only the six task item functions would not have been enough: the pool
framework module (`Orbitool/UI/manager/thread.py`) handed two of its own methods
to the pool (the per-item wrapper and the initializer), so the child imported
the UI utilities and the manager/workspace chain through them as well. The
failure and the cost had the same root.

## Decision

Worker callables live outside the UI modules:

- The per-item wrapper, the pool initializer and the readiness probe live in
  `Orbitool/worker.py`; the task machinery imports them from there and never
  passes its own methods to the pool.
- Each task's `func` references a module-level function in the model module that
  owns the operation (spectrum, calibration, peak-fit, timeseries). It is never
  a function defined in the tab's `*UiPy.py` module.
- `read`, `read_len`, `write` and `exception` stay on the task class: they run
  in the parent process and are not pickled to a worker.

A callable that crosses the process boundary must therefore live in a module
whose transitive imports exclude `Orbitool.UI`, `PySide6`, matplotlib and
pythonnet/`clr`.

## Consequences

- A new task class must follow the rule: point `func` at a model function.
  `test_worker_boundary.py` (`Orbitool/UI/manager/tests/`) scans the production
  `*UiPy.py` tab modules for `MultiProcess` subclasses and fails when a `func`
  stays under `Orbitool.UI`; a parametrized fresh-interpreter test imports each
  item function's module and `Orbitool.worker` and fails when the UI, Qt,
  matplotlib, pythonnet or `clr` appears in `sys.modules`.
- The boundary covers callables only. Data pickled to a worker can still pull
  Qt or `clr` through its classes: a denoise item carries `FileSpectrumInfo`
  (readers → `clr`) and a calibration item carries `CalibratorInfoSegment`
  (`models.workspace` → Qt). That remains a known footprint and is not "fixed"
  by this decision.
- SciPy is allowed; `models.peakfit` and other model modules may import it. The
  point is to remove the UI/Qt/matplotlib/pythonnet chain, not every third-party
  package.
- The framework and task classes keep importing the UI freely; only the
  pickled callables are constrained. The package root (settings/logger) still
  runs in each worker, as before.
- A reproducible fresh-interpreter measurement (`GetProcessMemoryInfo`) of the
  callable import footprint gave roughly 252 MB per worker before the change
  (one old tab module) and roughly 120 MB after (worker module plus the item
  function's model module). The remainder is the package root and the model
  chain; see the ticket for the per-task numbers. The real worker start-up log
  line (`[worker] init_process() working_set=…`) reports the smaller, pre-item
  number because the item module is unpickled after the initializer runs.

## Considered options

- **Move only the task item functions.** Rejected: the framework module's own
  wrapper and initializer still made every worker import the UI utilities and
  the manager/workspace chain, so the UI/pythonnet share would remain.
- **Move `read`/`write`/`exception` out of the task classes too.** Rejected:
  those hooks run in the parent process and are not pickled; moving them would
  churn parent-side code for no worker-memory gain and is out of scope.
- **Lazy-import matplotlib/pythonnet in the parent.** Rejected: it would not
  help a spawned worker, which imports the callable's module itself, and it
  changes parent behavior for no guarantee.
