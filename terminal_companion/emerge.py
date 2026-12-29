"""Following Portage's jobs line.

With ``--jobs``, emerge keeps one status line and rewrites it in place::

    >>> Jobs: 2 of 5 complete, 1 running, 1 merge wait      Load avg: 0.5, 0.5, 0.7

The format is Portage's own (``_emerge/JobStatusDisplay.py``): a count
complete out of a total, then -- each only when it is not zero -- how many
are running, how many have failed, and how many are built and waiting
their turn to be merged.

Read aloud, that line is a sentence of numbers every two seconds. What it
*means* is four kinds of event, and each is a count going up: a job
started, a job is built and waiting, a job completed, a job failed. This
module turns two readings of the line into those events, and the reader
turns the events into sounds.

Pure: no Orca, no AT-SPI, no display.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_JOBS = re.compile(
    r"\bJobs:\s*(?P<done>\d+)\s+of\s+(?P<total>\d+)\s+complete"
    r"(?:,\s*(?P<running>\d+)\s+running)?"
    r"(?:,\s*(?P<failed>\d+)\s+failed)?"
    r"(?:,\s*(?P<waiting>\d+)\s+merge wait)?"
)

STARTED = "started"
WAITING = "waiting"
DONE = "done"
FAILED = "failed"

#: The most events of one kind reported from a single reading. Portage
#: redraws at most every two seconds, so several jobs can move at once;
#: beyond a couple, more of the same sound says nothing more.
MAX_PER_KIND = 2


@dataclass(frozen=True)
class Jobs:
    """One reading of the jobs line."""

    done: int
    total: int
    running: int = 0
    failed: int = 0
    waiting: int = 0

    @property
    def fraction(self) -> float:
        return 0.0 if self.total <= 0 else min(1.0, self.done / self.total)


def parse_jobs(line: str) -> Jobs | None:
    """The jobs line's counts, or None if this is not one."""

    match = _JOBS.search(line)
    if match is None:
        return None
    count = {k: int(v) if v else 0 for k, v in match.groupdict().items()}
    return Jobs(count["done"], count["total"], count["running"],
                count["failed"], count["waiting"])


@dataclass
class EmergeTracker:
    """Turns successive readings of the jobs line into events."""

    _last: Jobs | None = field(default=None, repr=False)
    _spoken_quarter: int = field(default=0, repr=False)
    #: The most jobs ever seen to have begun. See :meth:`update`.
    _begun: int = field(default=0, repr=False)

    def reset(self) -> None:
        self._last = None
        self._spoken_quarter = 0
        self._begun = 0

    @staticmethod
    def _begun_in(jobs: Jobs) -> int:
        return min(jobs.total, jobs.done + jobs.failed + jobs.running + jobs.waiting)

    def update(self, jobs: Jobs) -> tuple[list[str], str]:
        """The events since the last reading, and anything worth saying.

        Events come in the order they are best heard: a completion before
        the start it makes room for. The text is a count at each quarter
        of the whole merge, and any failure -- a failure is the one thing
        here that should never be left to a sound alone.
        """

        last = self._last
        if last is None or jobs.total != last.total or jobs.done < last.done:
            # A new merge. One that is already under way when first seen
            # is taken as it stands: its history did not just happen.
            last = Jobs(0, jobs.total) if jobs.done == 0 else jobs
            self._spoken_quarter = int(last.fraction * 4)
            self._begun = self._begun_in(last)
        self._last = jobs

        events: list[str] = []

        def add(kind: str, count: int) -> None:
            events.extend([kind] * max(0, min(count, MAX_PER_KIND)))

        newly_failed = jobs.failed - last.failed
        newly_done = jobs.done - last.done
        add(FAILED, newly_failed)
        add(DONE, newly_done)
        # A job that left the queue was merged; only growth is news.
        newly_waiting = jobs.waiting - last.waiting
        add(WAITING, newly_waiting)
        # Portage does not count starts, and they cannot be read off
        # "running": a job that completes as another begins leaves it
        # unchanged. What can be counted is how many jobs have *begun* --
        # every job is running, waiting, complete or failed once it has --
        # and that only ever grows, so each new high is a start.
        #
        # It is a high-water mark, not a difference, because Portage does
        # not update the line all at once. It redraws the moment the
        # complete count changes and corrects "running" a moment later, so
        # for one reading a finished job is counted twice. The mark turns
        # that into a start announced slightly early rather than a start
        # that never happened; capping at the total keeps the last jobs of
        # a merge from announcing starts there are no jobs left to make.
        begun = self._begun_in(jobs)
        add(STARTED, begun - self._begun)
        self._begun = max(self._begun, begun)

        said: list[str] = []
        if newly_failed > 0:
            said.append(f"{jobs.failed} failed")
        quarter = int(jobs.fraction * 4)
        if quarter > self._spoken_quarter:
            self._spoken_quarter = quarter
            said.append(f"{jobs.done} of {jobs.total} complete")
        return events, ", ".join(said)
