import csv
import os
from datetime import datetime
from pathlib import Path
from typing import List, Literal, Optional, Union

from PySide6 import QtCore, QtWidgets

from Orbitool.models.file import FileSpectrumInfo, scan_settings_text

from .. import setting
from . import SpectraListUi, utils
from .manager import Manager, ui_task, background, progress
from .utils import (TableUtils, get_tablewidget_selected_row, openfolder,
                    savefile, set_header_sizes, showInfo,
                    unique_export_subfolder, write_noise_lod_csv)

FILE_TAB = 0
CALIBRATE_TAB = 1
SCAN_SETTINGS_COLUMN = 2
SCAN_SETTINGS_MAX_CHARS = 60
SCAN_SETTINGS_MATCHING_CHECKBOXES = {
    "wholeScanFilterCheckBox": "string",
    "polarityCheckBox": "polarity",
    "massCheckBox": "mass",
    "CiDCheckBox": "CiD",
    "scanModeCheckBox": "scan",
}


def _sum_scan_num(values) -> int:
    values = list(values)
    if not values or any(value < 0 for value in values):
        return -1
    return sum(values)


def _truncate_scan_settings(text: str) -> str:
    if len(text) <= SCAN_SETTINGS_MAX_CHARS:
        return text
    return text[:SCAN_SETTINGS_MAX_CHARS - 3] + "..."


class Widget(QtWidgets.QWidget):
    def __init__(self, manager: Manager) -> None:
        super().__init__()
        self.manager = manager
        ui = self.ui = SpectraListUi.Ui_Form()
        self.setupUi()

        manager.getters.spectra_list_selected_index.connect(
            self.get_selected_index)
        manager.init_or_restored.connect(self.restore)

        ui.comboBox.currentIndexChanged.connect(self.comboBox_changed)
        self.comboBox_position = {}
        self.former_index = -1

    def setupUi(self):
        ui = self.ui
        ui.setupUi(self)

        set_header_sizes(ui.tableWidget.horizontalHeader(), [210, 210])
        self.show_combobox_selection()
        ui.exportSelectPushButton.clicked.connect(
            lambda: self.export("select"))
        ui.exportAllPushButton.clicked.connect(lambda: self.export("all"))
        ui.exportNoiseLODPushButton.clicked.connect(self.exportNoiseLOD)
        ui.exportScanSettingsPushButton.clicked.connect(
            self.exportScanSettings)
        self._update_export_noise_lod_enabled()

    def restore(self):
        ui = self.ui
        ui.comboBox.currentIndexChanged.disconnect(self.comboBox_changed)
        self.info.ui_state.restore_state(ui)
        self.former_index = -1
        self._comboBox_changed()
        ui.comboBox.currentIndexChanged.connect(self.comboBox_changed)

    def updateState(self):
        self.info.ui_state.store_state(self.ui)

    @ui_task(mode="light")
    async def comboBox_changed(self):
        self._comboBox_changed()

    def _comboBox_changed(self):
        ui = self.ui
        current = ui.comboBox.currentData()
        if self.former_index == current:
            ui.tableWidget.resizeColumnsToContents()
            return
        if self.former_index != -1:
            self.comboBox_position[self.former_index] = ui.tableWidget.verticalScrollBar(
            ).sliderPosition()
        ui.tableWidget.setRowCount(0)
        if current == FILE_TAB:
            self.show_file_infos()
        elif current == CALIBRATE_TAB:
            self.show_calibration_infos()

        ui.tableWidget.verticalScrollBar().setSliderPosition(
            self.comboBox_position.get(current, 0))
        self.former_index = current
        self._update_export_noise_lod_enabled()

    @property
    def info(self):
        return self.manager.workspace.info.spectra_list

    @staticmethod
    def _file_groups(spectrum_infos: List[FileSpectrumInfo]):
        groups = []
        for index, info in enumerate(spectrum_infos):
            if info.average_index == 0:
                groups.append({
                    "shown_index": index,
                    "start_time": info.start_time,
                    "end_time": info.end_time,
                    "filter": dict(info.filter or {}),
                    "pieces": [info],
                })
            elif groups:
                group = groups[-1]
                group["end_time"] = info.end_time
                group["pieces"].append(info)
        for group in groups:
            group["scan_num"] = _sum_scan_num(
                piece.scan_num for piece in group["pieces"])
            paths = []
            for piece in group["pieces"]:
                if piece.path not in paths:
                    paths.append(piece.path)
            group["source_files"] = paths
        return groups

    def _base_filter_keys(self):
        file_tab = self.manager.workspace.info.file_tab
        return set(file_tab.getCastedUsedSpectrumFilters().keys())

    @staticmethod
    def _display_filter(filter_obj, selected_keys):
        if not selected_keys:
            return {}
        return {key: value for key, value in filter_obj.items()
                if key in selected_keys}

    def _selected_matching_keys(self, groups):
        file_tab = self.manager.workspace.info.file_tab
        states = getattr(file_tab.ui_state, "states", {}) or {}
        selected = set()
        average_state = states.get("averageGroupBox", "checked")
        if average_state != "unchecked":
            if states.get("wholeScanFilterCheckBox") == "checked":
                selected.add("string")
            else:
                for checkbox, key in SCAN_SETTINGS_MATCHING_CHECKBOXES.items():
                    if key != "string" and states.get(checkbox) == "checked":
                        selected.add(key)
        base_keys = self._base_filter_keys()
        for group in groups:
            selected.update(set(group["filter"].keys()) - base_keys)
        return selected

    @staticmethod
    def _map_calibrated_groups(infos, groups):
        mapped = []
        cursor = 0
        for info in infos:
            match = None
            for index in range(cursor, len(groups)):
                group = groups[index]
                if (group["start_time"] == info.start_time
                        and group["end_time"] == info.end_time):
                    match = group
                    cursor = index + 1
                    break
            mapped.append(match)
        return mapped

    def _set_scan_settings_item(self, row: int, text: str):
        item = QtWidgets.QTableWidgetItem(_truncate_scan_settings(text))
        item.setToolTip(text)
        self.ui.tableWidget.setItem(row, SCAN_SETTINGS_COLUMN, item)

    def show_file_infos(self):
        tableWidget = self.ui.tableWidget
        spectrum_infos: List[FileSpectrumInfo] = self.manager.workspace.info.file_tab.spectrum_infos
        groups = self._file_groups(spectrum_infos)
        selected_keys = self._selected_matching_keys(groups)
        active = bool(selected_keys)
        tableWidget.setColumnHidden(SCAN_SETTINGS_COLUMN, not active)
        self.info.shown_indexes = [group["shown_index"] for group in groups]
        tableWidget.setRowCount(len(groups))

        for i, group in enumerate(groups):
            time_range = (setting.format_time(group["start_time"]),
                          setting.format_time(group["end_time"]))
            for j, v in enumerate(time_range):
                tableWidget.setItem(i, j, QtWidgets.QTableWidgetItem(v))
            if active:
                self._set_scan_settings_item(i, scan_settings_text(
                    self._display_filter(group["filter"], selected_keys)))
        tableWidget.resizeColumnsToContents()

    def show_calibration_infos(self):
        tableWidget = self.ui.tableWidget
        infos = self.manager.workspace.info.calibration_tab.calibrated_spectrum_infos
        groups = self._file_groups(
            self.manager.workspace.info.file_tab.spectrum_infos)
        selected_keys = self._selected_matching_keys(groups)
        active = bool(selected_keys)
        tableWidget.setColumnHidden(SCAN_SETTINGS_COLUMN, not active)
        mapped = self._map_calibrated_groups(infos, groups)
        self.info.shown_indexes = list(range(len(infos)))
        tableWidget.setRowCount(len(infos))
        for i, (info, group) in enumerate(zip(infos, mapped)):
            tableWidget.setItem(i, 0, QtWidgets.QTableWidgetItem(
                setting.format_time(info.start_time)))
            tableWidget.setItem(i, 1, QtWidgets.QTableWidgetItem(
                setting.format_time(info.end_time)))
            if active:
                text = (scan_settings_text(self._display_filter(
                    group["filter"], selected_keys))
                    if group is not None else "")
                self._set_scan_settings_item(i, text)
        tableWidget.resizeColumnsToContents()

    def show_combobox_selection(self):
        comboBox = self.ui.comboBox
        comboBox.clear()
        comboBox.addItem("File tab", FILE_TAB)
        comboBox.addItem("Calibrate tab", CALIBRATE_TAB)

    def get_selected_index(self):
        indexes = TableUtils.getSelectedRow(self.ui.tableWidget)
        if len(indexes) == 0:
            if setting.general.default_select:
                return 0
            raise ValueError("Please select a spectrum in spectra list")
        return self.info.shown_indexes[indexes[0]]

    @ui_task
    async def export(self, mode: Literal["select", "all"]):
        ret, folder = openfolder("choose a folder to place spectra")

        if not ret:
            return

        folder = Path(folder)
        for _ in folder.glob("*"):
            folder = folder / \
                f"exported-spectra-{setting.format_export_time(datetime.now())}"
            folder.mkdir(parents=True)
            break

        comboxBox = self.ui.comboBox
        data = comboxBox.currentData()

        manager = self.manager
        if data == FILE_TAB:
            spectra = self.manager.workspace.data.raw_spectra
        elif data == CALIBRATE_TAB:
            spectra = self.manager.workspace.data.calibrated_spectra

        rows = TableUtils.getSelectedRow(self.ui.tableWidget)

        if mode == "select":
            shown_indexes = self.info.shown_indexes

            def iter_select():
                for row in rows:
                    yield spectra[shown_indexes[row]]
            iterator = iter_select()
        else:
            iterator = spectra

        def func():
            for spectrum in progress.tqdm(iterator):
                filename = f"spectrum {setting.format_export_time(spectrum.start_time)}-{setting.format_export_time(spectrum.end_time)}"
                manager.msg.emit(f"export {filename}")
                with open(folder / f"{filename}.csv", 'w', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow(['mz', 'intensity'])
                    writer.writerows(zip(spectrum.mz, spectrum.intensity))
            os.startfile(folder)
        await background(func)

    def _settings_export_row(self, start_time, end_time, group, scan_num,
                             selected_keys):
        filter_obj = group["filter"] if group is not None else {}
        display_filter = (self._display_filter(filter_obj, selected_keys)
                          if filter_obj else {})
        settings = scan_settings_text(display_filter)
        full_filter = display_filter.get("string", "") if display_filter else ""
        source_files = "; ".join(group["source_files"]) if group is not None else ""
        scan_num_text = "" if scan_num is None or scan_num < 0 else str(scan_num)
        return [
            setting.format_time(start_time),
            setting.format_time(end_time),
            settings,
            full_filter,
            scan_num_text,
            source_files,
        ]

    def _scan_settings_rows(self, data):
        info = self.manager.workspace.info
        groups = self._file_groups(info.file_tab.spectrum_infos)
        selected_keys = self._selected_matching_keys(groups)
        rows = []
        if data == FILE_TAB:
            for group in groups:
                rows.append(self._settings_export_row(
                    group["start_time"], group["end_time"], group,
                    group["scan_num"], selected_keys))
        elif data == CALIBRATE_TAB:
            infos = info.calibration_tab.calibrated_spectrum_infos
            mapped = self._map_calibrated_groups(infos, groups)
            for cal_info, group in zip(infos, mapped):
                rows.append(self._settings_export_row(
                    cal_info.start_time, cal_info.end_time, group,
                    cal_info.scan_num, selected_keys))
        return rows

    @ui_task
    async def exportScanSettings(self):
        data = self.ui.comboBox.currentData()
        ret, filename = savefile("Save scan settings", "CSV files(*.csv)")
        if not ret or not filename:
            return
        rows = self._scan_settings_rows(data)

        def func():
            with open(filename, 'w', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(["start_time", "end_time", "Scan settings",
                                 "scan filter", "scan_num", "source files"])
                writer.writerows(rows)

        await background(func, "export scan settings")

    def _update_export_noise_lod_enabled(self):
        """The per-spectrum noise/LOD export only makes sense on the Calibrate
        tab and only once calibration has recorded the tables."""
        button = self.ui.exportNoiseLODPushButton
        on_calibrate = self.ui.comboBox.currentData() == CALIBRATE_TAB
        has_data = bool(
            self.manager.workspace.info.calibration_tab.noise_lod)
        button.setEnabled(on_calibrate and has_data)
        if on_calibrate and not has_data:
            button.setToolTip(
                "Calibrate with denoise (not skip) to record per-spectrum "
                "noise results, then re-open this workspace.")
        elif not on_calibrate:
            button.setToolTip(
                "Switch to the Calibrate tab to export per-spectrum noise results.")
        else:
            button.setToolTip("")

    @ui_task
    async def exportNoiseLOD(self):
        info = self.manager.workspace.info.calibration_tab
        if not info.noise_lod:
            showInfo("No per-spectrum noise results yet; calibrate first")
            return

        ret, folder = openfolder("choose a folder to place noise results")
        if not ret:
            return

        folder = unique_export_subfolder(Path(folder), "exported-noise-results")

        grouped = {}
        for row in info.noise_lod:
            grouped.setdefault(row.spectrum_index, []).append(row)

        spectra = self.manager.workspace.data.calibrated_spectra

        def func():
            for index, spectrum in enumerate(progress.tqdm(spectra)):
                filename = (f"noise_results {setting.format_export_time(spectrum.start_time)}"
                            f"-{setting.format_export_time(spectrum.end_time)}")
                rows = [(row.formula, row.mass, row.noise, row.LOD)
                        for row in grouped.get(index, [])]
                write_noise_lod_csv(folder / f"{filename}.csv", rows)
            os.startfile(folder)
        await background(func)
