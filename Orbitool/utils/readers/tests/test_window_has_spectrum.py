"""Whether a window has any scan left under the filters, answered from scan headers.

This is the judgement the File tab uses to drop a window that would only average to
nothing, so it must be both exactly the read's answer and cheap enough to run per
scan: an empty filter inspects nothing, a file with one distinct filter settles a
window by itself, and only a multi-filter file walks its scans -- then only the
fields the filter names. A stub rawfile counts what was touched.
"""
from datetime import datetime
from types import SimpleNamespace

from .. import thermo

T0 = datetime(2024, 1, 1, 12)


class FakeFilter:
    def __init__(self, text):
        self.text = text

    def ToString(self):
        return self.text


class FullFilter:
    """Every field `to_spectrum_filter` can read, so partial conversion is testable."""

    def __init__(self, text="FTMS - p ESI sid=1"):
        self.text = text
        self.Polarity = thermo.PolarityType.Positive
        self.HigherEnergyCiD = SimpleNamespace(ToString=lambda: "Off")
        self.HigherEnergyCiDValue = 0.0
        self.ScanMode = SimpleNamespace(ToString=lambda: "Full")
        self.ScanData = SimpleNamespace(ToString=lambda: "Profile")

    def ToString(self):
        return self.text

    def GetMassRange(self, index):
        assert index == 0
        return SimpleNamespace(Low=50.0, High=750.0)


class FakeRawFile:
    def __init__(self, per_scan, stats=None):
        self.per_scan = per_scan
        self.stats = stats or {}
        self.filter_calls = 0
        self.stats_calls = 0
        self.filters_calls = 0
        self.distinct = []
        seen = set()
        for flt in per_scan:
            if flt.text not in seen:
                seen.add(flt.text)
                self.distinct.append(flt)

    def GetFilters(self):
        self.filters_calls += 1
        return self.distinct

    def GetFilterForScanNumber(self, scan):
        self.filter_calls += 1
        return self.per_scan[scan]

    def GetScanStatsForScanNumber(self, scan):
        self.stats_calls += 1
        return SimpleNamespace(TIC=self.stats[scan])


def reader(rawfile):
    r = thermo.File.__new__(thermo.File)
    r.rawfile = rawfile
    r.firstRawScanNum = 0
    r.path = "Thermo:C:/data/a.raw"
    return r


def test_an_unfiltered_window_keeps_every_scan():
    raw = FakeRawFile([FakeFilter("a"), FakeFilter("b")])

    assert reader(raw).has_spectrum_in_scan_range(0, 2, {}, {})
    assert raw.filters_calls == raw.filter_calls == 0


def test_a_single_filter_file_settles_the_window_by_itself():
    raw = FakeRawFile([FakeFilter("one")] * 5)

    assert reader(raw).has_spectrum_in_scan_range(1, 4, {"string": "one"}, {})
    assert raw.filter_calls == 0


def test_a_file_without_the_filter_is_empty_without_reading_scans():
    raw = FakeRawFile([FakeFilter("a"), FakeFilter("b")])

    assert not reader(raw).has_spectrum_in_scan_range(0, 2, {"string": "c"}, {})
    assert raw.filter_calls == 0


def test_a_multi_filter_window_is_walked_until_a_match():
    raw = FakeRawFile([FakeFilter("a"), FakeFilter("b"), FakeFilter("a")])

    assert reader(raw).has_spectrum_in_scan_range(0, 3, {"string": "a"}, {})
    assert raw.filter_calls == 1                 # stops at the first match


def test_a_multi_filter_window_without_the_filter_in_range_is_empty():
    raw = FakeRawFile([FakeFilter("a"), FakeFilter("b"), FakeFilter("a")])

    assert not reader(raw).has_spectrum_in_scan_range(1, 2, {"string": "a"}, {})
    assert raw.filter_calls == 1                 # the one scan in range was checked


def test_a_stats_filter_can_empty_a_window_with_one_distinct_filter():
    raw = FakeRawFile([FakeFilter("one")] * 3,
                      stats={0: 100.0, 1: 100.0, 2: 1.0})
    tic = {"TIC": {"<=": 5.0}}

    assert not reader(raw).has_spectrum_in_scan_range(0, 2, {"string": "one"}, tic)
    assert reader(raw).has_spectrum_in_scan_range(0, 3, {"string": "one"}, tic)


def test_an_empty_window_range_is_empty():
    raw = FakeRawFile([FakeFilter("a")])

    assert not reader(raw).has_spectrum_in_scan_range(2, 2, {}, {})


def test_an_unfiltered_window_is_kept_without_resolving_its_range():
    raw = FakeRawFile([FakeFilter("a")])
    r = reader(raw)

    def fail(time_range):
        raise AssertionError("an unfiltered window needs no scan range")

    r.datetimeRange2ScanNumRange = fail
    assert r.has_spectrum_in_time_range(T0, T0, {}, {})


def test_the_time_range_is_resolved_like_the_read():
    raw = FakeRawFile([FakeFilter("a")] * 5)

    empty = reader(raw)
    empty.datetimeRange2ScanNumRange = lambda time_range: (2, 2)
    assert not empty.has_spectrum_in_time_range(T0, T0, {"string": "a"}, {})

    filled = reader(raw)
    filled.datetimeRange2ScanNumRange = lambda time_range: (0, 3)
    filled.getRawScanNum = lambda scan: scan
    assert filled.has_spectrum_in_time_range(T0, T0, {"string": "a"}, {})


def test_partial_conversion_equals_the_full_one():
    full = thermo.to_spectrum_filter(FullFilter())

    assert full == {
        "string": "FTMS - p ESI sid=1",
        "polarity": "1",
        "mass": "50.0-750.0",
        "CiD": "off",
        "scan": "Full Profile",
    }
    for keys in (("string",), ("polarity", "mass")):
        assert thermo.to_spectrum_filter(FullFilter(), keys) == {
            key: full[key] for key in keys}
