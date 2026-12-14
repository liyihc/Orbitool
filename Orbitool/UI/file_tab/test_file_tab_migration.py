"""Executable coverage for the ticket-06 file_tab migration (legacy
generator tasks -> ui_task coroutines): real signal wiring, busy edges per
mode, the signature-forwarding paths (signals, the dropEvent virtual
method, direct calls), and the 3 old error-recovery registrations rewritten
as try/except + raise.

No RAW data is available in the test environment, so file dialogs are
answered through Orbitool.UI.utils.test.input, the period/detail dialogs
are stubbed where they would exec() a nested event loop, and drag & drop
goes through a stubbed DragHelper.
"""
import os
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from ..utils import test as uitest
from . import CustomPeriodUiPy, FileDetailUiPy
# debug_settings is an autouse fixture re-exported for pytest
from ..tests.migration_harness import MigrationEnv, debug_settings  # noqa: F401


@pytest.fixture(scope="module")
def env(request):
    state = MigrationEnv()
    state.build(request)
    window = state.window
    state.manager = window.manager
    state.filetab = window.fileTab
    state.helper = window.fileTab.filter_helper
    # isolate the file tab: file_tab_finish drives the spectra/noise tabs
    window.fileTab.callback.disconnect(window.file_tab_finish)
    window.fileTab.callback.connect(lambda: state.callback_hits.append(1))
    return state


@pytest.fixture(autouse=True)
def reset_state(env):
    env.reset()


def _install_refresh_spy(state, calls):
    """record showPaths/show_filter calls around the recovery under test"""
    filetab, helper = state.filetab, state.helper
    orig_paths, orig_filter = filetab.showPaths, helper.show_filter

    def spy_paths():
        calls.append("showPaths")
        state.timeline.append(("showPaths",))
        orig_paths()

    def spy_filter():
        calls.append("show_filter")
        state.timeline.append(("show_filter",))
        orig_filter()

    filetab.showPaths = spy_paths
    helper.show_filter = spy_filter


def _remove_refresh_spy(state):
    del state.filetab.showPaths
    del state.helper.show_filter


def _stub_failing_import(monkeypatch, recorded, error=None):
    """Reject `bad*` files with `error`; the report is captured, not shown."""
    from Orbitool.models.file.file import PathList
    from Orbitool.utils.readers import NoMassSpectrometerError
    from . import FileUiPy as FileUiPy_module

    monkeypatch.setattr(
        FileUiPy_module, "showInfo",
        lambda content, cap=None: recorded.append((content, cap)))
    if error is None:
        error = NoMassSpectrometerError("no MS instrument data")

    def fake_add(self, filepath):
        if os.path.basename(filepath).lower().startswith("bad"):
            raise error
        return None, []

    monkeypatch.setattr(PathList, "addThermoFile", fake_add)


def test_startup_clean_and_bindings_cached(env):
    assert env.startup_dialogs == []
    assert not env.manager.busy
    # ui_task binding cache: stable identity while the host lives,
    # for a QObject host and for the non-QObject helper alike
    assert env.filetab.addThermoFile is env.filetab.addThermoFile
    assert env.helper.refresh_filter is env.helper.refresh_filter


def test_addThermoFile_success(env):
    # real clicked signal, dialog answered with an empty file list
    uitest.input([])
    env.filetab.ui.addFilePushButton.click()

    assert env.dialogs == []
    assert env.busy == [True, False]      # default: +1 then -1
    assert "read files" in env.msgs       # worker progress message
    assert not env.manager.busy


def test_addFolder_success(env, tmp_path):
    uitest.input((True, str(tmp_path)))   # empty folder -> worker reads nothing
    env.filetab.ui.addFolderPushButton.click()

    assert env.dialogs == []
    assert env.busy == [True, False]
    assert not env.manager.busy


def test_addThermoFile_skips_unreadable_and_reports(env, monkeypatch):
    # A .RAW with no MS instrument must not sink the whole import: the reader
    # raises NoMassSpectrometerError, the file is skipped, and the batch reports
    # it once instead of aborting.
    recorded = []
    _stub_failing_import(monkeypatch, recorded)

    uitest.input(["good.raw", "bad.raw"])
    env.filetab.ui.addFilePushButton.click()

    assert env.dialogs == []  # no framework error dialog
    assert len(recorded) == 1
    content, cap = recorded[0]
    assert "bad.raw" in content and "good.raw" not in content
    assert cap == "Skipped .RAW files"
    assert not env.manager.busy


def test_addThermoFile_aborts_on_unexpected_error(env, monkeypatch):
    # A defect of ours stops the import; it is not one more skipped file.
    recorded = []
    _stub_failing_import(monkeypatch, recorded, RuntimeError("boom"))

    uitest.input(["good.raw", "bad.raw"])
    env.filetab.ui.addFilePushButton.click()

    assert recorded == []
    assert env.dialogs == [("boom",)]
    assert not env.manager.busy


def test_importRawFiles_reraises_unexpected_errors(env, monkeypatch):
    # A MemoryError says the batch is in trouble, so it must not become a skip.
    recorded = []
    _stub_failing_import(monkeypatch, recorded, MemoryError())

    with pytest.raises(MemoryError):
        env.filetab._importRawFiles(["good.raw", "bad.raw"])
    assert recorded == []


def test_addFolder_skips_unreadable_and_reports(env, monkeypatch, tmp_path):
    recorded = []
    _stub_failing_import(monkeypatch, recorded)

    (tmp_path / "good.RAW").write_text("x")
    (tmp_path / "bad.RAW").write_text("x")
    uitest.input((True, str(tmp_path)))
    env.filetab.ui.addFolderPushButton.click()

    assert env.dialogs == []
    assert len(recorded) == 1
    content, cap = recorded[0]
    assert "bad.RAW" in content and "good.RAW" not in content
    assert cap == "Skipped .RAW files"
    assert not env.manager.busy


def test_addFolder_skips_crossed_time_and_reports(env, monkeypatch, tmp_path):
    # A model verdict on one file, skipped like a reader failure.
    from Orbitool.models.file import CrossedScanTimeError

    recorded = []
    _stub_failing_import(
        monkeypatch, recorded,
        CrossedScanTimeError(
            'file "bad.RAW" and "other.RAW" have crossed scan time'))

    (tmp_path / "good.RAW").write_text("x")
    (tmp_path / "bad.RAW").write_text("x")
    uitest.input((True, str(tmp_path)))
    env.filetab.ui.addFolderPushButton.click()

    assert env.dialogs == []
    assert len(recorded) == 1
    content, cap = recorded[0]
    assert "bad.RAW" in content and "crossed scan time" in content
    assert cap == "Skipped .RAW files"
    assert not env.manager.busy


def test_tableDropEvent_skips_unreadable_and_reports(env, monkeypatch, tmp_path):
    recorded = []
    _stub_failing_import(monkeypatch, recorded)

    dragged = [tmp_path / "good.raw", tmp_path / "bad.raw"]

    class _FakeDragHelper:
        def yield_file(self, data):
            return iter(dragged)

    class _FakeEvent:
        def mimeData(self):
            return None

    monkeypatch.setattr(env.filetab, "drag_helper", _FakeDragHelper())
    env.filetab.tableDropEvent(_FakeEvent())

    assert env.dialogs == []
    assert len(recorded) == 1
    content, cap = recorded[0]
    assert "bad.raw" in content and "good.raw" not in content
    assert cap == "Skipped .RAW files"
    assert not env.manager.busy


def test_addThermoFile_error_recovers_before_dialog(env):
    # replaces the old recovery handler on addThermoFile: refresh the table,
    # then re-raise so the framework logs, dialogs once, and releases the
    # count. The queued answer makes the worker fail before any ThermoFile
    # is built, so this exercises the handler and nothing else -- a
    # half-built ThermoFile is harmless now that __del__ only calls the
    # never-raising File.close()
    calls = []
    _install_refresh_spy(env, calls)
    try:
        uitest.input(5)  # openfiles answer -> `for f in files` raises in the worker
        env.filetab.ui.addFilePushButton.click()

        assert calls == ["showPaths"]  # the old handler refreshed only the table
        assert [entry[0] for entry in env.timeline] == ["showPaths", "dialog"]
        assert env.dialogs == [("'int' object is not iterable",)]  # str(e), once
        assert not env.manager.busy
    finally:
        _remove_refresh_spy(env)


def test_addFolder_error_recovers_before_dialog(env, tmp_path):
    # replaces the old recovery handler on addFolder: refresh table + filter
    # table, then re-raise; FolderTraveler asserts the folder exists,
    # inside the worker
    calls = []
    _install_refresh_spy(env, calls)
    try:
        uitest.input((True, str(tmp_path / "no-such-dir")))
        env.filetab.ui.addFolderPushButton.click()

        assert calls == ["showPaths", "show_filter"]
        assert [entry[0] for entry in env.timeline] == [
            "showPaths", "show_filter", "dialog"]
        assert len(env.dialogs) == 1  # bare AssertionError: str(e) == ""
        assert not env.manager.busy
    finally:
        _remove_refresh_spy(env)


def test_removePath_error_recovers_before_dialog(env):
    # replaces the old recovery handler on removePath; a stub path makes
    # the worker raise without needing RAW data
    class _BoomPath:
        startDatetime = datetime(2026, 1, 1)
        endDatetime = datetime(2026, 1, 1, 1)
        scanNum = 1
        path = "boom"

        def get_show_name(self):
            return "boom"

        def getFileHandler(self):
            raise ValueError("boom handler")

    filetab = env.filetab
    paths = filetab.pathlist.paths
    boom = _BoomPath()
    paths.append(boom)
    try:
        filetab.showPaths()  # one table row for the stub
        filetab.ui.tableWidget.selectRow(0)
        env.reset()
        calls = []
        _install_refresh_spy(env, calls)
        try:
            filetab.ui.removeFilePushButton.click()

            assert calls == ["showPaths", "show_filter"]
            assert [entry[0] for entry in env.timeline] == [
                "showPaths", "show_filter", "dialog"]
            assert env.dialogs == [("boom handler",)]  # str(e), once
            assert not env.manager.busy
        finally:
            _remove_refresh_spy(env)
    finally:
        if boom in paths:
            paths.remove(boom)
        filetab.showPaths()


def test_removePath_and_adjust_time_slots(env):
    # empty selection on both: default tasks still take and release busy
    env.filetab.ui.removeFilePushButton.click()
    assert env.dialogs == []
    assert env.busy == [True, False]
    assert "processing" in env.msgs  # msgless background uses the default message

    env.reset()
    env.filetab.ui.timeAdjustPushButton.click()
    assert env.dialogs == []
    assert env.busy == [True, False]
    assert not env.manager.busy


def test_process_slots(env):
    # nothing selected -> early return, callback never fires
    env.filetab.ui.selectedPushButton.click()
    assert env.callback_hits == []
    assert env.dialogs == []

    env.reset()
    # an empty pathlist only survives the non-averaging branch (the averaging
    # one has a pre-existing IndexError on empty input, identical pre/post
    # migration); the checkable group box disables its children while
    # unchecked, so restore it afterwards
    env.filetab.ui.averageGroupBox.setChecked(False)
    try:
        env.filetab.ui.allPushButton.click()
    finally:
        env.filetab.ui.averageGroupBox.setChecked(True)

    assert env.callback_hits == [1]
    assert env.dialogs == []
    assert env.busy == [True, False]
    assert not env.manager.busy


def test_build_stores_the_matching_checkbox_state(env, monkeypatch):
    ui = env.filetab.ui
    ui.averageGroupBox.setChecked(True)
    ui.wholeScanFilterCheckBox.setChecked(False)
    ui.polarityCheckBox.setChecked(True)
    try:
        monkeypatch.setattr(
            env.filetab, "_process_paths",
            lambda paths: (lambda: ([], 0)))
        env.filetab.processAll()
        assert env.callback_hits == [1]
        states = env.filetab.info.ui_state.states
        assert states.get("averageGroupBox") == "checked"
        assert states.get("polarityCheckBox") == "checked"
    finally:
        ui.polarityCheckBox.setChecked(False)
        ui.averageGroupBox.setChecked(True)


def test_preview_survives_an_invalid_time_range(env):
    ui = env.filetab.ui
    paths = env.filetab.pathlist.paths
    boom = SimpleNamespace(path="boom", getFileHandler=lambda: (_ for _ in ()).throw(
        AssertionError("the preview must not read files for an empty time range")))
    old_start = ui.startDateTimeEdit.dateTime().toPython()
    old_end = ui.endDateTimeEdit.dateTime().toPython()
    paths.append(boom)
    for widget in (ui.startDateTimeEdit, ui.endDateTimeEdit):
        widget.blockSignals(True)
    try:
        ui.startDateTimeEdit.setDateTime(datetime(2026, 1, 2))
        ui.endDateTimeEdit.setDateTime(datetime(2026, 1, 1))
        env.reset()
        env.filetab.refresh_matching_preview()
        assert env.dialogs == []
    finally:
        for widget, value in ((ui.startDateTimeEdit, old_start),
                              (ui.endDateTimeEdit, old_end)):
            widget.setDateTime(value)
            widget.blockSignals(False)
        if boom in paths:
            paths.remove(boom)


def test_default_refused_while_busy(env):
    stats = env.filetab.info.getCastedScanstatsFilters()
    before = str(stats)
    env.manager.set_busy(True)  # disables the tab widget -> call the slot directly
    try:
        env.helper.add_filter()
    finally:
        env.manager.set_busy(False)

    assert env.dialogs == [("Wait for process", 'busy')]
    assert str(stats) == before  # refused before running
    assert not env.manager.busy


def test_showFileDetail_forwards_item_from_signal(env, monkeypatch):
    recorded = []

    class _StubDetail:
        def __init__(self, manager, row):
            recorded.append(row)

        def exec(self):
            return 1

    monkeypatch.setattr(FileDetailUiPy, "Dialog", _StubDetail)

    table = env.filetab.ui.tableWidget
    table.setRowCount(1)
    item = QtWidgets.QTableWidgetItem("fake")
    table.setItem(0, 0, item)
    try:
        table.itemDoubleClicked.emit(item)
    finally:
        table.setRowCount(0)

    assert recorded == [0]  # formerly needed the manual args switch; forwarded by signature now
    assert env.dialogs == []
    assert env.busy == [True, False]


def test_tableDropEvent_forwards_event_and_runs_worker(env, monkeypatch, tmp_path):
    (tmp_path / "notes.txt").write_text("not raw")
    dragged = [tmp_path, tmp_path / "notes.txt"]  # dir -> traveler, txt -> skipped

    class _FakeDragHelper:
        def yield_file(self, data):
            return iter(dragged)

    class _FakeMime:
        pass

    class _FakeEvent:
        def mimeData(self):
            return _FakeMime()

    monkeypatch.setattr(env.filetab, "drag_helper", _FakeDragHelper())
    env.filetab.tableDropEvent(_FakeEvent())

    assert env.dialogs == []
    assert env.busy == [True, False]
    assert not env.manager.busy


def test_filter_helper_tasks_and_focus_out(env):
    info = env.filetab.info
    helper = env.helper
    # deterministic seed: known-empty filter state
    info.getCastedUsedSpectrumFilters().clear()
    info.getCastedScanstatsFilters().clear()

    env.filetab.ui.refreshFilterPushButton.click()
    assert env.dialogs == []
    assert env.busy == [True, False]  # refresh_filter is default mode

    env.reset()
    env.filetab.ui.addFilterToolButton.click()  # file_filter empty -> stats row
    row0 = [helper.table.item(0, c).text() for c in range(3)]
    assert row0[0] == "TIC"
    assert env.busy == [True, False]

    env.reset()
    env.filetab.ui.delFilterToolButton.click()  # empty selection -> rebuild only
    assert env.dialogs == []
    env.filetab.ui.addFilterToolButton.click()  # same TIC key overwritten

    # edit_filter (light) through the real itemDoubleClicked signal, col 1
    env.reset()
    helper.table.itemDoubleClicked.emit(helper.table.item(0, 1))
    assert isinstance(helper.current_filter_widget, QtWidgets.QComboBox)
    assert env.busy == []  # light: never touches busy

    # direct no-arg call while current_edit_filter_pos is set
    helper.text_changed()
    assert env.dialogs == []
    assert env.busy == []

    # re-emit: pos was reset, so the pair is re-read fresh from the table
    helper.table.itemDoubleClicked.emit(helper.table.item(0, 1))
    assert isinstance(helper.current_filter_widget, QtWidgets.QComboBox)

    # real currentTextChanged signal: str argument truncated to 0-param slot
    helper.current_filter_widget.setCurrentText("<=")
    scanstats = info.getCastedScanstatsFilters()
    assert "TIC" in scanstats and "<=" in scanstats["TIC"]
    assert env.dialogs == []
    assert env.busy == []

    # col 2 -> QDoubleSpinBox with focusOutEvent monkeypatched to text_changed
    helper.table.itemDoubleClicked.emit(helper.table.item(0, 2))
    spin = helper.current_filter_widget
    assert isinstance(spin, QtWidgets.QDoubleSpinBox)
    assert env.busy == []

    # invoke focusOutEvent for real: the QFocusEvent argument must truncate
    # to the 0-param slot, and the widget value change must be applied
    spin.setValue(6000)
    spin.focusOutEvent(QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut))
    assert info.getCastedScanstatsFilters()["TIC"]["<="] == 6000.0
    assert env.dialogs == []
    assert env.busy == []


def test_edit_period_default_task_holds_busy(env, monkeypatch):
    # the period button lives inside this checkable group box
    env.filetab.ui.averageGroupBox.setChecked(True)
    captured = {}

    class _StubDialog:
        def __init__(self, manager, start, end, num_interval, time_interval):
            captured["args"] = (start, end, num_interval, time_interval)

        def init_periods(self, *args):
            pass

        def show_periods(self):
            pass

        def exec(self):
            captured["busy"] = env.manager.busy
            return 1

    monkeypatch.setattr(CustomPeriodUiPy, "Dialog", _StubDialog)
    env.filetab.ui.periodToolButton.click()

    assert "args" in captured  # slot ran through its real signal
    assert captured["busy"] is True  # default mode holds busy through exec()
    assert env.busy == [True, False]
    assert env.dialogs == []


def test_custom_period_dialog_tasks(env, tmp_path):
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 2)
    dialog = CustomPeriodUiPy.Dialog(env.manager, start, end, 5, "2h5m")
    try:
        dialog.init_periods(start, end, "2h5m")
        dialog.show_periods()  # -> plot_periods (light; no paths -> early return)
        assert env.dialogs == []

        dialog.ui.generateNumPeriodPushButton.click()  # no paths -> early return
        assert env.dialogs == []
        assert env.busy == []

        dialog.ui.generateTimePeriodPushButton.click()
        assert len(dialog.periods) > 0
        assert env.dialogs == []
        assert env.busy == []

        dialog.ui.plotHideLabelCheckBox.setChecked(True)  # toggled -> plot_periods
        assert env.dialogs == []
        assert env.busy == []

        # modify start points: positive delta on contiguous generated periods
        dialog.ui.modifyLineEdit.setText("5m")
        dialog.ui.modifyStartPointsPushButton.click()
        assert env.dialogs == []
        assert env.busy == []

        # regenerate contiguous, then modify end points with a negative delta
        dialog.ui.generateTimePeriodPushButton.click()
        dialog.ui.modifyLineEdit.setText("-5m7s")
        dialog.ui.modifyEndPointsPushButton.click()
        assert env.dialogs == []
        assert env.busy == []

        # light error fallback: one dialog, busy never touched, state intact
        env.reset()
        dialog.ui.generateTimePeriodPushButton.click()
        n_periods = len(dialog.periods)
        dialog.ui.modifyLineEdit.setText("bogus")
        dialog.ui.modifyStartPointsPushButton.click()
        assert len(env.dialogs) == 1
        assert env.busy == []
        assert len(dialog.periods) == n_periods
        dialog.ui.modifyLineEdit.setText("5m")

        # export -> csv
        env.reset()
        csv_path = tmp_path / "periods.csv"
        uitest.input((True, str(csv_path)))
        dialog.ui.exportPushButton.click()
        assert csv_path.exists() and csv_path.stat().st_size > 0
        assert env.dialogs == []
        assert env.busy == []

        # import round trip
        env.reset()
        dialog.ui.generateTimePeriodPushButton.click()
        n_gen = len(dialog.periods)
        uitest.input((True, str(csv_path)))
        dialog.ui.importPushButton.click()
        assert len(dialog.periods) == n_gen
        assert env.dialogs == []
        assert env.busy == []
    finally:
        dialog.close()
