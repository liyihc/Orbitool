from datetime import datetime
from types import SimpleNamespace

import numpy as np

from ..functions import buildSpectrumItem
from ..spectrum import Spectrum


def test_build_spectrum_item_removes_zero_positions_and_copies_info():
    start = datetime(2026, 12, 6, 8, 0, 0)
    end = datetime(2026, 12, 6, 8, 0, 1)
    info = SimpleNamespace(path="sample.raw", start_time=start, end_time=end)
    # ``removeZeroPositions`` keeps the two shoulder samples around a peak and
    # drops the rest of the zero run.
    mz = np.array([100.0, 100.1, 100.2, 100.3, 100.4, 100.5, 100.6, 100.7, 100.8])
    intensity = np.array([0.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0])

    ret_info, spectrum = buildSpectrumItem((info, (mz, intensity)))

    assert ret_info is info
    assert isinstance(spectrum, Spectrum)
    np.testing.assert_array_equal(spectrum.mz, [100.2, 100.3, 100.4])
    np.testing.assert_array_equal(spectrum.intensity, [0.0, 5.0, 0.0])
    assert spectrum.path == "sample.raw"
    assert spectrum.start_time == start
    assert spectrum.end_time == end
