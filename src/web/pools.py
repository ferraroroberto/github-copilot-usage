"""Named thread pools, one per class of blocking work, so a slow call cannot starve an unrelated one.

Each is a ``TimedExecutor``: a request that waits on it has the queue and worker time reported in its
``Server-Timing`` header under the pool's name.
"""

from __future__ import annotations

from src.request_timing import TimedExecutor

# Snapshot rebuilds and cache wipes. Both take the store's build lock, so at most one runs at a time; the
# second worker lets a queued wipe wait on that lock without holding up a build that has not started.
HEAVY_READ = TimedExecutor("heavy-read", 2)

# Settings, Data structure: reads the structure of the app's own SQLite files, apart from the rebuilds so
# opening Settings never waits on one.
SCHEMA = TimedExecutor("schema", 1)

# The app password check: a salted hash at 200k iterations, a third of a second of CPU per sign-in, kept
# off the serving loop and one at a time so a guessing run cannot occupy every worker.
AUTH = TimedExecutor("auth", 1)
