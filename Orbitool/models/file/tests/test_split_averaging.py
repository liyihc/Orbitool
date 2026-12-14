"""Averaging split by matching settings through the scan-source handler seam.

The stub handler returns a deterministic scan sequence (time, filter, stats),
the same shape `ThermoFile.iter_scan_headers` yields, so both averaging modes
and the preview counts can be driven without a `.RAW`.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

from Orbitool.utils.readers import spectrum_filter

from ..file import FileSpectrumInfo, PeriodItem, preview_matching_settings

T0 = datetime(2024, 1, 1, 12)
SECOND = timedelta(seconds=1)
TEN = timedelta(seconds=10)


class Scan:
    def __init__(self, offset: float, **fields):
        self.time = T0 + timedelta(seconds=offset)
        self.filter = fields
        self.stats = {"TIC": fields.pop("_tic", 1000.0)} if "_tic" in fields else {"TIC": 1000.0}
        if "_tic" in fields:
            del fields["_tic"]


class StubHandler:
    def __init__(self, scans, start=None, end=None):
        self.scans = scans
        self.startDatetime = start if start is not None else min(s.time for s in scans)
        self.endDatetime = end if end is not None else max(s.time for s in scans)
        self.totalScanNum = len(scans)
        self.closed = 0

    def iter_scan_headers(self, start, end, keys=None, with_stats=False):
        for scan in self.scans:
            if start <= scan.time <= end:
                if keys is None:
                    flt = dict(scan.filter)
                else:
                    flt = {key: scan.filter[key]
                           for key in keys if key in scan.filter}
                yield scan.time, flt, (scan.stats if with_stats else None)

    def has_spectrum_in_time_range(self, start, end, base_filter, stats_filter):
        for _, flt, stats in self.iter_scan_headers(
                start, end, tuple((base_filter or {}).keys()),
                bool(stats_filter)):
            if spectrum_filter.filter_match(flt, base_filter or {}):
                if not stats_filter or spectrum_filter.stats_match(
                        stats, stats_filter):
                    return True
        return False

    def close(self):
        self.closed += 1


def path(name, handler):
    return SimpleNamespace(path=f"Thermo:C:/data/{name}.raw",
                           getFileHandler=lambda: handler)


def periods(*ranges):
    return [PeriodItem(start_time=start, end_time=end)
            for start, end in ranges]


def build_time(scans, period_list, matching, base=None, stats=None):
    handler = StubHandler(scans)
    return FileSpectrumInfo.infosFromPeriods(
        [path("f0", handler)], base or {}, stats or {}, period_list,
        matching)


def labels(infos):
    return [info.filter.get("polarity") or info.filter.get("scan")
            or info.filter.get("string") for info in infos]


def test_time_mode_splits_each_period_at_the_next_surviving_run():
    # Period scans: p1 AAA, p2 AAB, p3 BBB, p4 BCCC, p5 CC
    scan_data = [
        (1, "A"), (2, "A"), (3, "A"),
        (11, "A"), (12, "A"), (16, "B"),
        (21, "B"), (22, "B"), (23, "B"),
        (31, "B"), (35, "C"), (36, "C"), (37, "C"),
        (41, "C"), (42, "C"),
    ]
    scans = [Scan(t, polarity=val, scan="Full") for t, val in scan_data]
    period_list = periods(
        (T0, T0 + TEN), (T0 + TEN, T0 + 2 * TEN),
        (T0 + 2 * TEN, T0 + 3 * TEN), (T0 + 3 * TEN, T0 + 4 * TEN),
        (T0 + 4 * TEN, T0 + 5 * TEN))

    infos, dropped = build_time(scans, period_list, ("polarity",),
                                base={"scan": "Full"})

    assert dropped == 0
    assert [(info.filter["polarity"], info.scan_num) for info in infos] == [
        ("A", 3), ("A", 2), ("B", 1), ("B", 3),
        ("B", 1), ("C", 3), ("C", 2)]
    assert [info.average_index for info in infos] == [0] * 7
    # split rows tile their period: second run starts at its first scan
    assert infos[0].start_time == T0
    assert infos[0].end_time == T0 + TEN
    assert infos[1].start_time == T0 + TEN
    assert infos[1].end_time == T0 + timedelta(seconds=16)
    assert infos[2].start_time == T0 + timedelta(seconds=16)
    assert infos[2].end_time == T0 + 2 * TEN
    assert infos[4].end_time == T0 + timedelta(seconds=35)
    assert infos[5].start_time == T0 + timedelta(seconds=35)
    assert infos[6].end_time == T0 + 5 * TEN
    assert all(info.filter["scan"] == "Full" for info in infos)


def test_time_mode_single_surviving_run_keeps_period_bounds():
    scans = [Scan(1, polarity="A"), Scan(2, polarity="A")]
    period_list = periods((T0, T0 + TEN))

    infos, dropped = build_time(scans, period_list, ("polarity",))

    assert dropped == 0
    assert len(infos) == 1
    assert infos[0].start_time == T0
    assert infos[0].end_time == T0 + TEN
    assert infos[0].scan_num == 2


def test_time_mode_filtered_out_run_and_empty_period():
    # The B run is removed by the base filter; A and C survive.
    scans = [
        Scan(1, polarity="A", scan="Full"), Scan(2, polarity="A", scan="Full"),
        Scan(4, polarity="B", scan="Other"), Scan(5, polarity="B", scan="Other"),
        Scan(7, polarity="C", scan="Full"), Scan(8, polarity="C", scan="Full"),
        Scan(11, polarity="B", scan="Other"),
    ]
    period_list = periods((T0, T0 + TEN), (T0 + TEN, T0 + 2 * TEN))
    infos, dropped = build_time(
        scans, period_list, ("polarity",), base={"scan": "Full"})

    assert dropped == 1  # the empty second period
    assert [(info.filter["polarity"], info.scan_num) for info in infos] == [
        ("A", 2), ("C", 2)]
    assert infos[0].start_time == T0
    assert infos[0].end_time == T0 + timedelta(seconds=7)
    assert infos[1].start_time == T0 + timedelta(seconds=7)
    assert infos[1].end_time == T0 + TEN


def test_same_setting_runs_around_a_filtered_different_run_are_not_merged():
    scans = [
        Scan(1, polarity="A", scan="Full"), Scan(2, polarity="A", scan="Full"),
        Scan(3, polarity="B", scan="Full"), Scan(4, polarity="B", scan="Full"),
        Scan(5, polarity="A", scan="Full"), Scan(6, polarity="A", scan="Full"),
    ]
    period_list = periods((T0, T0 + TEN))
    infos, dropped = build_time(
        scans, period_list, ("polarity",), base={"polarity": "A"})

    assert dropped == 0
    assert [(info.filter["polarity"], info.scan_num) for info in infos] == [
        ("A", 2), ("A", 2)]
    assert infos[1].start_time == T0 + timedelta(seconds=5)
    assert infos[0].start_time == T0
    assert infos[0].end_time == T0 + timedelta(seconds=5)


def test_scan_count_mode_resets_n_at_each_setting_run():
    scans = [Scan(i, polarity="A") for i in range(1, 6)]
    scans += [Scan(10 + i, polarity="B") for i in range(1, 6)]
    scans += [Scan(20 + i, polarity="C") for i in range(1, 6)]
    handler = StubHandler(scans)
    infos, dropped = FileSpectrumInfo.infosFromNumInterval(
        [path("f0", handler)], 3, {}, {}, (T0, T0 + 30 * SECOND),
        ("polarity",))

    assert dropped == 0
    assert [(info.filter["polarity"], info.scan_num) for info in infos] == [
        ("A", 3), ("A", 2), ("B", 3), ("B", 2), ("C", 3), ("C", 2)]
    assert [info.average_index for info in infos] == [0] * 6
    # chunk times are the first and last scan times in the block
    assert infos[0].start_time == T0 + SECOND
    assert infos[0].end_time == T0 + 3 * SECOND
    assert infos[1].start_time == T0 + 4 * SECOND
    assert infos[1].end_time == T0 + 5 * SECOND
    assert infos[0].filter == {"polarity": "A"}


def test_scan_count_counts_only_scans_passing_the_base_filter():
    scans = [
        Scan(1, scan="mode", polarity="1"),
        Scan(2, scan="mode", polarity="-1"),
        Scan(3, scan="mode", polarity="1"),
        Scan(4, scan="mode", polarity="1"),
        Scan(5, scan="mode", polarity="1"),
    ]
    handler = StubHandler(scans)
    infos, _ = FileSpectrumInfo.infosFromNumInterval(
        [path("f0", handler)], 2, {"polarity": "1"}, {},
        (T0, T0 + TEN), ("scan",))

    assert [info.scan_num for info in infos] == [2, 2]
    assert infos[0].filter == {"polarity": "1", "scan": "mode"}
    assert infos[0].start_time == T0 + SECOND
    assert infos[0].end_time == T0 + 3 * SECOND
    assert infos[1].start_time == T0 + 4 * SECOND
    assert infos[1].end_time == T0 + 5 * SECOND


def test_runs_continue_across_files_and_pieces_are_contiguous():
    file0 = StubHandler([Scan(1, polarity="A"), Scan(2, polarity="A")])
    file1 = StubHandler([Scan(10, polarity="A"), Scan(11, polarity="A")])
    paths = [path("f0", file0), path("f1", file1)]
    infos, _ = FileSpectrumInfo.infosFromNumInterval(
        paths, 3, {}, {}, (T0, T0 + 20 * SECOND), ("polarity",))

    assert [(info.path, info.average_index, info.scan_num) for info in infos] == [
        ("Thermo:C:/data/f0.raw", 0, 2),
        ("Thermo:C:/data/f1.raw", 1, 1),
        ("Thermo:C:/data/f1.raw", 0, 1),
    ]
    assert infos[0].start_time == infos[1].start_time == T0 + SECOND
    assert infos[0].end_time == infos[1].end_time == T0 + 10 * SECOND
    assert infos[2].start_time == T0 + 11 * SECOND
    assert infos[2].end_time == T0 + 11 * SECOND
    assert file0.closed == file1.closed == 1


def test_runs_are_not_merged_across_a_filtered_file_boundary():
    file0 = StubHandler([Scan(1, polarity="A"), Scan(2, polarity="A")])
    file1 = StubHandler([Scan(5, polarity="B"), Scan(6, polarity="B")])
    file2 = StubHandler([Scan(10, polarity="A"), Scan(11, polarity="A")])
    paths = [path("f0", file0), path("f1", file1), path("f2", file2)]
    infos, _ = FileSpectrumInfo.infosFromNumInterval(
        paths, 3, {"polarity": "A"}, {}, (T0, T0 + 20 * SECOND),
        ("polarity",))

    assert [(info.path, info.scan_num) for info in infos] == [
        ("Thermo:C:/data/f0.raw", 2),
        ("Thermo:C:/data/f2.raw", 2),
    ]


def test_multiple_matching_settings_combine_with_and():
    scans = [
        Scan(1, polarity="1", mass="50-750"),
        Scan(2, polarity="1", mass="50-750"),
        Scan(3, polarity="1", mass="50-1000"),
        Scan(4, polarity="-1", mass="50-750"),
    ]
    handler = StubHandler(scans)
    infos, _ = FileSpectrumInfo.infosFromNumInterval(
        [path("f0", handler)], 10, {}, {}, (T0, T0 + TEN),
        ("polarity", "mass"))

    assert [info.scan_num for info in infos] == [2, 1, 1]
    assert [info.filter for info in infos] == [
        {"polarity": "1", "mass": "50-750"},
        {"polarity": "1", "mass": "50-1000"},
        {"polarity": "-1", "mass": "50-750"},
    ]


def test_whole_scan_filter_uses_full_string_without_sid_parsing():
    one = "FTMS + p ESI sid=1 Full ms [50-750]"
    two = "FTMS + p ESI sid=2 Full ms [50-750]"
    scans = [
        Scan(1, string=one, polarity="1"),
        Scan(2, string=one, polarity="1"),
        Scan(3, string=two, polarity="1"),
    ]
    handler = StubHandler(scans)
    infos, _ = FileSpectrumInfo.infosFromNumInterval(
        [path("f0", handler)], 10, {}, {}, (T0, T0 + TEN), ("string",))

    assert [info.filter["string"] for info in infos] == [one, two]
    assert [info.scan_num for info in infos] == [2, 1]


def test_no_matching_setting_keeps_the_legacy_rows_and_times():
    scans = [Scan(1, polarity="A"), Scan(2, polarity="B")]
    handler = StubHandler(scans)
    period_list = periods((T0, T0 + TEN))
    infos, dropped = FileSpectrumInfo.infosFromPeriods(
        [path("f0", handler)], {}, {}, period_list)

    assert dropped == 0
    assert len(infos) == 1
    assert infos[0].start_time == T0
    assert infos[0].end_time == T0 + TEN
    assert infos[0].filter == {}
    assert infos[0].scan_num == 2


def test_preview_counts_follow_the_active_mode():
    scans = [Scan(i, polarity="A") for i in range(1, 6)]
    scans += [Scan(10 + i, polarity="B") for i in range(1, 6)]
    scans += [Scan(20 + i, polarity="C") for i in range(1, 6)]
    handler = StubHandler(scans)
    paths = [path("f0", handler)]

    time_rows = preview_matching_settings(
        paths, {}, {}, ("polarity",), mode="time",
        periods=periods((T0, T0 + TEN), (T0 + TEN, T0 + 20 * SECOND),
                        (T0 + 20 * SECOND, T0 + 30 * SECOND)))
    assert [(row.settings, row.scan_num, row.spectrum_num)
            for row in time_rows] == [
        ({"polarity": "A"}, 5, 1),
        ({"polarity": "B"}, 5, 1),
        ({"polarity": "C"}, 5, 1),
    ]

    # Same sequence with N=3: per-run ceilings 2 per setting.
    count_rows = preview_matching_settings(
        paths, {}, {}, ("polarity",), mode="count",
        time_range=(T0, T0 + 30 * SECOND), N=3)
    assert [(row.settings, row.scan_num, row.spectrum_num)
            for row in count_rows] == [
        ({"polarity": "A"}, 5, 2),
        ({"polarity": "B"}, 5, 2),
        ({"polarity": "C"}, 5, 2),
    ]

    # Custom scan-number periods count surviving runs per period too.
    num_rows = preview_matching_settings(
        paths, {}, {}, ("polarity",), mode="time",
        periods=[PeriodItem(start_num=0, stop_num=3),
                 PeriodItem(start_num=3, stop_num=8),
                 PeriodItem(start_num=8, stop_num=15)])
    assert [(row.settings, row.scan_num, row.spectrum_num)
            for row in num_rows] == [
        ({"polarity": "A"}, 5, 2),
        ({"polarity": "B"}, 5, 2),
        ({"polarity": "C"}, 5, 1),
    ]


def test_preview_handles_an_empty_time_range():
    scans = [Scan(1, polarity="A")]
    paths = [path("f0", StubHandler(scans))]

    assert preview_matching_settings(
        paths, {}, {}, ("polarity",), mode="time",
        time_range=(T0 + TEN, T0), interval=timedelta(minutes=5)) == []
