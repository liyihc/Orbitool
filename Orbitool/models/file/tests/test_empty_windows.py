"""The spectra list leaves out a period whose files contribute no surviving scan.

The emptiness question itself belongs to the reader
(`has_spectrum_in_time_range`); the stub handler answers it here. What is under test
is the period walk: which pieces survive, how `average_index` is renumbered, and how
many rows the build reports it dropped.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

from ..file import FileSpectrumInfo, PeriodItem

T0 = datetime(2024, 1, 1, 12)
HOUR = timedelta(hours=1)


class StubHandler:
    """A reader whose window has data exactly where `has_data` says so.

    `has_data` is a bool (the whole file) or {(start, end): bool} (per window).
    """

    def __init__(self, start, end, has_data=True):
        self.startDatetime = start
        self.endDatetime = end
        self.totalScanNum = 0
        self.has_data = has_data
        self.asked = []

    def has_spectrum_in_time_range(self, start, end, filter, stats_filter):
        self.asked.append((start, end, filter, stats_filter))
        if isinstance(self.has_data, dict):
            return self.has_data.get((start, end), False)
        return self.has_data


def path(name, handler):
    return SimpleNamespace(path=f"Thermo:C:/data/{name}.raw",
                           getFileHandler=lambda: handler)


def periods(*ranges):
    return [PeriodItem(start_time=start, end_time=end) for start, end in ranges]


def build(handlers, period_list, filter=None, stats_filter=None):
    return FileSpectrumInfo.infosFromPeriods(
        [path(f"f{i}", handler) for i, handler in enumerate(handlers)],
        filter or {}, stats_filter or {}, period_list)


def test_a_period_with_no_surviving_scan_is_not_listed():
    handler = StubHandler(T0, T0 + 2 * HOUR,
                          {(T0, T0 + HOUR): True, (T0 + HOUR, T0 + 2 * HOUR): False})

    infos, dropped = build([handler],
                           periods((T0, T0 + HOUR), (T0 + HOUR, T0 + 2 * HOUR)))

    assert [info.start_time for info in infos] == [T0]
    assert dropped == 1


def test_a_period_kept_on_a_later_file_starts_its_row():
    infos, dropped = build([StubHandler(T0, T0 + HOUR, False),
                            StubHandler(T0 + HOUR, T0 + 2 * HOUR, True)],
                           periods((T0, T0 + 2 * HOUR)))

    assert [(info.path, info.average_index) for info in infos] == [
        ("Thermo:C:/data/f1.raw", 0)]
    assert dropped == 0


def test_a_period_split_over_files_numbers_its_pieces():
    infos, dropped = build([StubHandler(T0, T0 + HOUR, True),
                            StubHandler(T0 + HOUR, T0 + 2 * HOUR, True)],
                           periods((T0, T0 + 2 * HOUR)))

    assert [info.average_index for info in infos] == [0, 1]
    assert dropped == 0


def test_a_period_empty_in_every_file_is_counted_once():
    infos, dropped = build([StubHandler(T0, T0 + HOUR, False),
                            StubHandler(T0 + HOUR, T0 + 2 * HOUR, False)],
                           periods((T0, T0 + 2 * HOUR)))

    assert infos == []
    assert dropped == 1


def test_the_stats_filter_reaches_the_reader():
    handler = StubHandler(T0, T0 + HOUR, False)
    stats = {"TIC": {"<=": 5.0}}

    infos, dropped = build([handler], periods((T0, T0 + HOUR)),
                           stats_filter=stats)

    assert handler.asked == [(T0, T0 + HOUR, {}, stats)]
    assert (infos, dropped) == ([], 1)
