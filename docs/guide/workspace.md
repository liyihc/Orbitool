# Workspace & Options

## Workspace

Almost all data lives in a workspace: an HDF5 file with the `.Orbitool`
extension. The **Workspace** menu has:

- **Load**, **Save**, **Save as**
- **Load config from workspace**, **Save config to workspace**

Workspaces carry their own format version, independent of the Orbitool release.
Loading a workspace written with an older format first asks you to save an
upgraded copy to a new file — your original is left untouched — and then opens
that copy. A workspace written with a newer format than your build supports
cannot be opened and tells you to update Orbitool.

### Saving large files

When processing large files, save the workspace to disk early to save memory:
**Workspace → Save as**. Until you click save, changes are written only to a
`*.orbt-temp` file; deleting it does not affect your original files.

## Options

**Settings** (the **Orbitool** menu) collects configuration that can be exported
with **Save config to workspace**:

- all checkbox, spin-box, text-box and radio-box states;
- formula settings — element minimum/maximum counts, charge, ppm;
- the ions used in the calibration stage;
- the mass list.

The **General** settings tab also holds:

- **use cpu cores** — how many CPU cores a task may use. Each core starts a
  separate parallel worker process, and each worker process needs its own
  memory, so lowering this value reduces a task's memory use. Lower it when
  Orbitool warns that the system is short of memory.
- the interface theme — **Follow system**, **Light** or **Dark**.

**Load config from workspace** imports configuration from another workspace
file. The config can also be saved as an `.Orbitool` workspace and reloaded —
loading it restores all related widgets.
