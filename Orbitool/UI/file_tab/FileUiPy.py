import os
from functools import partial
from typing import DefaultDict, Dict, Iterable, List, Optional, Tuple, Union, cast

from PySide6 import QtCore, QtGui, QtWidgets

from Orbitool import logger, utils
from Orbitool.models.file import (FileSpectrumInfo, Path, PathList,
                                  preview_matching_settings)
from Orbitool.UI.utils.utils import TableUtils
from Orbitool.utils.readers import SkippedRawFileError

from .. import utils as UiUtils
from ..manager import Manager, Thread, ui_task, background, progress
from ..utils import DragHelper, set_header_sizes, showInfo
from . import FileUi
from .table_filter_helper import TableFilterHelper
from .utils import str2timedelta

TAG = "FileUiPy"


def _reason(e: BaseException) -> str:
    """One line for the dialog; the log keeps the traceback."""
    reason = " ".join(str(e).split())
    return reason or type(e).__name__


class Widget(QtWidgets.QWidget):
    callback = QtCore.Signal()

    def __init__(self, manager: Manager, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.manager: Manager = manager
        self.ui = FileUi.Ui_Form()
        self.drag_helper = DragHelper(("file",))
        self.setupUi()

        manager.init_or_restored.connect(self.init_or_restore)
        manager.save.connect(self.updateState)

    def setupUi(self):
        self.ui.setupUi(self)

        ui = self.ui

        ui.tableWidget.itemDoubleClicked.connect(self.showFileDetail)
        ui.tableWidget.dragEnterEvent = self.tableDragEnterEvent
        ui.tableWidget.dragMoveEvent = self.tableDragMoveEvent
        ui.tableWidget.dropEvent = self.tableDropEvent

        ui.addFilePushButton.clicked.connect(self.addThermoFile)
        ui.addFolderPushButton.clicked.connect(self.addFolder)
        ui.removeFilePushButton.clicked.connect(self.removePath)

        ui.timeAdjustPushButton.clicked.connect(self.adjust_time)

        ui.periodToolButton.clicked.connect(self.edit_period)

        self.filter_helper = TableFilterHelper(self.manager, self.ui.filterTableWidget)
        ui.refreshFilterPushButton.clicked.connect(self.filter_helper.refresh_filter)
        ui.addFilterToolButton.clicked.connect(self.filter_helper.add_filter)
        ui.delFilterToolButton.clicked.connect(self.filter_helper.del_filter)

        ui.selectedPushButton.clicked.connect(self.processSelected)
        ui.allPushButton.clicked.connect(self.processAll)

        ui.averageGroupBox.toggled.connect(self._sync_matching_setting_controls)
        ui.wholeScanFilterCheckBox.toggled.connect(self._sync_matching_setting_controls)
        for widget_signal in (
                ui.nSpectraRadioButton.toggled,
                ui.nMinutesRadioButton.toggled,
                ui.periodRadioButton.toggled,
                ui.nSpectraSpinBox.valueChanged,
                ui.nMinutesLineEdit.editingFinished,
                ui.startDateTimeEdit.dateTimeChanged,
                ui.endDateTimeEdit.dateTimeChanged):
            widget_signal.connect(self.refresh_matching_preview)

    def _sync_matching_setting_controls(self, *args):
        ui = self.ui
        enabled = ui.averageGroupBox.isChecked()
        ui.averageSeparatelyGroupBox.setEnabled(enabled)
        whole_checked = ui.wholeScanFilterCheckBox.isChecked()
        for checkbox in (ui.polarityCheckBox, ui.massCheckBox,
                         ui.CiDCheckBox, ui.scanModeCheckBox):
            checkbox.setEnabled(enabled and not whole_checked)

    def _selected_matching_settings(self) -> Tuple[str, ...]:
        ui = self.ui
        if not ui.averageGroupBox.isChecked():
            return ()
        if ui.wholeScanFilterCheckBox.isChecked():
            return ("string",)
        selected = []
        for checkbox, key in (
                (ui.polarityCheckBox, "polarity"),
                (ui.massCheckBox, "mass"),
                (ui.CiDCheckBox, "CiD"),
                (ui.scanModeCheckBox, "scan")):
            if checkbox.isChecked():
                selected.append(key)
        return tuple(selected)

    def _show_matching_preview(self, rows):
        table = self.ui.scanSettingsPreviewTableWidget
        table.clearContents()
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            settings = row.settings
            full = str(settings.get("string") or "")
            values = [
                full,
                str(settings.get("polarity") or ""),
                str(settings.get("mass") or ""),
                str(settings.get("CiD") or ""),
                str(settings.get("scan") or ""),
                str(row.scan_num),
            ]
            for column, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                if column == 0:
                    item.setToolTip(full)
                table.setItem(row_index, column, item)
        table.resizeColumnsToContents()

    @ui_task(mode="light")
    async def refresh_matching_preview(self, *args):
        ui = self.ui
        # Always classify by the whole scan filter string, independent of the
        # Average separately by checkboxes: this table shows what settings are
        # present in the current time range before any Spectrum filters apply.
        matching = ("string", "polarity", "mass", "CiD", "scan")
        paths = list(self.pathlist.paths)
        if not paths:
            self._show_matching_preview([])
            return
        filters = {}
        stats_filters = {}
        time_range = (ui.startDateTimeEdit.dateTime().toPython(),
                      ui.endDateTimeEdit.dateTime().toPython())
        if time_range[0] >= time_range[1]:
            self._show_matching_preview([])
            return
        kwargs = {}
        if ui.nSpectraRadioButton.isChecked():
            mode = "count"
            kwargs["N"] = ui.nSpectraSpinBox.value()
            if kwargs["N"] <= 0:
                self._show_matching_preview([])
                return
        elif ui.nMinutesRadioButton.isChecked():
            mode = "time"
            try:
                interval = str2timedelta(ui.nMinutesLineEdit.text())
            except Exception:
                self._show_matching_preview([])
                return
            if interval.total_seconds() <= 0:
                self._show_matching_preview([])
                return
            kwargs["interval"] = interval
        elif ui.periodRadioButton.isChecked():
            mode = "time"
            kwargs["periods"] = [period.model_copy()
                                 for period in self.info.periods]
            if not kwargs["periods"]:
                self._show_matching_preview([])
                return
        else:
            self._show_matching_preview([])
            return
        rows = await background(
            lambda: preview_matching_settings(
                paths, filters, stats_filters, matching, mode=mode,
                time_range=time_range, **kwargs),
            "preview matching settings")
        self._show_matching_preview(rows)

    @property
    def info(self):
        return self.manager.workspace.info.file_tab

    @property
    def pathlist(self) -> PathList:
        return self.info.pathlist

    def init_or_restore(self):
        self.showPaths()
        self.info.ui_state.restore_state(self.ui)
        self._sync_matching_setting_controls()
        self.filter_helper.show_filter()
        self.refresh_matching_preview()

    def updateState(self):
        ui = self.ui
        self.info.ui_state.store_state(ui)

    def _refresh_paths(self, *, refresh_filters: bool = True):
        """Repaint the path table (and, unless a bare table refresh is
        wanted, the filter table). Shared by the task success tails and
        their recovery handlers."""
        self.showPaths()
        if refresh_filters:
            self.filter_helper.show_filter()
        self.refresh_matching_preview()

    def _importRawFiles(self, filepaths: Iterable[str]) -> List[Tuple[str, str]]:
        """Import file by file, skipping only `SkippedRawFileError`."""
        pathlist = self.pathlist
        info = self.info
        skipped: List[Tuple[str, str]] = []
        for filepath in filepaths:
            try:
                _, filters = pathlist.addThermoFile(filepath)
            except SkippedRawFileError as e:
                skipped.append((filepath, _reason(e)))
                logger.w(TAG,
                         f"_importRawFiles() skipped={filepath} "
                         f"reason={_reason(e)}",
                         exc_info=e)
                continue
            for f in filters:
                info.add_filter(f)
        pathlist.sort()
        self.filter_helper.refresh_filter_polarity()
        return skipped

    def _reportSkippedFiles(self, skipped: List[Tuple[str, str]]):
        """Show one dialog for the files an import left out, if any."""
        if not skipped:
            return
        lines = "\n".join(f"- {os.path.basename(filepath)}: {reason}"
                          for filepath, reason in skipped)
        showInfo("These .RAW files were left out of the import:\n\n" + lines,
                 "Skipped .RAW files")

    @ui_task
    async def edit_period(self):
        from .CustomPeriodUiPy import Dialog
        ui = self.ui
        start_time = ui.startDateTimeEdit.dateTime().toPython()
        end_time = ui.endDateTimeEdit.dateTime().toPython()
        time_interval = ui.nMinutesLineEdit.text()
        dialog = Dialog(
            self.manager, start_time, end_time,
            ui.nSpectraSpinBox.value(), time_interval)
        dialog.init_periods(start_time, end_time, time_interval)
        dialog.show_periods()
        dialog.exec()
        self.refresh_matching_preview()

    @ui_task
    async def addThermoFile(self):
        try:
            files = UiUtils.openfiles(
                "Select one or more files", "RAW files(*.RAW)")

            skipped = await background(
                lambda: self._importRawFiles(files), "read files")

            self._refresh_paths()
            self._reportSkippedFiles(skipped)
        except Exception:
            self._refresh_paths(refresh_filters=False)
            raise

    @ui_task
    async def addFolder(self):
        try:
            ret, folder = UiUtils.openfolder("Select one folder")
            if not ret:
                return
            recurrent = self.ui.recursionCheckBox.isChecked()

            def func():
                return self._importRawFiles(progress.tqdm(
                    utils.files.FolderTraveler(
                        folder, ext=".RAW", recurrent=recurrent)))

            skipped = await background(func, "read folders")

            self._refresh_paths()
            self._reportSkippedFiles(skipped)
        except Exception:
            self._refresh_paths()
            raise

    @ui_task
    async def showFileDetail(self, item: QtWidgets.QTableWidgetItem):
        from .FileDetailUiPy import Dialog
        Dialog(self.manager, item.row()).exec()

    def tableDragEnterEvent(self, event: QtGui.QDragEnterEvent):
        if self.drag_helper.accept(event.mimeData()):
            event.setDropAction(QtCore.Qt.DropAction.LinkAction)
            event.accept()

    def tableDragMoveEvent(self, event: QtGui.QDragMoveEvent):
        event.accept()

    @ui_task
    async def tableDropEvent(self, event: QtGui.QDropEvent):
        data = event.mimeData()
        paths = list(self.drag_helper.yield_file(data))
        recurrent = self.ui.recursionCheckBox.isChecked()

        def rawFiles():
            for p in paths:
                if p.is_dir():
                    yield from progress.tqdm(utils.files.FolderTraveler(
                        str(p), ext=".RAW", recurrent=recurrent))
                elif p.suffix.lower() == ".raw":
                    yield str(p)

        skipped = await background(
            lambda: self._importRawFiles(rawFiles()), "read files")

        self._refresh_paths()
        self._reportSkippedFiles(skipped)

    @ui_task
    async def removePath(self):
        try:
            indexes = TableUtils.getSelectedRow(self.ui.tableWidget)
            paths = self.pathlist.rmPath(indexes)
            info = self.info

            def func():
                for path in paths:
                    for f in path.getFileHandler().getUniqueFilters():
                        info.rm_filter(f)
            await background(func)

            self._refresh_paths()
        except Exception:
            self._refresh_paths()
            raise

    def _set_time_range(self, start, end):
        ui = self.ui
        widgets = (ui.startDateTimeEdit, ui.endDateTimeEdit)
        blocked = [widget.blockSignals(True) for widget in widgets]
        try:
            ui.startDateTimeEdit.setDateTime(start)
            ui.endDateTimeEdit.setDateTime(end)
        finally:
            for widget, previous in zip(widgets, blocked):
                widget.blockSignals(previous)

    def showPaths(self):
        ui = self.ui
        table = ui.tableWidget
        pathlist = self.pathlist
        table.setRowCount(0)
        table.setRowCount(len(pathlist))

        for i, f in enumerate(pathlist):
            v = [f.get_show_name(), f.startDatetime.replace(microsecond=0),
                 f.endDatetime.replace(microsecond=0), f.scanNum, f.path]
            for j, vv in enumerate(v):
                table.setItem(i, j, QtWidgets.QTableWidgetItem(str(vv)))
        table.resizeColumnsToContents()
        table.setColumnWidth(0, 150)

        if ui.autoTimeCheckBox.isChecked():
            time_start, time_end = pathlist.timeRange
            if time_start is None:
                return
            self._set_time_range(time_start, time_end)

    @ui_task
    async def adjust_time(self):
        ui = self.ui
        slt = TableUtils.getSelectedRow(ui.tableWidget)
        paths = self.pathlist.subList(slt)
        start, end = paths.timeRange
        if start is None:
            return
        self._set_time_range(start, end)
        self.refresh_matching_preview()


    @ui_task
    async def processSelected(self):
        indexes = TableUtils.getSelectedRow(self.ui.tableWidget)
        if len(indexes) == 0:
            return None

        await self._show_spectra(self.pathlist.subList(indexes).paths,
                                 "get infomations from selected spectra",
                                 "selected file(s)")

    @ui_task
    async def processAll(self):
        await self._show_spectra(self.pathlist.paths,
                                 "get infomations from spectra", "all file(s)")

    async def _show_spectra(self, paths: List[Path], msg: str, source: str):
        infos, skipped = await background(self._process_paths(paths), msg)
        self.info.spectrum_infos = infos
        self.updateState()
        self._report_empty_windows(skipped, source)
        self.callback.emit()

    def _report_empty_windows(self, skipped: int, source: str):
        """Say how many rows the filters left without data. Silent when none were
        dropped: an empty message on every build would be noise."""
        if not skipped:
            return
        logger.i(TAG, f"_report_empty_windows() source={source} skipped={skipped}")
        self.manager.msg.emit(
            f"{skipped} empty window(s) skipped: no scan passes the filters")

    def _process_paths(self, paths: List[Path]):
        ui = self.ui
        time_range = (ui.startDateTimeEdit.dateTime().toPython(),
                      ui.endDateTimeEdit.dateTime().toPython())

        # ppm tooltip: see File.ui (rtolLabel)
        self.info.rtol = ui.rtolDoubleSpinBox.value() * 1e-6

        filters = self.info.getCastedUsedSpectrumFilters()
        stats_filters = self.info.getCastedScanstatsFilters()
        matching = self._selected_matching_settings()
        if ui.averageGroupBox.isChecked():
            if ui.nSpectraRadioButton.isChecked():
                num = ui.nSpectraSpinBox.value()
                func = partial(FileSpectrumInfo.infosFromNumInterval,
                               paths, num, filters, stats_filters, time_range,
                               matching)
            elif ui.nMinutesRadioButton.isChecked():
                interval = str2timedelta(ui.nMinutesLineEdit.text())
                func = partial(FileSpectrumInfo.infosFromTimeInterval,
                               paths, interval, filters, stats_filters, time_range,
                               matching)
            elif ui.periodRadioButton.isChecked():
                func = partial(FileSpectrumInfo.infosFromPeriods,
                               paths, filters, stats_filters,
                               self.info.periods, matching)
        else:
            func = partial(FileSpectrumInfo.infosFromPath_withoutAveraging,
                           paths, filters, stats_filters, time_range)

        return func
