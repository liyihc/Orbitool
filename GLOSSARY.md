# Orbitool

Orbitool is a Windows desktop GUI tool for processing Thermo Fisher mass-spec
(`.RAW`) data: denoise → peak shape → calibration → peak fitting → formula /
mass defect / time series.

## Mass List

**Mass List**:
The workspace's ordered list of m/z rows, each carrying an optional formula, used
to fit peaks and build time series.
_Avoid_: mass table, peak list

**Import** (mass list):
Replace the current Mass List with the rows read from a CSV.
_Avoid_: load, open

**Merge** (mass list):
Union a CSV's rows into the current Mass List; within tolerance an entry joins an
existing row, otherwise it is inserted.
_Avoid_: append, combine

**Compare** (mass list):
Preview Import and Merge against the current Mass List side by side, then commit
one of the three as the new Mass List.
_Avoid_: diff, versus

**Tolerance** (mass list):
The relative m/z window in which two rows are considered the same mass;
entered in ppm. Governs Add, Import, Merge and Compare alike.
_Avoid_: precision, resolution

## Files

**Skipped .RAW file**:
A `.RAW` an import left out entirely: the reader could not open it, read its
header, or use its MS instrument, or its scan-time window conflicts with a file
already in the list. It never joins the workspace, so no later step reads it.
_Avoid_: unreadable file (only one of the reasons), failed file

## Spectra

**Spectrum** (Spectra List):
One averaging period over one or more `.RAW` files: the unit the Spectra List
lists as a row and the later tabs read. Its start and end times are the
period's, even when the spectrum filter leaves only some of its scans.
_Avoid_: averaged scan, spectrum window

**Spectrum filter**:
A scan-level condition on a scan's filter fields (`string`, `polarity`, `mass`,
`CiD`, `scan`), plus optional TIC comparisons, that decides which scans enter
an average. It is recorded when the list is built and applied when a spectrum
is read.
_Avoid_: scan filter

**Empty window**:
An averaging period with no scan left after the spectrum filters. It is
dropped when a list is built, so a rebuild never lists it.
_Avoid_: empty spectrum (that is a spectrum that failed to read, reported
separately)

## Processing

**Worker process**:
One OS process from the task's pool; it runs one item at a time. **use cpu
cores** on **Settings → General** sets how many run in parallel. A worker
process is not a thread.
_Avoid_: worker thread, child process

## Formula

**Isotope** (formula result):
One isotope-composition entry in the isotope distribution table of a calculated
formula (for example `C[13]H4`), as opposed to an element's isotope.
_Avoid_: isotopologue, isotope species

## Peak Fit

**Segment** (Peak Fit):
A raw peak from the fit input. Its split fitted peaks form one contiguous group
in the Peak List, and one Peak Fit window edits that group.
_Avoid_: big peak, cluster

**Peak Fit window**:
The window for one segment: re-fit its fitted peaks, assign their formulas, and
commit the result with **Save**.
_Avoid_: popup, peak editor

**Formula** (Peak Fit window):
A fitted peak's saved formula assignment, as stored in the Peak List.
_Avoid_: old formula, original formula

**New formula**:
A fitted peak's uncommitted formula assignment in a Peak Fit window; it replaces
**Formula** for that peak on **Save**.
_Avoid_: edited formula, pending formula

**Theoretical ratio**:
The natural isotope abundance of an isotope relative to the origin formula,
shown in the isotope table.
_Avoid_: abundance

**Working set** (Peak Fit):
Every fitted peak a formula result window can match: the saved Peak List with
each open Peak Fit window's pending peaks substituted for its segment. It spans
all segments because a formula's isotope peaks usually sit in other segments.
_Avoid_: owner peaks, current segment
