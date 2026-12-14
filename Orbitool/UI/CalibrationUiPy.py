import csv
import math
from enum import Enum
from functools import partial
from itertools import chain
from pathlib import Path
from typing import Any, Dict, Generator, Iterable, List, Optional, Tuple, Union

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from Orbitool import logger, setting
from Orbitool.base.disk_structure import DiskListDirectView
from Orbitool.models import peakfit, spectrum as spectrum_func
from Orbitool.models.spectrum import Spectrum, SpectrumInfo
from Orbitool.models.calibration import Calibrator
from Orbitool.models.calibration.ion_peaks import splitAndFitIonPeaks
from Orbitool.models.calibration.merge_denoise import calibrateMergeDenoise
from Orbitool.models.workspace import WorkSpace
from Orbitool.models.workspace.calibration import CalibratedNoiseLOD
from Orbitool.utils import binary_search

from . import CalibrationUi
from .CalibrationDetailUiPy import Widget as CalibrationDetailWin
from .component import Plot
from .manager import Manager, MultiProcess, ui_task, background
from .utils import (DragHelper, get_tablewidget_selected_row, openfile,
                    savefile, showInfo)


class ShownState(int, Enum):
    all_info = 0
    spectrum = 1
    file = 2


class Widget(QtWidgets.QWidget):
    callback = QtCore.Signal()

    def __init__(self, manager: Manager) -> None:
        super().__init__()
        self.manager: Manager = manager
        self.ui = CalibrationUi.Ui_Form()
        self.drag_helper = DragHelper(("file", "text"))
        self.setupUi()
        manager.init_or_restored.connect(self.restore)
        manager.save.connect(self.updateState)

    def setupUi(self):
        ui = self.ui
        ui.setupUi(self)

        ui.ionsTableWidget.dragEnterEvent = self.tableDragEnterEvent
        ui.ionsTableWidget.dragMoveEvent = self.tableDragMoveEvent
        ui.ionsTableWidget.dropEvent = self.tableDropEvent
        ui.addIonToolButton.clicked.connect(self.addIon)
        ui.delIonToolButton.clicked.connect(self.removeIon)
        ui.ionsImportToolButton.clicked.connect(self.importIons)
        ui.ionsExportToolButton.clicked.connect(self.exportIons)

        self.plot = Plot(ui.figureTabWidgetPage)
        ui.tabWidget.setCurrentIndex(0)

        ui.separatorListWidget.itemDoubleClicked.connect(self.changeSegment)
        ui.separatorListWidget.mouseReleaseEvent = self.mouseRelease
        ui.separatorAddPushButton.clicked.connect(self.addSegment)

        ui.calcInfoPushButton.clicked.connect(self.calcInfo)
        ui.showDetailsPushButton.clicked.connect(self.showDetail)
        ui.exportCalibrationTablePushButton.clicked.connect(
            self.exportCalibrationTable)
        ui.finishPushButton.clicked.connect(
            lambda: self.calibrate(skip=False))
        ui.skipPushButton.clicked.connect(lambda: self.calibrate(skip=True))

    @property
    def info(self):
        return self.manager.workspace.info.calibration_tab

    def restore(self):
        self.showSegments()
        self.showCurrentSegment()
        self.info.ui_state.restore_state(self.ui)
        self.showAllInfo()

    def updateState(self):
        self.info.ui_state.store_state(self)

    def showSegments(self):
        workspace = self.manager.workspace
        begin_point = workspace.info.formula_docker.mz_min
        end_point = workspace.info.formula_docker.mz_max

        listwidget = self.ui.separatorListWidget
        listwidget.clear()
        points = [
            seg.end_point for seg in self.info.calibrate_info_segments]
        points.pop()
        for begin, end in zip([begin_point, *points], [*points, end_point]):
            listwidget.addItem("{:.2f}-{:.2f}".format(begin, end))

    def showCurrentSegment(self):
        info = self.info
        ui = self.ui
        ind = info.current_segment_index
        ui.separatorListWidget.setCurrentRow(ind)
        seg = info.calibrate_info_segments[ind]
        table = ui.ionsTableWidget
        table.clearContents()
        ions = info.get_ions_for_segment(ind)
        table.setRowCount(len(ions))
        for index, ion in enumerate(ions):
            table.setItem(index, 0, QtWidgets.QTableWidgetItem(ion.shown_text))
            table.setItem(
                index, 1, QtWidgets.QTableWidgetItem(format(ion.formula.mass(), ".4f")))

        ui.filterSpinBox.setValue(seg.intensity_filter)
        ui.degreeSpinBox.setValue(seg.degree)
        ui.nIonsSpinBox.setValue(seg.n_ions)
        ui.segmentRtolDoubleSpinBox.setValue(seg.rtol * 1e6)

    def saveCurrentSegment(self):
        info = self.info
        ui = self.ui
        seg = info.calibrate_info_segments[info.current_segment_index]
        seg.intensity_filter = ui.filterSpinBox.value()
        seg.degree = ui.degreeSpinBox.value()
        seg.n_ions = ui.nIonsSpinBox.value()
        # ppm tooltip: see Calibration.ui (label_3)
        seg.rtol = ui.segmentRtolDoubleSpinBox.value() * 1e-6

    @ui_task
    async def addSegment(self):
        ui = self.ui
        separator = ui.separatorDoubleSpinBox.value()
        formula_info = self.manager.workspace.info.formula_docker
        assert formula_info.mz_min < separator < formula_info.mz_max, "please check mz range in the Formula calculator"
        self.saveCurrentSegment()
        pos = self.info.add_segment(separator)
        if pos <= self.info.current_segment_index:
            self.info.current_segment_index += 1
        logger.i("CalibrationUiPy",
                 f"addSegment() separator={separator} pos={pos}")
        self.showSegments()
        self.showCurrentSegment()

    @ui_task(mode="light")
    async def mouseRelease(self, e: QtGui.QMouseEvent):
        ui = self.ui
        indexes = [ind.row()
                   for ind in ui.separatorListWidget.selectedIndexes()]
        if len(indexes) > 1:
            menu = QtWidgets.QMenu(self)

            merge = QtGui.QAction('merge', menu)

            func = partial(self.mergeSegment, indexes)
            merge.triggered.connect(lambda: func())
            menu.addAction(merge)
            menu.popup(e.globalPosition().toPoint())
        return QtWidgets.QListWidget.mouseReleaseEvent(ui.separatorListWidget, e)

    @ui_task
    async def mergeSegment(self, indexes: List[int]):
        self.saveCurrentSegment()
        ma = max(indexes)
        mi = min(indexes)
        assert ma - mi == len(indexes) - \
            1, "cannot merge unjoined segments"
        info = self.info
        info.merge_segment(mi, ma + 1)
        if mi < info.current_segment_index:
            if info.current_segment_index <= ma:
                info.current_segment_index = mi
            else:
                info.current_segment_index -= ma - mi

        logger.i("CalibrationUiPy", f"mergeSegment() indexes={indexes}")
        self.showSegments()
        self.showCurrentSegment()

    @ui_task
    async def changeSegment(self, item: QtWidgets.QListWidgetItem):
        self.saveCurrentSegment()

        ind = self.ui.separatorListWidget.row(item)
        self.info.current_segment_index = ind

        self.showCurrentSegment()

    @ui_task
    async def addIon(self):
        self.info.add_ions(self.ui.ionLineEdit.text().split(','))
        self.showCurrentSegment()

    @ui_task
    async def removeIon(self):
        remove_ions = set()
        for index in get_tablewidget_selected_row(self.ui.ionsTableWidget):
            remove_ions.add(self.ui.ionsTableWidget.item(index, 0).text())
        self.info.ions = [
            ion for ion in self.info.ions if ion.shown_text not in remove_ions]
        self.showCurrentSegment()

    @ui_task
    async def importIons(self):
        ret, f = openfile("Open calibration ions file", "*.csv")
        if not ret:
            return
        f = Path(f)
        backup = self.info.ions
        self.info.ions = []
        try:
            self.info.add_ions(f.read_text().split()[1:])
        except:
            self.info.ions = backup
            raise
        self.showCurrentSegment()

    @ui_task
    async def exportIons(self):
        ret, f = savefile("Save calibration ions", "*.csv")
        if not ret:
            return
        f = Path(f)
        l = ["Ion"]
        l.extend(ion.shown_text for ion in self.info.ions)
        f.write_text("\n".join(l))

    @ui_task
    async def exportCalibrationTable(self):
        info = self.info
        if not info.calibrator_segments:
            showInfo("please calculate calibration info first")
            return
        ret, f = savefile("Save calibration table", "*.csv",
                          prefer_name="calibration_table.csv")
        if not ret:
            return
        f = Path(f)

        path_ion_infos = info.path_ion_infos
        path_times = [(path, info.path_times[path])
                      for path in path_ion_infos.keys()]
        path_times.sort(key=lambda t: t[1])
        last_ions = info.last_ions

        def func():
            with open(f, "w", newline="") as fp:
                writer = csv.writer(fp)
                header = ["Time"]
                for ion in last_ions:
                    header.append(f"{ion.shown_text} ppm")
                    header.append(f"{ion.shown_text} used")
                writer.writerow(header)
                for path, time in path_times:
                    ion_infos = path_ion_infos[path]
                    row = [str(time.replace(microsecond=0))[:-3]]
                    for ion, used in info.yield_ion_used(path):
                        rtol = ion_infos[ion.formula].rtol
                        row.append("" if math.isnan(rtol)
                                   else format(rtol * 1e6, ".5f"))
                        row.append("1" if used else "0")
                    writer.writerow(row)

        await background(func, "export calibration table")

    @ui_task(mode="light")
    async def tableDragEnterEvent(self, event: QtGui.QDragEnterEvent):
        if self.drag_helper.accept(event.mimeData()):
            event.setDropAction(QtCore.Qt.DropAction.LinkAction)
            event.accept()

    @ui_task(mode="light")
    async def tableDragMoveEvent(self, event: QtGui.QDragMoveEvent):
        event.accept()

    @ui_task
    async def tableDropEvent(self, event: QtGui.QDropEvent):
        ions = []
        for f in self.drag_helper.yield_file(event.mimeData()):
            if f.suffix.lower() in {".txt", ".csv"}:
                ions.extend(f.read_text().splitlines()[1:])
        text = self.drag_helper.get_text(event.mimeData())
        ions.extend(text.replace(",", "\t").split())
        if setting.calibration.dragdrop_ion_replace:
            backup = self.info.ions
            self.info.ions = []
            try:
                self.info.add_ions(ions)
            except:
                self.info.ions = backup
                raise
        else:
            self.info.add_ions(ions)
        self.showCurrentSegment()

    @ui_task
    async def calcInfo(self):
        workspace = self.manager.workspace
        info = self.info

        self.saveCurrentSegment()

        # ppm tooltip: see Calibration.ui (rtolLabel)
        rtol = self.ui.rtolDoubleSpinBox.value() * 1e-6
        if workspace.info.noise_tab.to_be_calibrate or abs(info.rtol / rtol - 1) > 1e-6:
            formulas = [ion.formula for ion in info.ions]
            all_ions = True
        else:
            formulas = info.need_split()
            all_ions = False

        raw_spectra = workspace.data.raw_spectra

        if formulas:
            func = SplitAndFitPeak(
                raw_spectra,
                func_kwargs=dict(
                    fit_func=workspace.info.peak_shape_tab.func,
                    ions=[formula.mass() for formula in formulas],
                    segments=info.calibrate_info_segments,
                    rtol=rtol))

            path_ions_peak: Dict[str, List[List[Tuple[float, float]]]] = await background(func, "split and fit target peaks")

            def func():
                info.path_times = {
                    path.path: path.createDatetime for path in workspace.info.file_tab.pathlist}
                if all_ions:
                    info.last_ions.clear()
                    info.path_ion_infos.clear()
                info.done_split(path_ions_peak)
                info.rtol = rtol
            await background(func, "calculate ions points")

        def func():
            info.calc_calibrator()

        await background(func, "calculate calibration infos")

        self.showAllInfo()

    def showAllInfo(self):
        info = self.info

        table = self.ui.caliInfoTableWidget
        table.clearContents()
        table.setColumnCount(len(info.last_ions))
        hlables = [ion.shown_text for ion in info.last_ions]
        table.setHorizontalHeaderLabels(hlables)

        path_ion_infos = info.path_ion_infos
        table.setRowCount(len(path_ion_infos))
        if len(info.calibrator_segments) == 0:
            return

        path_times = [(path, info.path_times[path])
                      for path in path_ion_infos.keys()]
        path_times.sort(key=lambda t: t[1])

        times = [time for _, time in path_times]
        deviations = []
        color = QtGui.QColor(0xB6EEA6)
        for row, (path, time) in enumerate(path_times):
            ion_infos = path_ion_infos[path]
            deviation = []
            for col, (ion, used) in enumerate(info.yield_ion_used(path)):
                rtol = ion_infos[ion.formula].rtol
                item = QtWidgets.QTableWidgetItem(format(rtol * 1e6, ".5f"))
                if used:
                    item.setBackground(color)
                table.setItem(row, col, item)
                deviation.append(rtol)
            deviations.append(deviation)

        vlabels = [str(time.replace(microsecond=0))[:-3] for time in times]

        table.setVerticalHeaderLabels(vlabels)

        deviations = np.array(deviations) * 1e6

        plot = self.plot

        ax = plot.ax
        ax.clear()
        ax.axhline(color="k", linewidth=.5)

        if len(deviations) > 0:
            kwds = {}
            if len(times) == 1:
                kwds["marker"] = "."
            for index in range(deviations.shape[1]):
                ax.plot(times, deviations[:, index], **kwds,
                        label=info.last_ions[index].shown_text)

        ax.set_xlabel("starting time")
        ax.set_ylabel("Deviation (ppm)")
        ax.xaxis.set_tick_params(rotation=15)
        ax.legend()
        ax.relim()
        ax.autoscale(True, True, True)
        plot.canvas.draw()

    @ui_task
    async def showDetail(self):
        win = CalibrationDetailWin(self.manager)
        self.manager.calibration_detail_win = win
        win.show()

    @ui_task
    async def calibrate(self, skip: bool):
        workspace = self.manager.workspace
        info = self.info
        noise_info = workspace.info.noise_tab
        if not noise_info.denoised_spectrum_infos:
            showInfo("please denoise first")
            return
        if not skip and not info.calibrator_segments:
            showInfo("please calculate calibration info first")
            return
        rtol = workspace.info.file_tab.rtol
        noise_skip = noise_info.skip
        noise_setting = noise_info.general_setting
        result = noise_info.general_result
        # `Spectrum-dependent params` decides whether each calibrated spectrum
        # gets its own refit; `mass-dependent noise` only shapes that fit (a line
        # in m/z vs a flat level). When refitting we hand over every mass point;
        # when reusing the Noise tab's model we hand over only the usable ones.
        spectrum_dependent = noise_setting.spectrum_dependent
        params, points, deltas = noise_setting.get_params(
            only_useable_point=not spectrum_dependent)
        func_kwargs = {
            "noise_skip": noise_skip,
            "calibrate_skip": skip,
            "average_rtol": rtol,
            "quantile": noise_setting.quantile,
            "mass_dependent": noise_setting.mass_dependent,
            "n_sigma": noise_setting.n_sigma,
            "spectrum_dependent": spectrum_dependent,
            "points": points,
            "deltas": deltas,
            "params": params,
            "subtract": noise_setting.subtract,
            "poly_coef": result.poly_coef,
            "std": result.global_noise_std,
            "formula_names": [str(f.formula) for f in noise_setting.noise_formulas],
            "formula_masses": [f.formula.mass() for f in noise_setting.noise_formulas],
            "formula_deltas": [int(f.delta) for f in noise_setting.noise_formulas],
            "formula_useable": [bool(f.useable) for f in noise_setting.noise_formulas]}
        calibrate_merge = CalibrateMergeDenoise(
            self.manager.workspace, func_kwargs=func_kwargs)
        msg = []
        if not skip:
            msg.append("calibrate")
        msg.append("merge")
        if not noise_skip:
            msg.append("denoise")
        msg = ', '.join(msg)
        await background(calibrate_merge, msg)
        self.callback.emit()


class SplitAndFitPeak(MultiProcess):
    @staticmethod
    def read(h5_spectra: DiskListDirectView[Spectrum], **kwargs) -> Generator:
        return h5_spectra

    @staticmethod
    def read_len(h5_spectra: DiskListDirectView[Spectrum], **kwargs) -> int:
        return len(h5_spectra)

    func = staticmethod(splitAndFitIonPeaks)

    @staticmethod
    def write(file, rets, **kwargs):
        path_ions_peak: Dict[str, List[List[Tuple[float, float]]]] = {}
        # path -> [[(position, intensity) for each ion] for each spectrum]
        for path, ions_peak in rets:
            path_ions_peak.setdefault(path, []).append(ions_peak)
        return path_ions_peak

    @staticmethod
    def exception(file, **kwargs):
        pass


class CalibrateMergeDenoise(MultiProcess):
    @staticmethod
    def read(file: WorkSpace, **kwargs) -> Generator[List[Tuple[Spectrum, Calibrator]], Any, Any]:
        data = file.data
        noise_tab = file.info.noise_tab
        separators = np.array([
            info.end_point for info in file.info.calibration_tab.last_calibrate_info_segments])

        batch = []
        calibrators_segments = file.info.calibration_tab.calibrator_segments
        for info, spectrum in zip(noise_tab.denoised_spectrum_infos, data.raw_spectra):
            item = (spectrum, separators, calibrators_segments.get(spectrum.path, None))
            if info.average_index:
                batch.append(item)
            else:
                if batch:
                    yield batch
                batch = [item]
        yield batch

    @staticmethod
    def read_len(file: WorkSpace, **read_kwargs) -> int:
        cnt = 0
        for info in file.info.noise_tab.denoised_spectrum_infos:
            if info.average_index == 0:
                cnt += 1
        return cnt

    func = staticmethod(calibrateMergeDenoise)

    @staticmethod
    def write(file: WorkSpace, rets: Iterable[Tuple[Spectrum, List[Tuple[str, float, float, float]]]], **kwargs):
        obj = (file.proxy_file or file.file)._obj
        tmp = DiskListDirectView(Spectrum, obj, "tmp")
        infos = []
        noise_lod: List[CalibratedNoiseLOD] = []

        def info_batches():
            batch = []
            for info in file.info.noise_tab.denoised_spectrum_infos:
                if info.average_index:
                    batch.append(info)
                else:
                    if batch:
                        yield batch
                    batch = [info]
            if batch:
                yield batch

        batches = info_batches()

        def batch_scan_num(batch) -> int:
            values = [info.scan_num for info in batch]
            if not values or any(value < 0 for value in values):
                return -1
            return sum(values)

        def it():
            for spectrum, rows in rets:
                index = len(infos)
                batch = next(batches, [])
                infos.append(SpectrumInfo(
                    start_time=spectrum.start_time, end_time=spectrum.end_time,
                    scan_num=batch_scan_num(batch)))
                for formula, mass, noise, lod in rows:
                    noise_lod.append(CalibratedNoiseLOD(
                        spectrum_index=index, formula=formula, mass=mass,
                        noise=noise, LOD=lod))
                yield spectrum
        tmp.extend(it())
        file.info.calibration_tab.calibrated_spectrum_infos = infos
        file.info.calibration_tab.noise_lod = noise_lod
        path = file.data.calibrated_spectra.obj.name
        del obj[path]
        obj.move(tmp.obj.name, path)

    @staticmethod
    def exception(file: WorkSpace, **kwargs):
        obj = (file.proxy_file or file.file)._obj
        if "tmp" in obj:
            del obj["tmp"]
