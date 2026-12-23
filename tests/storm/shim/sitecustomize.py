"""Loaded by every Python the workflow starts: `python -m jobpipe.schedule` gets the storm's
clock before it imports the date classes. The pipeline itself is set up by entry.py."""

import os
import sys

if os.environ.get("STORM_CLOCK") and "jobpipe.schedule" in getattr(sys, "orig_argv", []):
    import datetime as _dt

    import clock

    _dt.datetime = clock.StormDatetime  # type: ignore[misc]
