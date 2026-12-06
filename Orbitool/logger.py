from dataclasses import dataclass
import logging
import logging.handlers
import sys
from paths import LOG_PATH


logLevel = "DEBUG"

formatter = logging.Formatter(
    "%(asctime)s -%(levelname)s- %(message)s")
_logger = logging.getLogger("Orbitool")
_logger.setLevel(logLevel)
# A windowed PyInstaller build has no stdout stream.  A StreamHandler bound to
# it would fail on the first record ('NoneType' object has no attribute
# 'write') and hide the error being logged, so attach it only when it exists.
if sys.stdout is not None:
    std_handler = logging.StreamHandler(sys.stdout)
    std_handler.setFormatter(formatter)
    _logger.addHandler(std_handler)
# Under pytest, skip the file log so the suite never appends to (or creates) the
# repository's log.txt.  pytest is imported before the app whenever the suite
# runs, so this check is reliable at import time.
if "pytest" not in sys.modules:
    log_file_handler = logging.handlers.TimedRotatingFileHandler(LOG_PATH, when="midnight", encoding='utf-8')
    log_file_handler.setFormatter(formatter)
    _logger.addHandler(log_file_handler)

@dataclass
class _Logger:
    logger: logging.Logger

    def _flog(self, TAG: str, content: str):
        return f"[{TAG}] {content}"

    def d(self, TAG: str, content: str):
        """
        10
        """
        self.logger.debug(self._flog(TAG, content))

    def i(self, TAG: str, content: str):
        """
        20
        """
        self.logger.info(self._flog(TAG, content))

    def w(self, TAG: str, content: str, exc_info=None):
        """
        30
        """
        self.logger.warning(self._flog(TAG, content), exc_info=exc_info)

    def error(self, TAG: str, content: str, exc_info=None):
        """
        40
        """
        self.logger.error(self._flog(TAG, content), exc_info=exc_info)

    def exception(self, TAG: str, content: str):
        """
        40
        """
        self.logger.exception(self._flog(TAG, content))

    def critical(self, TAG: str, content: str):
        """
        50
        """
        self.logger.critical(self._flog(TAG, content))

logger = _Logger(_logger)