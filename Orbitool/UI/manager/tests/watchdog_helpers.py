"""Picklable pool callables for the watchdog tests.

A spawn child imports this small module by name, so it must stay free of the
test module's Qt/pytest imports.
"""

import os
import time


def exit_initializer(*args):
    """A pool initializer that dies before any item can run."""
    os._exit(3)


def slow_probe(*args):
    """A readiness probe that never answers within the test's timeout."""
    time.sleep(10)
    return None


def measured_probe(working_set, *args):
    """A readiness probe that answers with a known working set."""
    return os.getpid(), None, working_set
