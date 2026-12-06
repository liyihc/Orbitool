import numpy as np

from ..base_fit_func import splitPeakItem
from ..nofit_func import NoFitFunc
from ...spectrum import Peak


def _peak():
    # Two maxima separated by a trough, so the split produces several peaks.
    mz = np.arange(0.01, 0.12, 0.01)
    intensity = np.array([0, 1, 2, 3, 2, 3, 2, 3, 2, 1, 0], dtype=float)
    return Peak(mz=mz, intensity=intensity)


def test_split_peak_item_matches_the_fit_func_split():
    peak = _peak()
    func = NoFitFunc()

    expected = func.splitPeak(peak)
    rets = splitPeakItem(peak, func)

    assert len(rets) == len(expected) == 3
    for ret, exp in zip(rets, expected):
        np.testing.assert_array_equal(ret.mz, exp.mz)
        np.testing.assert_array_equal(ret.intensity, exp.intensity)
        assert ret.peak_position == exp.peak_position
        assert ret.peak_intensity == exp.peak_intensity
        assert ret.area == exp.area
