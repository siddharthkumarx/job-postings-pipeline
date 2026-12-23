"""Loaded by every Python the workflow starts: `python -m jobpipe.schedule` and
`python -m jobpipe.deliver` get the storm's clock before they import the date classes. The
pipeline itself is set up by entry.py."""

import os
import sys

if os.environ.get("STORM_CLOCK") and {"jobpipe.schedule", "jobpipe.deliver"} & set(
    getattr(sys, "orig_argv", [])
):
    import datetime as _dt

    import clock

    _dt.datetime = clock.StormDatetime  # type: ignore[misc]
