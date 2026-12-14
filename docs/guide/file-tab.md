# Files Tab

Import RAW files and average them into the spectra the rest of the pipeline
works on.

![Files tab](img/file-tab.png)

## Import

- **Import file(s)** (`Alt + I`) or drag files onto the window.
- **Import folder** (`Alt + F`), with the **Subdirectory** checkbox to recurse.
- ![Drag and drop files](img/dragdrop-files.gif)
- ![Drag and drop a folder](img/dragdrop-folder.gif)
- Choose the **polarity** (positive or negative) of your spectra.
- **Remove selected** (`Del`) drops the selected files from the table.
- Any `.RAW` that cannot be imported is left out on its own: a file that holds
  no mass-spectrometer data, one the reader cannot open (not a real `.RAW`, or
  truncated) or whose header it cannot read, and one whose scan-time window
  conflicts with a file already in the table. The rest of the batch or folder is
  still imported, and the files left out are listed once afterwards in a
  **Skipped .RAW files** dialog with a reason for each (they also appear in
  `log.txt`). A skipped file is not part of the workspace at all — nothing later
  tries to read it.

## Filter and pick

- **Spectrum filters** narrow which scans are averaged: add a row with `+`,
  remove it with `-`, then **refresh filter**. Each row is a
  property / operator / value condition, or a **TIC** comparison
  (`==` / `<=` / `>=`). An averaging period whose scans all fail the filters
  has no data, so it is left out of the list instead of appearing as a row that
  fails when clicked; the build reports how many were dropped.
- **Show spectra for** — **Selected file(s)** (`Alt + S`) or **All file(s)**
  (`Return`) — populates the [Spectra List](dockers.md) with the matching
  spectra. **All if no peak selected** style behaviour applies here too.

## Average

![Custom average period](img/custom-average-period.gif)

The **Average** group defines how spectra are binned:

- **every … period(s)** — average by collection-time window. The duration field
  accepts values like `1000s`, `10m5s`, `1h`, `2h5m`.
- **every … spectra** — average by scan number. With **Average separately by**
  enabled, only scans that pass the **Spectrum filters** are counted inside each
  setting run, in blocks of N; a final shorter block is kept and a block never
  crosses a setting boundary. This changes results compared with earlier builds
  when a Spectrum filter removes scans. With no matching setting checked, the
  existing global scan grid is unchanged.
- **custom** — adjust a single period's borders, or change all periods at once.
  You can export the periods as a CSV, edit it, and import it back. (Generating
  periods by number is marked "coming soon".)

### Average separately by

**Average separately by** keeps scans with different acquisition settings out
of the same averaged Spectrum. The setting values are read from the scans;
nothing is entered by hand. Check one or more of `whole scan filter`,
`polarity`, `mass`, `CiD` and `scan mode / data`; checked fields are combined
with AND. `whole scan filter` uses the complete scan filter string (it does not
extract `sid`) and disables the individual fields while checked. Leave every
box unchecked to keep the previous averaging behaviour; the group is disabled
when **Average** is off.

A **Setting run** is a maximal contiguous sequence of scans with the same
checked setting values, even across `.RAW` files. In the **every … period(s)**
mode a period that crosses a setting boundary is split into one Spectrum per
surviving setting run, with adjacent start/end sub-ranges in time order; a
period with only one surviving run keeps the period's own bounds. In the
**every … spectra** mode each setting run is cut into blocks of N scans that
pass the Spectrum filters. A period with no surviving scan is dropped as an
empty period.

The read-only table below the imported-files table lists every distinct full
scan filter string found in the current time range. It shows the whole string
together with its parsed polarity, mass range, CiD and scan mode / data, then
the number of scans with those settings, before the Spectrum filters narrow
them. It does not depend on the **Average separately by** checkboxes.

The **Use time range** box limits the source window: set **from**/**to**,
tick **auto**, or **adjust to selected files**.

These buttons configure the averaging; they do **not** start a calculation. The
actual averaging runs when spectra are added.

A scan whose FT profile is empty — a damaged or interrupted acquisition — cannot be
averaged. It is left out of its window instead of aborting the run. The noise tab,
where spectra are actually read, lists the files it had to repair in a **Damaged .RAW
files** dialog whenever it reads them (they also appear in `log.txt`), so a repaired
spectrum is never handed over silently. Nothing else about such a scan looks wrong: its
TIC and every acquisition field match the healthy scans, so that report is the only way
to notice the damage.

## Shortcuts

| Key | Action |
| --- | --- |
| `Alt + I` | Import file(s) |
| `Alt + F` | Import folder |
| `Del` | Remove selected file(s) / delete a filter row |
| `Alt + S` | Show spectra for selected file(s) |
| `Return` | Show spectra for all file(s) |
