# workers.py — Threading utilities for heavy operations.
#
# Provides a simple Worker class that runs a function in a QThread and
# emits signals on completion, progress, or error. Used for:
# - Re-encryption (set/remove password)
# - Statistics calculation
# - Search index rebuild
# - AI assistant calls

import logging
from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


class Worker(QThread):
    """
    Run a function in a background thread.

    Signals:
        finished(result)  — emitted with the function's return value
        error(str)        — emitted with the exception message on failure
        progress(str)     — optional status updates (call worker.report_progress)
    """

    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    progress = pyqtSignal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._result = None

    def run(self):
        try:
            logger.debug("Worker started: %s", self._fn.__name__)
            self._result = self._fn(*self._args, **self._kwargs)
            self.finished.emit(self._result)
        except Exception as e:
            logger.exception("Worker failed: %s", self._fn.__name__)
            self.error.emit(str(e))

    @property
    def result(self):
        return self._result
