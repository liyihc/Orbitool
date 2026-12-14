# Split averages by matching settings without a group dimension

## Status

accepted

## Context

Users need to average only scans with the same acquisition settings: in one
`.RAW`, `sid` (source SID in the scan filter string) can change between 0 and
50, and scans with different settings must never share an average. The settings
change in contiguous runs (`AAAAA BBBBB CCCCC`), not interleaved at the same
time, so the two averaging modes behave differently:

- **Time mode** (`every … period(s)`) uses a global time grid. A period may
  cross a setting boundary; the scans of each run inside it must be averaged
  separately.
- **Scan-count mode** (`every … spectra`) cuts N-scan blocks inside each setting
  run; a block never crosses a run boundary.

A previous design added a parallel group dimension: `group` values on
`Spectrum`, `SpectrumInfo`, `TimeSeries` and the data lists, with a
`(period, group)` identity. It would have multiplied spectra by groups ×
periods, required migrating the saved spectra and splitting time series per
group, and touched every consumer that groups pieces by `average_index`.

## Decision

- Each averaged spectrum is a **contiguous, non-overlapping time segment** in
  time order. No `group` or `period` dimension is added to `Spectrum`,
  `SpectrumInfo`, `TimeSeries`, `data/raw_spectra`, `data/calibrated_spectra`,
  or `data/time_series`.
- The user selects **matching settings**: `whole scan filter` (`string`), or
  the existing scan filter fields (`polarity`, `mass`, `CiD`, `scan`). `sid` is
  not parsed in v1; the whole filter string already separates different SIDs.
  Values are discovered from the scans, never entered. A **setting run** is a
  maximal contiguous sequence of scans with the same matching-setting values;
  runs follow the raw scan order and may cross `.RAW` file boundaries.
- **Time mode**: a global period with one surviving run keeps the period's
  bounds; with several runs, the period is partitioned at the time of the next
  run's first scan (first run starts at the period start, last run ends at the
  period end). Each row's `start_time`/`end_time` are its own sub-range.
- **Scan-count mode**: within each setting run, scans that pass the spectrum
  filter are taken N at a time (the last block may be shorter). The current
  global raw-scan grid is replaced by this per-run rule, which changes results
  when the base filter removes scans.
- Each row's existing `FileSpectrumInfo.filter` stores the **effective filter**
  (base spectrum filter + its run's matching-setting values). `average_index`
  still numbers file pieces within one row; the existing Spectra List, Noise,
  Calibration and TimeSeries grouping by `average_index` is unchanged.
- Add a non-dimension `scan_num` field on `SpectrumInfo` (per file piece, summed
  for a displayed row and for the calibrated spectrum), filled at build time
  with the number of scans matching that row's time range and effective filter.
  Damaged scans dropped at read time are not subtracted. Old workspaces default
  to `-1` (unknown).
- Bump the workspace format version with a no-op updater so an older build
  refuses new workspaces whose effective filters contain keys it cannot parse;
  old workspaces are not rewritten.
- UI: the section is **`Average separately by`** with a tooltip explaining the
  rule and that values come from the scans. A read-only table below the
  imported-files table lists each distinct full scan filter string with its
  parsed polarity, mass range, CiD, scan mode / data and scan count in the
  current time range, independent of the matching checkboxes and Spectrum
  filters. The Spectra List gains a
  `Scan settings` column only when a split is active; it shows `key=value` for
  selected fields joined with ` + `, or the full filter string for
  `whole scan filter` (no SID extraction; truncated in the cell, full in tooltip
  and export). `Scan settings` export works from both the File and Calibrate
  stages, one row per currently displayed spectrum, matching calibrated rows
  back to file-tab rows by time range/order.

## Consequences

- Old workspaces load and behave exactly as before when no matching settings are
  checked; no migration of spectra or time series is needed.
- Time series uses each spectrum's `start_time` (its sub-range start), so points
  stay unique and monotonic; there is no per-group series split.
- Scan-count mode changes results for filtered scans compared with the old
  global raw-scan grid; this is intentional and must be stated in the commit.
- Spectrum identity becomes its time range; Peak Fit persistence (see
  `docs/dev/todo/peak-fit.md`) keys on that instead of a group or list index.
- A stale effective filter from a newer build can include `string`/fields the
  old reader does not understand, hence the version bump and `too_new` refusal.
- There is no stored group list; values are rediscovered on each build. The
  settings column and export are derived from each row's effective filter.
- Overlapping multiple filter recipes (e.g. TIC≥1e4 and TIC≥2e4 in one run) are
  not covered; a `recipe` dimension can be added later if needed.

## Considered Options

- **Parallel group dimension** (`group` on rows/spectra/time series, `(period,
  group)` identity): rejected — the real data has contiguous runs, not
  same-time parallel spectra; the dimension would multiply spectra, force a
  time-series split and migrate saved data.
- **Predeclared group table** (user builds `sid=1`, `sid=2`, … and edits each
  filter): rejected — duplicates values between the group name and filter,
  requires manually adding new settings, and defeats discovery.
- **Keeping period bounds on split rows**: rejected — two spectra would share
  `start_time` and collide in time series, reintroducing the need for a
  dimension.
