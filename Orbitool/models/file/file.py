from datetime import datetime, timedelta
from enum import Enum
from math import ceil
from pathlib import Path as FilePath
from typing import (Any, Dict, Iterable, List, Mapping, NamedTuple, Optional,
                    Sequence, Tuple, TypedDict, Union)

import numpy as np

from Orbitool.base import BaseRowStructure, BaseDatasetStructure, BaseStructure, JSONObject
from Orbitool.utils.readers import (DamagedScansByFile, SpectrumFilter,
                                    SkippedRawFileError, ThermoFile, reading,
                                    spectrum_filter)

from ..spectrum import spectrum
from .part_file import (generate_periods, generate_num_periods,
                        get_num_range_from_ranges)

MATCHING_SETTING_ORDER = ("string", "polarity", "mass", "CiD", "scan")


def scan_settings_text(filter: Mapping[str, str]) -> str:
    """Display text for a Spectrum's effective filter: `key=value` joined by ` + `,
    or the full filter string for `whole scan filter` (no SID extraction)."""
    if not filter:
        return ""
    if "string" in filter:
        return str(filter["string"])
    return " + ".join(f"{key}={filter[key]}"
                      for key in MATCHING_SETTING_ORDER if key in filter)


def _effective_filter(base_filter: Mapping[str, str],
                      matching_settings: Sequence[str],
                      settings: Tuple[Any, ...]) -> Dict[str, str]:
    effective = dict(base_filter)
    for key, value in zip(matching_settings, settings):
        effective[key] = value
    return effective


def _scan_keys(base_filter: Mapping[str, str],
               matching_settings: Sequence[str]) -> Tuple[str, ...]:
    return tuple(dict.fromkeys([*base_filter.keys(), *matching_settings]))


def _scan_passes(scan_filter: Mapping[str, str], stats, base_filter,
                 stats_filter) -> bool:
    if not spectrum_filter.filter_match(scan_filter, base_filter):
        return False
    if stats_filter and not spectrum_filter.stats_match(stats, stats_filter):
        return False
    return True


class _ScanRecord(NamedTuple):
    path_index: int
    time: datetime
    settings: Tuple[Any, ...]
    passes: bool


class SplitPreviewRow(NamedTuple):
    settings: Dict[str, str]
    scan_num: int
    spectrum_num: int


def _close_handler(handler):
    close = getattr(handler, "close", None)
    if close is not None:
        close()


def _count_matching_scans(handler, start: datetime, end: datetime,
                          base_filter, stats_filter) -> int:
    iterate = getattr(handler, "iter_scan_headers", None)
    if iterate is None:
        return -1
    keys = tuple(base_filter.keys())
    count = 0
    for _, scan_filter, stats in iterate(
            start, end, keys, bool(stats_filter)):
        if _scan_passes(scan_filter, stats, base_filter, stats_filter):
            count += 1
    return count


def _iter_path_scans(paths: List["Path"], start: datetime, end: datetime,
                     keys: Tuple[str, ...], with_stats: bool,
                     base_filter, stats_filter,
                     matching_settings: Sequence[str]) -> Iterable[_ScanRecord]:
    for path_index, path in enumerate(paths):
        handler = path.getFileHandler()
        try:
            for time, scan_filter, stats in handler.iter_scan_headers(
                    start, end, keys, with_stats):
                settings = tuple(scan_filter.get(key)
                                 for key in matching_settings)
                yield _ScanRecord(
                    path_index, time, settings,
                    _scan_passes(scan_filter, stats,
                                 base_filter, stats_filter))
        finally:
            _close_handler(handler)


def _all_path_scans(paths: List["Path"], base_filter, stats_filter,
                    matching_settings: Sequence[str]) -> List[_ScanRecord]:
    keys = _scan_keys(base_filter, matching_settings)
    with_stats = bool(stats_filter)
    records: List[_ScanRecord] = []
    for path_index, path in enumerate(paths):
        handler = path.getFileHandler()
        try:
            start = getattr(handler, "startDatetime", datetime.min)
            end = getattr(handler, "endDatetime", datetime.max)
            for time, scan_filter, stats in handler.iter_scan_headers(
                    start, end, keys, with_stats):
                settings = tuple(scan_filter.get(key)
                                 for key in matching_settings)
                records.append(_ScanRecord(
                    path_index, time, settings,
                    _scan_passes(scan_filter, stats,
                                 base_filter, stats_filter)))
        finally:
            _close_handler(handler)
    return records


def _group_runs(records) -> List[Tuple[Tuple[Any, ...], List[_ScanRecord]]]:
    runs = []
    for record in records:
        if not runs or runs[-1][0] != record.settings:
            runs.append((record.settings, [record]))
        else:
            runs[-1][1].append(record)
    return runs


def _collect_period_scans(paths: List["Path"], periods: List["PeriodItem"],
                          base_filter, stats_filter,
                          matching_settings: Sequence[str]):
    keys = _scan_keys(base_filter, matching_settings)
    with_stats = bool(stats_filter)
    buckets: List[List[_ScanRecord]] = [[] for _ in periods]
    intersects = [False] * len(periods)
    for path_index, path in enumerate(paths):
        handler = path.getFileHandler()
        try:
            file_start = getattr(handler, "startDatetime", None)
            file_end = getattr(handler, "endDatetime", None)
            for period_index, period in enumerate(periods):
                if not period.use_time():
                    continue
                if file_start is not None and file_end is not None:
                    if not (period.start_time < file_end
                            and period.end_time > file_start):
                        continue
                intersects[period_index] = True
                for time, scan_filter, stats in handler.iter_scan_headers(
                        period.start_time, period.end_time, keys, with_stats):
                    settings = tuple(scan_filter.get(key)
                                     for key in matching_settings)
                    buckets[period_index].append(_ScanRecord(
                        path_index, time, settings,
                        _scan_passes(scan_filter, stats,
                                     base_filter, stats_filter)))
        finally:
            _close_handler(handler)
    return buckets, intersects


class PATH_TYPE(str, Enum):
    THERMO = "Thermo"
    HDF5 = "HDF5"


class CrossedScanTimeError(SkippedRawFileError):
    """A `.RAW` whose scan-time window contains one already in the list."""


class Path(BaseRowStructure):
    path: str
    createDatetime: datetime
    startDatetime: datetime
    endDatetime: datetime
    scanNum: int = -1

    def getFileHandler(self):
        typ, path = self.path.split(":", 1)
        match typ:
            case PATH_TYPE.THERMO.value:
                return ThermoFile(path)
        assert False

    @classmethod
    def fromThermoFile(cls, filepath) -> Tuple["Path", List[SpectrumFilter]]:
        """Read header and filters, then release the reader."""
        handler = ThermoFile(filepath)
        try:
            with reading("the reader cannot list the file's scan filters",
                         ValueError, TypeError):
                filters = handler.getUniqueFilters()
            return cls(
                path=f"{PATH_TYPE.THERMO.value}:{filepath}",
                createDatetime=handler.creationDatetime,
                startDatetime=handler.startDatetime,
                endDatetime=handler.endDatetime,
                scanNum=handler.totalScanNum
            ), filters
        finally:
            handler.close()

    def get_show_name(self):
        typ, path = self.path.split(":", 1)
        match typ:
            case PATH_TYPE.THERMO.value:
                return FilePath(path).stem


class PathList(BaseDatasetStructure):
    paths: List[Path] = []

    def _crossed(self, start: datetime, end: datetime) -> Tuple[bool, str]:
        for path in self.paths:
            if start < path.startDatetime and path.endDatetime < end:
                return True, path.path
        return False, None

    @property
    def timeRange(self):
        if not self.paths:
            return None, None
        it = iter(self.paths)
        f = next(it)
        start, end = f.startDatetime, f.endDatetime
        for f in it:
            if f.startDatetime < start:
                start = f.startDatetime
            if f.endDatetime > end:
                end = f.endDatetime
        return start, end

    def addThermoFile(self, filepath) -> Tuple[Path, List[SpectrumFilter]]:
        """Read a `.RAW` completely, then append it with its distinct filters."""
        path, filters = Path.fromThermoFile(filepath)

        crossed, crossed_file = self._crossed(
            path.startDatetime, path.endDatetime)
        if crossed:
            raise CrossedScanTimeError(
                f'file "{filepath}" and "{crossed_file}" have crossed scan time')

        self.paths.append(path)
        return path, filters

    def _addPath(self, p: Path):
        self.paths.append(p)

    def rmPath(self, indexes: Union[int, Iterable[int]]):
        if isinstance(indexes, int):
            indexes = (indexes, )
        indexes = np.unique(indexes)[::-1]
        return list(map(self.paths.pop, indexes))

    def subList(self, indexes: Union[int, Iterable[int]]):
        if isinstance(indexes, int):
            indexes = (indexes,)
        indexes = np.unique(indexes)
        sub_list = PathList()
        for index in indexes:
            sub_list._addPath(self.paths[index])
        return sub_list

    def sort(self):
        self.paths.sort(key=lambda f: f.createDatetime)

    def clear(self):
        self.paths.clear()

    def __iter__(self):
        return iter(self.paths)

    def __len__(self):
        return len(self.paths)


base_dt = datetime(1, 1, 1)


class PeriodItem(BaseRowStructure):
    start_time: datetime = base_dt
    end_time: datetime = base_dt
    start_num: int = -1
    stop_num: int = -1

    def use_time(self):
        return self.start_num == -1

    def length(self):
        return self.use_time() and (self.end_time - self.start_time) or (self.stop_num - self.start_num)


class FileSpectrumInfo(spectrum.SpectrumInfo):
    path: str
    filter: JSONObject = {}
    stats_filter: JSONObject = {}

    # index from 0, 1, 2, 3... with different times together to make up a whole spectrum
    average_index: int

    @classmethod
    def infosFromNumInterval(cls, paths: List[Path], N: int, filter, stats_filter,
                             timeRange, matching_settings: Sequence[str] = ()):
        matching_settings = tuple(matching_settings)
        if matching_settings:
            return cls._infosFromNumIntervalMatching(
                paths, N, filter or {}, stats_filter or {}, timeRange,
                matching_settings)
        start_scan_num, stop_scan_num, total_scan_num = get_num_range_from_ranges(
            (p.getFileHandler() for p in paths), timeRange)
        periods = [PeriodItem(
            start_num=int(s), stop_num=int(e)
        ) for s, e in generate_num_periods(start_scan_num, stop_scan_num, N)]
        return cls.infosFromPeriods(paths, filter, stats_filter, periods)

    @classmethod
    def infosFromTimeInterval(cls, paths: List[Path], interval: timedelta, filter,
                              stats_filter, timeRange,
                              matching_settings: Sequence[str] = ()):
        periods = [PeriodItem(
            start_time=s, end_time=e
        ) for s, e in generate_periods(timeRange[0], timeRange[1], interval)]
        return cls.infosFromPeriods(
            paths, filter, stats_filter, periods, matching_settings)

    @classmethod
    def _append_pieces(cls, results, paths, base_filter, stats_filter,
                       matching_settings, settings, start, end, records):
        effective = _effective_filter(base_filter, matching_settings, settings)
        counts: Dict[int, int] = {}
        for record in records:
            counts[record.path_index] = counts.get(record.path_index, 0) + 1
        for average_index, path_index in enumerate(sorted(counts)):
            results.append(cls(
                start_time=start, end_time=end,
                scan_num=counts[path_index],
                path=paths[path_index].path, filter=effective,
                stats_filter=stats_filter, average_index=average_index))

    @classmethod
    def _infosFromNumIntervalMatching(cls, paths: List[Path], N: int,
                                      filter, stats_filter, timeRange,
                                      matching_settings: Sequence[str]):
        filter = filter or {}
        stats_filter = stats_filter or {}
        assert N > 0
        results: List[cls] = []
        keys = _scan_keys(filter, matching_settings)
        with_stats = bool(stats_filter)

        def emit_chunk(settings, chunk):
            if chunk:
                cls._append_pieces(
                    results, paths, filter, stats_filter, matching_settings,
                    settings, chunk[0].time, chunk[-1].time, chunk)

        current_settings: Optional[Tuple[Any, ...]] = None
        current_chunk: List[_ScanRecord] = []
        for record in _iter_path_scans(
                paths, timeRange[0], timeRange[1], keys, with_stats,
                filter, stats_filter, matching_settings):
            if current_settings is None or record.settings != current_settings:
                if current_settings is not None:
                    emit_chunk(current_settings, current_chunk)
                current_settings = record.settings
                current_chunk = []
            if record.passes:
                current_chunk.append(record)
                if len(current_chunk) >= N:
                    emit_chunk(current_settings, current_chunk)
                    current_chunk = []
        if current_settings is not None:
            emit_chunk(current_settings, current_chunk)
        return results, 0

    @classmethod
    def _infosFromTimePeriodsMatching(cls, paths: List[Path], filter,
                                      stats_filter, periods: List[PeriodItem],
                                      matching_settings: Sequence[str]):
        filter = filter or {}
        stats_filter = stats_filter or {}
        results: List[cls] = []
        dropped = 0
        period_scans, intersects = _collect_period_scans(
            paths, periods, filter, stats_filter, matching_settings)
        for period, records, hit in zip(periods, period_scans, intersects):
            surviving = []
            for settings, run_records in _group_runs(records):
                passing = [record for record in run_records if record.passes]
                if passing:
                    surviving.append((settings, run_records[0].time, passing))
            if not surviving:
                if hit:
                    dropped += 1
                continue
            if len(surviving) == 1:
                bounds = [(period.start_time, period.end_time)]
            else:
                bounds = []
                for index, (_, first_time, _) in enumerate(surviving):
                    start = period.start_time if index == 0 else first_time
                    end = (period.end_time if index == len(surviving) - 1
                           else surviving[index + 1][1])
                    bounds.append((start, end))
            for (settings, _, passing), (start, end) in zip(surviving, bounds):
                cls._append_pieces(
                    results, paths, filter, stats_filter, matching_settings,
                    settings, start, end, passing)
        return results, dropped

    @classmethod
    def _infosFromNumPeriodsMatching(cls, paths: List[Path], filter,
                                     stats_filter, periods: List[PeriodItem],
                                     matching_settings: Sequence[str]):
        filter = filter or {}
        stats_filter = stats_filter or {}
        records = _all_path_scans(
            paths, filter, stats_filter, matching_settings)
        results: List[cls] = []
        dropped = 0
        for period in periods:
            selected = records[period.start_num:period.stop_num]
            if not selected:
                continue
            surviving = []
            for settings, run_records in _group_runs(selected):
                passing = [record for record in run_records if record.passes]
                if passing:
                    surviving.append((settings, passing))
            if not surviving:
                dropped += 1
                continue
            for settings, passing in surviving:
                cls._append_pieces(
                    results, paths, filter, stats_filter, matching_settings,
                    settings, passing[0].time, passing[-1].time, passing)
        return results, dropped

    @classmethod
    def infosFromPeriods(cls, paths: List[Path], filter, stats_filter,
                         periods: List[PeriodItem],
                         matching_settings: Sequence[str] = ()):
        """Windows for every period a file covers, and how many periods were dropped.

        A window is kept even when only some of its scans pass the filters: it still
        averages to something, on the scans that survive. A period whose files
        contribute no surviving scan at all could only produce an empty spectrum -- a
        row that fails when clicked -- so it is left out instead, and counted in the
        returned number so the caller can report it.

        `average_index` numbers a period's kept pieces from 0, so a period whose first
        file was dropped still reads as the start of its row.

        When `matching_settings` is non-empty, scans are split into Setting runs by
        those fields and each surviving run becomes its own Spectrum with its own
        sub-range and effective filter.
        """
        matching_settings = tuple(matching_settings)
        if matching_settings:
            if all(period.use_time() for period in periods):
                return cls._infosFromTimePeriodsMatching(
                    paths, filter, stats_filter, periods, matching_settings)
            if all(not period.use_time() for period in periods):
                return cls._infosFromNumPeriodsMatching(
                    paths, filter, stats_filter, periods, matching_settings)
            raise ValueError(
                "cannot mix time and scan-number periods with matching settings")

        filter = filter or {}
        stats_filter = stats_filter or {}
        results: List[cls] = []
        dropped = 0

        scan_num_sum = 0

        i = 0
        period = periods[i]
        kept_in_period = 0
        dropped_in_period = False

        generate_flag = False
        next_period_flag = False
        next_file_flag = False

        def close_period():
            # A period that dropped every piece it had loses its row; one kept piece
            # keeps it. Counted per period, not per file piece, because the list's rows
            # are periods.
            nonlocal kept_in_period, dropped_in_period, dropped
            if dropped_in_period and not kept_in_period:
                dropped += 1
            kept_in_period = 0
            dropped_in_period = False

        for path in paths:
            handler = path.getFileHandler()
            while not next_file_flag:
                if period.use_time():
                    match (period.start_time < handler.endDatetime, period.end_time > handler.startDatetime):
                        case (True, True):
                            time_range = (period.start_time, period.end_time)
                            generate_flag = True
                            next_period_flag = period.end_time <= handler.endDatetime
                            next_file_flag = not next_period_flag
                        case (False, True):
                            next_file_flag = True
                        case (True, False):
                            next_period_flag = True
                else:
                    match (period.start_num < scan_num_sum + handler.totalScanNum, period.stop_num > scan_num_sum):
                        case (True, True):
                            time_range = handler.scanNumRange2DatetimeRange(
                                (max(period.start_num - scan_num_sum, 0),
                                 min(period.stop_num - scan_num_sum, handler.totalScanNum - 1)))
                            generate_flag = True
                            next_period_flag = period.stop_num <= scan_num_sum + handler.totalScanNum
                            next_file_flag = period.stop_num >= scan_num_sum + handler.totalScanNum
                        case (False, True):
                            next_file_flag = True
                        case (True, False):
                            next_period_flag = True

                if generate_flag:
                    if handler.has_spectrum_in_time_range(
                            time_range[0], time_range[1], filter, stats_filter):
                        count = _count_matching_scans(
                            handler, time_range[0], time_range[1],
                            filter, stats_filter)
                        info = cls(
                            start_time=time_range[0], end_time=time_range[1],
                            scan_num=count, path=path.path,
                            filter=filter, stats_filter=stats_filter,
                            average_index=kept_in_period)
                        results.append(info)
                        kept_in_period += 1
                    else:
                        dropped_in_period = True

                if next_period_flag:
                    close_period()
                    i += 1
                    if i >= len(periods):
                        return results, dropped
                    period = periods[i]
                next_period_flag = False
                generate_flag = False
            next_file_flag = False

            scan_num_sum += handler.totalScanNum

        close_period()
        return results, dropped

    @classmethod
    def infosFromPath_withoutAveraging(cls, paths: List[Path], filter, stats_filter, timeRange):
        """One window per matching scan, and no dropped period: the filter is applied
        before each info is created, so nothing empty is ever built."""
        delta_time = timedelta(seconds=1)
        info_list: List[cls] = []
        for path in paths:
            handler = path.getFileHandler()
            creationTime = handler.creationDatetime
            for i in range(*handler.timeRange2ScanNumRange((timeRange[0] - creationTime, timeRange[1] - creationTime))):
                i_filter = handler.getSpectrumFilter(i)
                if spectrum_filter.filter_match(i_filter, filter):
                    if stats_filter:
                        i_stats = handler.get_spectrum_stats(i)
                        if not spectrum_filter.stats_match(i_stats, stats_filter):
                            continue
                    time = creationTime + handler.getSpectrumRetentionTime(i)
                    info = cls(
                        start_time=time - delta_time, end_time=time + delta_time,
                        scan_num=1, path=path.path, filter=filter,
                        stats_filter=stats_filter, average_index=0)
                    info_list.append(info)
        return info_list, 0

    def get_spectrum_from_info(self, rtol: float = 1e-6, with_minutes=False,
                               last_reader: Optional["LastReader"] = None, *,
                               damaged: DamagedScansByFile):
        """Read this window's spectrum.

        `damaged` is the record of the read pass this call belongs to, keyed by .RAW
        path: the scans this file cannot average are left out of the window and added
        under `self.path`, for the caller to report once the pass is over.
        """
        if last_reader and last_reader.get("path", None) == self.path:
            reader = last_reader["reader"]
        else:
            # The caller handed us the previous reader only so we could reuse it, so
            # it is being replaced here: release its file handle now instead of
            # waiting for garbage collection. Holding one costs about 11 MB of working
            # set and a few handles for a 15.8 MB .RAW, and nothing guarantees the
            # caller drops it soon -- the previous reader of another .RAW would
            # otherwise stay open for the rest of the read.
            if last_reader is not None:
                last_reader["reader"].close()
            origin, realpath = self.path.split(':', 1)
            if origin == PATH_TYPE.THERMO.value:
                reader = ThermoFile(realpath)
        # The reader hands back the scans it could not average. Only real findings are
        # filed: a file that merely read cleanly must never end up in the record, or it
        # would be reported as damaged for having been read.
        mz, intensity, damagedScans = reader.getAveragedSpectrumInTimeRange(
            self.start_time, self.end_time, rtol, self.filter, self.stats_filter)  # type: ignore
        if damagedScans:
            damaged.setdefault(self.path, {}).update(damagedScans)
        if mz is None:
            # Nothing was averaged, so no reader is handed back either.
            reader.close()
            return None, None
        if not with_minutes:
            return (mz, intensity), LastReader(path=self.path, reader=reader)
        minutes = min(self.end_time, reader.endDatetime) - \
            max(self.start_time, reader.startDatetime)
        return (mz, intensity, minutes.total_seconds() / 60), LastReader(path=self.path, reader=reader)


def preview_matching_settings(
        paths: List[Path], filter, stats_filter,
        matching_settings: Sequence[str], *, mode: str,
        time_range=None, interval: Optional[timedelta] = None,
        N: Optional[int] = None,
        periods: Optional[List[PeriodItem]] = None) -> List[SplitPreviewRow]:
    """Discovered matching-setting combinations with scan and Spectrum counts.

    Time mode counts surviving Period/boundary segments per combination; scan-count
    mode sums `ceil(passing scans in run / N)` over Setting runs.
    """
    matching_settings = tuple(matching_settings)
    if not matching_settings:
        return []
    filter = filter or {}
    stats_filter = stats_filter or {}
    combos: Dict[Tuple[Any, ...], List[Any]] = {}

    def entry(settings):
        item = combos.get(settings)
        if item is None:
            item = [{key: value for key, value
                     in zip(matching_settings, settings)}, 0, 0]
            combos[settings] = item
        return item

    if mode == "count":
        if N is None or N <= 0:
            raise ValueError("scan-count preview needs N > 0")
        keys = _scan_keys(filter, matching_settings)
        with_stats = bool(stats_filter)
        current_settings = None
        passing_count = 0

        def flush():
            nonlocal current_settings, passing_count
            if current_settings is None:
                return
            item = entry(current_settings)
            item[1] += passing_count
            if passing_count:
                item[2] += ceil(passing_count / N)
            current_settings = None
            passing_count = 0

        for record in _iter_path_scans(
                paths, time_range[0], time_range[1], keys, with_stats,
                filter, stats_filter, matching_settings):
            if current_settings is None or record.settings != current_settings:
                flush()
                current_settings = record.settings
            if record.passes:
                passing_count += 1
        flush()
    else:
        if periods is None:
            if time_range is None or interval is None:
                raise ValueError("time preview needs periods or time_range and interval")
            if time_range[0] >= time_range[1] or interval <= timedelta(0):
                periods = []
            else:
                periods = [PeriodItem(start_time=s, end_time=e)
                           for s, e in generate_periods(
                               time_range[0], time_range[1], interval)]

        def count_period(records):
            for settings, run_records in _group_runs(records):
                item = entry(settings)
                passing = [record for record in run_records if record.passes]
                if not passing:
                    continue
                item[1] += len(passing)
                item[2] += 1

        time_periods = [period for period in periods if period.use_time()]
        if time_periods:
            period_scans, _ = _collect_period_scans(
                paths, time_periods, filter, stats_filter, matching_settings)
            for records in period_scans:
                count_period(records)
        num_periods = [period for period in periods if not period.use_time()]
        if num_periods:
            all_records = _all_path_scans(
                paths, filter, stats_filter, matching_settings)
            for period in num_periods:
                count_period(all_records[period.start_num:period.stop_num])
    return [SplitPreviewRow(settings, scans, spectra)
            for settings, scans, spectra in combos.values()]


class LastReader(TypedDict):
    path: str
    reader: ThermoFile
