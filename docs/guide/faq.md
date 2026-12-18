# FAQ

## Cannot open Orbitool

Possible reasons and fixes, in any order:

- Use Windows.
- Install `.NET Framework` **≥ 4.7.2**
  ([download](https://dotnet.microsoft.com/en-us/download/dotnet-framework)).
  If loading the runtime fails, Orbitool tells you when it is missing or too old
  and offers an **Open download page** button. Install it, then start Orbitool
  again.
- Avoid non-ASCII characters in the Orbitool path.
- If Orbitool says files are missing, damaged, or blocked by Windows, your
  antivirus may have quarantined files in `_internal/` (for example
  `_internal/pythonnet/runtime/Python.Runtime.dll`) or the zip was not fully
  extracted. For files downloaded from the internet, right-click the zip,
  open **Properties**, check **Unblock**, apply, then extract it to a new
  folder. Or run in PowerShell:
  `Get-ChildItem -LiteralPath '<Orbitool folder>\_internal' -Recurse -File | Unblock-File`.
  Restore quarantined files if needed and add the Orbitool folder to your
  antivirus exclusions.
- If Orbitool creates `log.txt` but shows no window, your antivirus is probably
  scanning it — wait; subsequent launches will be fast.

If that doesn't help, check `log.txt` (next to `Orbitool.exe`) and send it to the
maintainers listed in the [README](../../readme.md).

## Orbitool says the system is short of memory

A task stopped because Windows could not provide the memory it requested. This is
a shortage on your machine, not a broken file or a bad setting; the same work
will run once memory is freed.

- Close other programs to free memory.
- On the **Settings → General** tab, lower **use cpu cores**. Each core starts a
  separate worker process, and fewer worker processes need less memory.
- Retry the task.

The warning shows the current commit and RAM numbers. To help the maintainers,
click **Open log folder** in the warning (or open `log.txt` next to
`Orbitool.exe`) and attach the log to your report.

A worker process that stopped with exit code `0xC0000017` (Windows
`STATUS_NO_MEMORY`) is reported here as well. Every other exit code is reported
as a worker process failure, not as proof of a memory shortage.

## Orbitool says a worker process failed

A task runs its items in one or more worker processes. One of them stopped
unexpectedly, so Orbitool stopped the task instead of waiting for an item that
would never finish.

- If the failure happened while the task was starting, no item had been
  processed.
- If it happened in the middle of the run, the partial results were discarded;
  retry the task to start from clean data.
- The warning shows the worker's exit code (for example `0xC0000005`). It is a
  technical identifier; include it in a report.

When Orbitool can read the machine's memory numbers, the warning may also say
that free commit memory was below what the configured worker processes are
estimated to need. That is measured evidence, not proof: the exit code alone
does not show what caused the death. In that case close other programs and lower
**use cpu cores** on the **Settings → General** tab before retrying.

To help the maintainers, click **Open log folder** (or open `log.txt` next to
`Orbitool.exe`) and attach the log to your report.

## Why do exported times have no time zone?

The time zone is not recorded in the RAW file. Note the time zone when you take
measurements.

## How do I skip or narrow denoising?

Press **skip** on the [Noise tab](noise.md) to denoise nothing, or set global
noise and LOD to `-1` to denoise only specific mass points.

## Does average-by-scan-number count both polarities?

The **Spectrum filters** decide which scans are averaged. With **Average
separately by** checked, scans passing the filters are counted in blocks of N
inside each setting run, so a run with both polarities only counts the scans
that pass the filter. See [Files tab](file-tab.md#average).
