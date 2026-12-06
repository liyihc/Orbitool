# FAQ

## Cannot open Orbitool

Possible reasons and fixes, in any order:

- Use Windows.
- Install `.NET Framework` **≥ 4.7.2**
  ([download](https://dotnet.microsoft.com/en-us/download/dotnet-framework)).
- Avoid non-ASCII characters in the Orbitool path.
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

To help the maintainers, click **Open log folder** (or open `log.txt` next to
`Orbitool.exe`) and attach the log to your report.

## Why do exported times have no time zone?

The time zone is not recorded in the RAW file. Note the time zone when you take
measurements.

## How do I skip or narrow denoising?

Press **skip** on the [Noise tab](noise.md) to denoise nothing, or set global
noise and LOD to `-1` to denoise only specific mass points.

## Does average-by-scan-number count both polarities?

No. Averaging filters scans by the selected charge, so only scans matching the
polarity are averaged. See [Files tab](file-tab.md#average).
