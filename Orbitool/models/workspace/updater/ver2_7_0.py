import h5py
import numpy as np

ROW_DATASETS = (
    "info/file_tab/spectrum_infos",
    "info/noise_tab/denoised_spectrum_infos",
    "info/calibration_tab/calibrated_spectrum_infos",
)


def _add_scan_num(f: h5py.File, path: str):
    if path not in f:
        return
    parent_path, name = path.rsplit("/", 1)
    parent = f[parent_path]
    dataset = parent[name]
    names = dataset.dtype.names or ()
    if "scan_num" in names:
        return
    dtype = np.dtype(
        [(column, dataset.dtype[column]) for column in names]
        + [("scan_num", np.dtype("int64"))])
    data = np.empty(len(dataset), dtype=dtype)
    for column in names:
        data[column] = dataset[column][()]
    data["scan_num"] = -1
    attrs = dict(dataset.attrs.items())
    del parent[name]
    new_dataset = parent.create_dataset(name, data=data)
    for key, value in attrs.items():
        new_dataset.attrs[key] = value


def update(f: h5py.File):
    """to 2.7.0: add `scan_num` (unknown = -1) to the spectrum-info rows."""
    for path in ROW_DATASETS:
        _add_scan_num(f, path)
