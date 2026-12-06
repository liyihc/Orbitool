from pathlib import Path

import pytest
from PySide6 import QtWidgets

from .. import (NoMassSpectrometerError, SkippedRawFileError, ThermoFile,
                UnreadableRawFileError)

# class TestThermo:
#     def setup_class(self):
#         f, _ = QtWidgets.QFileDialog.getOpenFileName(directory="./..")
#         self.f = ThermoFile(f)

#     def test_average(self):
#         self.f.getAveragedSpectrum(1e-6,None,(1,10))

# Hardcoded to one developer's data folder: this module fails on any other machine
# unless the path is changed to a local folder holding the referenced .RAW files.
DATA_PATH = Path("C:/Users/liyih/OneDrive/Documents/Work/质谱分析/data")


def test_old_file_resolution():
    file = ThermoFile(DATA_PATH / "NOISE_ZERO" /
                      "11112019_morning_ambient.RAW")
    assert file.massResolution == 140000.


def test_new_type_file_resolution():
    file = ThermoFile(DATA_PATH / "221007 cali-full-range.raw")
    assert file.massResolution == 120000.


def test_no_mass_spectrometer_is_a_kind_of_unreadable_file():
    assert issubclass(NoMassSpectrometerError, UnreadableRawFileError)
    assert issubclass(UnreadableRawFileError, SkippedRawFileError)


def test_missing_file_is_one_skip_not_a_bare_assertion(tmp_path):
    """A `.RAW` that vanished before it was read is a file-level verdict."""
    with pytest.raises(SkippedRawFileError):
        ThermoFile(tmp_path / "gone.RAW")


def test_memory_error_while_opening_is_not_a_skip(monkeypatch, tmp_path):
    """The model layer must not re-wrap `MemoryError` as a bad file."""
    from .. import thermo

    class _OutOfMemory:
        @staticmethod
        def FileFactory(path):
            raise MemoryError()

    monkeypatch.setattr(thermo, "RawFileReaderAdapter", _OutOfMemory)

    fake = tmp_path / "any.RAW"
    fake.write_text("x", encoding="utf-8")
    with pytest.raises(MemoryError):
        thermo.initRawFile(fake)


def test_file_that_is_not_raw_is_one_readable_failure(tmp_path):
    """A non-RAW payload fails as our error, never as a raw .NET exception."""
    not_raw = tmp_path / "not-a-raw.txt"
    not_raw.write_text("this is not a Thermo raw file", encoding="utf-8")
    with pytest.raises(UnreadableRawFileError) as caught:
        ThermoFile(not_raw)
    assert "cannot open the file" in str(caught.value)

    # The same payload with the extension the import filters on.
    mislabelled = tmp_path / "mislabelled.RAW"
    mislabelled.write_text("this is not a Thermo raw file", encoding="utf-8")
    with pytest.raises(UnreadableRawFileError) as caught:
        ThermoFile(mislabelled)
    assert str(caught.value)
    assert "\n" not in str(caught.value)
