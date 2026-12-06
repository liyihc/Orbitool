# Logging

Where records go, what a record says, and when to emit one. **Format** and
**when** are two separate rules.

## Where records go

`Orbitool/logger.py` builds the `Orbitool` logger: a `TimedRotatingFileHandler`
writing `log.txt` next to the executable (`paths.py`, `LOG_PATH`, midnight
rotation, always UTF-8), plus a stdout handler only when `sys.stdout` exists — a
windowed PyInstaller build has no console stream, and a handler on it would fail
with `'NoneType' object has no attribute 'write'` while logging the real error.
Emit through the `logger` wrapper — `logger.i(TAG, content)` (and `d` / `w` /
`error` / `exception` / `critical`) — which prepends `[TAG] `. `logger.py` skips
the file handler when `pytest` is imported, so a test run never writes the
`log.txt` a user sends to support (see [development.md](development.md)).

## Crash path

`crash.py` at the repository root (stdlib only, importable without `Orbitool`)
owns failures that happen before or outside the logger. It must not import the
package: doing so runs settings and logger setup and can replace the original
traceback with a secondary failure.

- A main-process failure that prevents start-up is logged as UTF-8 with
  unencodable characters replaced, printed only when `sys.stderr` exists, and
  shown as one native `MessageBoxW` naming the error and the log path
  (`handle_main_exception`); Qt may not exist yet.
- A multiprocessing spawn child (`is_spawn_child`, recognised by the
  `--multiprocessing-fork` argument in `sys.argv`/`sys.orig_argv`) redirects
  `sys.stderr` to
  `log.txt` at import time, before `freeze_support()` and unpickling, because the
  stdlib process bootstrap prints a worker's traceback to `sys.stderr` directly
  instead of through `sys.excepthook`. The child writes the traceback and exits
  non-zero quietly, without a PyInstaller script-error box per worker
  (`install_child_logging`).
- Neither path may raise: a missing stream or an unwritable log is ignored so
  that the reporting failure never replaces the failure being reported.

## Format

One shape for every record, user action or internal step alike:

```
[TAG] func_name() key=value ...
```

`TAG` is the emitting file's stem or the owning class. `content` is the function
name plus the key values at that point — the parameters that matter or the
result. Don't dump long data; log a count. Exceptions keep their traceback
(`logger.error(msg, exc_info=e)`; `w` takes the same keyword, for a failure the
caller handled).

## Worker lifecycle

A pool worker is a separate interpreter, so its start-up record is the only
place its own memory numbers can be read:

- The parent records the pool start before submitting the readiness probe, with
  the cached per-worker baseline (`unknown` before the first probe):
  `[MultiProcess] _run() workers=N baseline=<MB|unknown> commit=<used>/<limit> ram=<available>/<total>`
  (GB, one decimal).
- Each worker records after `init_process` adopts the settings:
  `[worker] init_process() pid=<pid> working_set=<MB> commit_available=<GB> ram_available=<GB>`.
- The successful probe's working set becomes the session baseline and is
  logged as `[MultiProcess] _wait_for_probe() working_set=<MB>`.
- When the watchdog sees a dead worker it adds one
  `[MultiProcess] _log_worker_failure()` error record with the exit code(s) and
  the counters from pool start and from detection; the task fallback then logs
  the `WorkerFailure` with its traceback. The dialog shows the same exit code
  in unsigned hex.

## When

Emit a record on an obvious active user operation, or at a key moment in the
work. No central hook and no helper — call `logger.i` at the handler.

This convention is documented rather than asserted; there is no test for it.
