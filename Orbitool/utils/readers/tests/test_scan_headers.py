"""The scan-header pass used by split averaging and scan-count build.

It resolves the time range like the read and converts only the requested
filter fields, so the build can group scans by matching settings without
reading profile data.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

from .. import thermo

T0 = datetime(2024, 1, 1, 12)


class FakeFilter:
    def __init__(self, text, polarity="1"):
        self.text = text
        self.Polarity = (thermo.PolarityType.Positive if polarity == "1"
                         else thermo.PolarityType.Negative)
        self.HigherEnergyCiD = SimpleNamespace(ToString=lambda: "Off")
        self.HigherEnergyCiDValue = 0.0
        self.ScanMode = SimpleNamespace(ToString=lambda: "Full")
        self.ScanData = SimpleNamespace(ToString=lambda: "ms")

    def ToString(self):
        return self.text

    def GetMassRange(self, index):
        return SimpleNamespace(Low=50.0, High=750.0)


class FakeRawFile:
    def __init__(self, filters, stats):
        self.filters = filters
        self.stats = stats
        self.calls = []

    def GetFilters(self):
        unique = []
        seen = set()
        for flt in self.filters:
            if flt.text not in seen:
                seen.add(flt.text)
                unique.append(flt)
        return unique

    def GetFilterForScanNumber(self, scan):
        self.calls.append(("filter", scan))
        return self.filters[scan]

    def GetScanStatsForScanNumber(self, scan):
        return SimpleNamespace(TIC=self.stats[scan])

    def RetentionTimeFromScanNumber(self, scan):
        return (scan + 1) / 60


class StubReader(thermo.File):
    def __init__(self, rawfile):
        self.rawfile = rawfile
        self.firstRawScanNum = 0
        self.lastRawScanNum = len(rawfile.filters) - 1
        self.creationDatetime = T0
        self.path = "Thermo:C:/data/a.raw"


def test_scan_headers_restrict_filter_fields_and_read_stats_on_request():
    raw = FakeRawFile(
        [FakeFilter("sid=1", "1"), FakeFilter("sid=2", "-1")],
        [10.0, 20.0])
    reader = StubReader(raw)

    rows = list(reader.iter_scan_headers(
        T0 + timedelta(seconds=1), T0 + timedelta(seconds=2),
        ("string", "polarity"), True))

    assert [(time, flt, stats["TIC"]) for time, flt, stats in rows] == [
        (T0 + timedelta(seconds=1), {"string": "sid=1", "polarity": "1"}, 10.0),
        (T0 + timedelta(seconds=2), {"string": "sid=2", "polarity": "-1"}, 20.0),
    ]


def test_scan_headers_reuse_a_single_file_filter_without_per_scan_reads():
    raw = FakeRawFile([FakeFilter("one")] * 3, [1.0, 2.0, 3.0])
    reader = StubReader(raw)

    rows = list(reader.iter_scan_headers(
        T0 + timedelta(seconds=1), T0 + timedelta(seconds=3),
        ("polarity",), False))

    assert [flt for _, flt, _ in rows] == [{"polarity": "1"}] * 3
    assert [stats for _, _, stats in rows] == [None, None, None]
    assert raw.calls == []
