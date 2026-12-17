# -*- coding: utf-8 -*-
# python 3.14
import os
import sys

import crash
import dotnet_runtime


def _show_runtime_requirement(problem: dotnet_runtime.RuntimeRequirement) -> None:
    from PySide6 import QtCore, QtGui, QtWidgets

    box = QtWidgets.QMessageBox()
    box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
    box.setWindowTitle(problem.title)
    box.setText(problem.text)
    download_button = box.addButton(
        problem.button, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QtWidgets.QMessageBox.StandardButton.Close)
    box.setDefaultButton(download_button)
    box.exec()
    if box.clickedButton() is download_button:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(problem.download_url))


if crash.is_spawn_child():
    # Every pool worker is a fresh interpreter whose __name__ is not
    # "__main__".  The stdlib process bootstrap prints a worker's traceback to
    # sys.stderr directly, so a windowed build without a stream would show a
    # PyInstaller script-error box per worker.  Install the log sink before
    # freeze_support()/unpickling and before the __main__ guard below.
    crash.install_child_logging()

try:
    import multiprocessing

    multiprocessing.set_start_method('spawn', True)

    if __name__ == "__main__":
        multiprocessing.freeze_support()

        os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = '1'
        # os.environ["QT_SCALE_FACTOR"] = "1"

        # import pythoncom
        # pythoncom.CoInitialize()

        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("workspacefile", nargs='?')
        parser.add_argument("--debug", action="store_true")
        parser.add_argument("--no_multiprocess", action="store_true")
        parser.add_argument("--to_step")

        from Orbitool import logger, VERSION
        from Orbitool.config import setting, multi_cores
        setting.load_setting()
        setting.general.multi_cores = max(
            1, min(setting.general.multi_cores, multi_cores - 1))

        setting.save_setting()
        logger.i("Main", f"start() version={VERSION}")
        args = parser.parse_args()
        if args.debug:
            setting.debug.thread_block_gui = True
        if args.no_multiprocess:
            setting.debug.NO_MULTIPROCESS = True

        import matplotlib as mpl
        mpl.use("QtAgg")
        mpl.rcParams['agg.path.chunksize'] = 10000

        from PySide6 import QtCore, QtWidgets, QtGui

        app = QtWidgets.QApplication(sys.argv)
        setting.apply_color_scheme(app)
        style = QtWidgets.QStyleFactory.create('Fusion')
        app.setStyle(style)

        setting.set_global_var("app", app)

        problem = dotnet_runtime.check(setting.file.dotnet_driver)
        if problem is not None:
            logger.w(
                "dotnet_runtime",
                f"check() driver={setting.file.dotnet_driver} reason={problem.reason}")
            _show_runtime_requirement(problem)
            sys.exit(1)

        try:
            from Orbitool.UI import MainUiPy
        except Exception as exc:
            if not dotnet_runtime.is_runtime_load_failure(exc):
                raise
            logger.error(
                "dotnet_runtime",
                f"load_failure() driver={setting.file.dotnet_driver}",
                exc_info=exc)
            _show_runtime_requirement(
                dotnet_runtime.load_failure(setting.file.dotnet_driver))
            sys.exit(1)

        MainWin = MainUiPy.Window(args.workspacefile)
        MainWin.show()

        if args.to_step:
            steps = {
                "file": 0,
                "noise": 1,
                "peak-fit": 2,
                "calibration": 3
            }
            step = steps[args.to_step]
            from Orbitool.UI.tests import routine
            routine.init(MainWin)
            if step > 0:
                routine.fileui(MainWin)
                routine.file_spectra(MainWin)
            if step > 1:
                routine.noise(MainWin)
            if step > 2:
                routine.peak_shape(MainWin)
        sys.exit(app.exec())

except Exception:
    sys.exit(crash.handle_main_exception(*sys.exc_info()))
