from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path as FilePath
from typing import Dict, Iterable, List, Optional, Tuple, TypedDict, Union

import numpy as np

from Orbitool.base import BaseRowStructure, BaseDatasetStructure, BaseStructure, JSONObject
from Orbitool.utils.readers import (DamagedScansByFile, SpectrumFilter,
                                    SkippedRawFileError, ThermoFile, reading,
                                    spectrum_filter)

from ..spectrum import spectrum
from .part_file import (generate_periods, generate_num_periods,
                        get_num_range_from_ranges)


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
    def infosFromNumInterval(cls, paths: List[Path], N: int, filter, stats_filter, timeRange):
        start_scan_num, stop_scan_num, total_scan_num = get_num_range_from_ranges(
            (p.getFileHandler() for p in paths), timeRange)
        periods = [PeriodItem(
            start_num=int(s), stop_num=int(e)
        ) for s, e in generate_num_periods(start_scan_num, stop_scan_num, N)]
        return cls.infosFromPeriods(paths, filter, stats_filter, periods)

    @classmethod
    def infosFromTimeInterval(cls, paths: List[Path], interval: timedelta, filter, stats_filter, timeRange):
        periods = [PeriodItem(
            start_time=s, end_time=e
        ) for s, e in generate_periods(timeRange[0], timeRange[1], interval)]
        return cls.infosFromPeriods(paths, filter, stats_filter, periods)

    @classmethod
    def infosFromPeriods(cls, paths: List[Path], filter, stats_filter, periods: List[PeriodItem]):
        """Windows for every period a file covers, and how many periods were dropped.

        A window is kept even when only some of its scans pass the filters: it still
        averages to something, on the scans that survive. A period whose files
        contribute no surviving scan at all could only produce an empty spectrum -- a
        row that fails when clicked -- so it is left out instead, and counted in the
        returned number so the caller can report it.

        `average_index` numbers a period's kept pieces from 0, so a period whose first
        file was dropped still reads as the start of its row.
        """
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
                        info = cls(
                            start_time=time_range[0], end_time=time_range[1], path=path.path,
                            filter=filter, stats_filter=stats_filter, average_index=kept_in_period)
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
                        path=path.path, filter=filter, stats_filter=stats_filter, average_index=0)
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


class LastReader(TypedDict):
    path: str
    reader: ThermoFile
