"""Spectra List Select export maps the selected row back to its spectrum.

When averaged windows are on, the table shows fewer rows than the underlying
spectrum collection: everything after the first scan of an average
(`average_index != 0`) is folded into the displayed row above it. A selected
table row is therefore an index into the displayed rows, and Select export
must translate it through `shown_indexes` before indexing the spectra.
"""
import csv
import importlib
from datetime import datetime, timedelta

import numpy as np
import pytest

from Orbitool import setting

from ...models.file import FileSpectrumInfo
from ...models.spectrum import Spectrum, SpectrumInfo
from ...models.workspace.calibration import CalibratedNoiseLOD
# debug_settings is an autouse fixture re-exported for pytest
from .migration_harness import MigrationEnv, debug_settings  # noqa: F401

spectra_list_module = importlib.import_module("Orbitool.UI.SpectraListUiPy")

BASE = datetime(2024, 1, 1, 12)


def _spectrum(minute, intensity):
    start = BASE + timedelta(minutes=minute)
    return Spectrum(
        mz=np.array([100.0, 101.0]),
        intensity=np.array([intensity, intensity + 0.5]),
        path="none:", start_time=start, end_time=start + timedelta(minutes=1))


def _info(minute, average_index=0):
    start = BASE + timedelta(minutes=minute)
    return FileSpectrumInfo(
        start_time=start, end_time=start + timedelta(minutes=1),
        path="none:", average_index=average_index)


@pytest.fixture
def env(request):
    state = MigrationEnv().build(
        request, extra_dialog_modules=(spectra_list_module,))
    state.reset()
    yield state


def test_select_exports_the_selected_shown_row(env, tmp_path, monkeypatch):
    window = env.window
    widget = window.spectraList
    data = window.manager.workspace.data
    data.raw_spectra.clear()
    for minute, intensity in enumerate((10.0, 20.0, 30.0)):
        data.raw_spectra.append(_spectrum(minute, intensity))
    file_tab = window.manager.workspace.info.file_tab
    file_tab.spectrum_infos.clear()
    # rows 0 and 2 start an average; row 1 is folded into row 0
    file_tab.spectrum_infos.extend([
        _info(0), _info(0, average_index=1), _info(2)])

    monkeypatch.setattr(
        spectra_list_module, "openfolder",
        lambda *a, **k: (True, str(tmp_path)))
    monkeypatch.setattr(
        spectra_list_module.os, "startfile", lambda *a, **k: None)

    widget.show_file_infos()
    assert list(widget.info.shown_indexes) == [0, 2]
    widget.ui.tableWidget.selectRow(1)
    widget.export("select")

    assert env.dialogs == []
    files = list(tmp_path.glob("*.csv"))
    assert len(files) == 1
    with open(files[0], newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["mz", "intensity"]
    assert [row[1] for row in rows[1:]] == ["30.0", "30.5"]


def test_noise_lod_export_writes_one_file_per_calibrated_spectrum(
        env, tmp_path, monkeypatch):
    window = env.window
    widget = window.spectraList
    workspace = window.manager.workspace
    workspace.data.calibrated_spectra.clear()
    workspace.data.calibrated_spectra.append(_spectrum(0, 10.0))
    workspace.data.calibrated_spectra.append(_spectrum(2, 20.0))
    workspace.info.calibration_tab.noise_lod = [
        CalibratedNoiseLOD(spectrum_index=0, formula="global", mass=float("nan"),
                           noise=1.0, LOD=2.0),
        CalibratedNoiseLOD(spectrum_index=1, formula="NO3-", mass=61.9884,
                           noise=0.3, LOD=0.6),
    ]
    monkeypatch.setattr(
        spectra_list_module, "openfolder",
        lambda *a, **k: (True, str(tmp_path)))
    monkeypatch.setattr(
        spectra_list_module.os, "startfile", lambda *a, **k: None)

    widget.exportNoiseLOD()

    assert env.dialogs == []
    files = sorted(tmp_path.glob("noise_results*.csv"))
    assert len(files) == 2
    with open(files[0], newline="") as f:
        first = list(csv.reader(f))
    assert first[0] == ["formula", "mass", "noise", "LOD"]
    assert len(first) == 2                       # just the global row
    assert first[1][0] == "global"
    assert first[1][1] == ""
    assert float(first[1][3]) == 2.0
    with open(files[1], newline="") as f:
        second = list(csv.reader(f))
    assert [row[0] for row in second[1:]] == ["NO3-"]
    assert float(second[1][1]) == 61.9884


def _set_file_infos(workspace, infos):
    workspace.info.file_tab.spectrum_infos.clear()
    workspace.info.file_tab.spectrum_infos.extend(infos)
    workspace.info.file_tab.use_spectrum_filters = {}
    workspace.info.file_tab.ui_state.states = {}


def _export_scan_settings(env, widget, tmp_path, monkeypatch, data):
    target = tmp_path / f"scan_settings_{data}.csv"
    monkeypatch.setattr(
        spectra_list_module, "savefile",
        lambda *a, **k: (True, str(target)))
    widget.ui.comboBox.setCurrentIndex(data)
    widget.exportScanSettings()
    assert env.dialogs == []
    with open(target, newline="") as f:
        return list(csv.reader(f))


def test_scan_settings_column_formats_and_hides_without_a_split(
        env, monkeypatch):
    window = env.window
    widget = window.spectraList
    workspace = window.manager.workspace
    long_filter = "FTMS + p ESI sid=1 full ms [50.0000-750.0000] " + "x" * 60
    infos = [
        FileSpectrumInfo(
            start_time=BASE, end_time=BASE + timedelta(minutes=1),
            path="Thermo:C:/data/a.raw", average_index=0, scan_num=3,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=1),
            end_time=BASE + timedelta(minutes=2),
            path="Thermo:C:/data/b.raw", average_index=0, scan_num=2,
            filter={"string": long_filter}, stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=2),
            end_time=BASE + timedelta(minutes=3),
            path="Thermo:C:/data/c.raw", average_index=0, scan_num=1,
            filter={"polarity": "negative"}, stats_filter={}),
    ]
    _set_file_infos(workspace, infos)

    widget.show_file_infos()

    table = widget.ui.tableWidget
    column = 2
    assert not table.isColumnHidden(column)
    assert table.horizontalHeaderItem(column).text() == "Scan settings"
    assert table.item(0, column).text() == (
        "polarity=negative + scan=FTMS Full ms")
    assert table.item(0, column).toolTip() == (
        "polarity=negative + scan=FTMS Full ms")
    text = table.item(1, column).text()
    assert text != long_filter and text.endswith("...")
    assert len(text) < len(long_filter)
    assert table.item(1, column).toolTip() == long_filter
    assert table.item(2, column).text() == "polarity=negative"

    # A row whose filter is only the base filter is not a split.
    _set_file_infos(workspace, [infos[2]])
    workspace.info.file_tab.use_spectrum_filters = {"polarity": "negative"}
    widget.show_file_infos()
    assert table.isColumnHidden(column)

    # A matching key shared with the base filter is shown alone when the
    # persisted checkbox state still identifies the split.
    shared = FileSpectrumInfo(
        start_time=BASE, end_time=BASE + timedelta(minutes=1),
        path="Thermo:C:/data/a.raw", average_index=0, scan_num=3,
        filter={"polarity": "negative", "scan": "FTMS Full ms"},
        stats_filter={})
    _set_file_infos(workspace, [shared])
    workspace.info.file_tab.use_spectrum_filters = {
        "polarity": "negative", "scan": "FTMS Full ms"}
    workspace.info.file_tab.ui_state.states = {
        "averageGroupBox": "checked", "polarityCheckBox": "checked"}
    widget.show_file_infos()
    assert not table.isColumnHidden(column)
    assert table.item(0, column).text() == "polarity=negative"

    # Average off ignores the persisted matching checkboxes.
    workspace.info.file_tab.ui_state.states = {
        "averageGroupBox": "unchecked", "polarityCheckBox": "checked"}
    widget.show_file_infos()
    assert table.isColumnHidden(column)


def test_scan_settings_export_lists_displayed_file_spectra(
        env, tmp_path, monkeypatch):
    window = env.window
    widget = window.spectraList
    workspace = window.manager.workspace
    full_filter = "FTMS + p ESI sid=1 full ms [50-750]"
    infos = [
        FileSpectrumInfo(
            start_time=BASE, end_time=BASE + timedelta(minutes=1),
            path="Thermo:C:/data/a.raw", average_index=0, scan_num=2,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE, end_time=BASE + timedelta(minutes=1),
            path="Thermo:C:/data/b.raw", average_index=1, scan_num=1,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=1),
            end_time=BASE + timedelta(minutes=2),
            path="Thermo:C:/data/c.raw", average_index=0, scan_num=4,
            filter={"string": full_filter}, stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=2),
            end_time=BASE + timedelta(minutes=3),
            path="Thermo:C:/data/d.raw", average_index=0, scan_num=-1,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
    ]
    _set_file_infos(workspace, infos)

    rows = _export_scan_settings(
        env, widget, tmp_path, monkeypatch, spectra_list_module.FILE_TAB)

    assert rows[0] == ["start_time", "end_time", "Scan settings",
                       "scan filter", "scan_num", "source files"]
    assert rows[1] == [
        setting.format_time(BASE),
        setting.format_time(BASE + timedelta(minutes=1)),
        "polarity=negative + scan=FTMS Full ms", "", "3",
        "Thermo:C:/data/a.raw; Thermo:C:/data/b.raw"]
    assert rows[2] == [
        setting.format_time(BASE + timedelta(minutes=1)),
        setting.format_time(BASE + timedelta(minutes=2)),
        full_filter, full_filter, "4", "Thermo:C:/data/c.raw"]
    assert rows[3][2] == "polarity=negative + scan=FTMS Full ms"
    assert rows[3][4] == ""
    assert rows[3][5] == "Thermo:C:/data/d.raw"


def test_scan_settings_export_on_calibrate_maps_dropped_rows_by_time(
        env, tmp_path, monkeypatch):
    window = env.window
    widget = window.spectraList
    workspace = window.manager.workspace
    infos = [
        FileSpectrumInfo(
            start_time=BASE, end_time=BASE + timedelta(minutes=1),
            path="Thermo:C:/data/a.raw", average_index=0, scan_num=2,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=1),
            end_time=BASE + timedelta(minutes=2),
            path="Thermo:C:/data/b.raw", average_index=0, scan_num=3,
            filter={"string": "FTMS + p ESI sid=2 full ms"},
            stats_filter={}),
        FileSpectrumInfo(
            start_time=BASE + timedelta(minutes=2),
            end_time=BASE + timedelta(minutes=3),
            path="Thermo:C:/data/c.raw", average_index=0, scan_num=4,
            filter={"polarity": "negative", "scan": "FTMS Full ms"},
            stats_filter={}),
    ]
    _set_file_infos(workspace, infos)
    calibrated = [
        SpectrumInfo(start_time=BASE, end_time=BASE + timedelta(minutes=1),
                     scan_num=7),
        # the middle file-tab row was dropped by calibration
        SpectrumInfo(start_time=BASE + timedelta(minutes=2),
                     end_time=BASE + timedelta(minutes=3), scan_num=-1),
    ]
    workspace.info.calibration_tab.calibrated_spectrum_infos.clear()
    workspace.info.calibration_tab.calibrated_spectrum_infos.extend(calibrated)

    widget.ui.comboBox.setCurrentIndex(spectra_list_module.CALIBRATE_TAB)
    widget.show_calibration_infos()
    table = widget.ui.tableWidget
    assert not table.isColumnHidden(2)
    assert table.item(0, 2).text() == (
        "polarity=negative + scan=FTMS Full ms")
    assert table.item(1, 2).text() == (
        "polarity=negative + scan=FTMS Full ms")

    rows = _export_scan_settings(
        env, widget, tmp_path, monkeypatch,
        spectra_list_module.CALIBRATE_TAB)
    assert len(rows) == 3
    assert rows[1][2] == "polarity=negative + scan=FTMS Full ms"
    assert rows[1][4] == "7"
    assert rows[1][5] == "Thermo:C:/data/a.raw"
    assert rows[2][2] == "polarity=negative + scan=FTMS Full ms"
    assert rows[2][4] == ""
    assert rows[2][5] == "Thermo:C:/data/c.raw"


def test_noise_lod_export_button_needs_calibrate_data(env):
    widget = env.window.spectraList
    button = widget.ui.exportNoiseLODPushButton
    combo = widget.ui.comboBox

    combo.setCurrentIndex(spectra_list_module.FILE_TAB)
    widget._update_export_noise_lod_enabled()
    assert not button.isEnabled()

    combo.setCurrentIndex(spectra_list_module.CALIBRATE_TAB)
    widget._update_export_noise_lod_enabled()
    assert not button.isEnabled()               # nothing recorded yet

    env.window.manager.workspace.info.calibration_tab.noise_lod = [
        CalibratedNoiseLOD(spectrum_index=0, formula="global", mass=float("nan"),
                           noise=1.0, LOD=2.0)]
    widget._update_export_noise_lod_enabled()
    assert button.isEnabled()
