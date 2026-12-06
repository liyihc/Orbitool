"""Per-spectrum items for the Timeseries tab's pool tasks.

The functions are module-level so pickling a pool task points the child at
this Qt-free module instead of ``Orbitool.UI.TimeseriesesUiPy``.  The peak-shape
fit function is duck-typed: the parent supplies it, and this module only calls
the ``get_peak_max`` / ``get_peak_sum`` methods the operation needs.
"""

from ..spectrum import safeCutSpectrum, splitPeaks


def calcSeriesItem(spectrum, func, mz_range_list, mz_cut, **kwargs):
    mz, intensity = safeCutSpectrum(
        spectrum.mz, spectrum.intensity, *mz_cut)

    peaks = splitPeaks(mz, intensity)

    return spectrum.start_time, [func.get_peak_max(peaks, mi, ma) for mi, ma in mz_range_list]


def calcSumSeriesItem(spectrum, func, mz_range, target, **kwargs):
    mz, intensity = safeCutSpectrum(
        spectrum.mz, spectrum.intensity, *mz_range)
    peaks = splitPeaks(mz, intensity)

    return spectrum.start_time, func.get_peak_sum(peaks, target)
