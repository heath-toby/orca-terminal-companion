"""Watching part of a terminal and reporting when it changes.

Fenrir calls these live regions, and in a terminal they answer a question
autoread cannot: "tell me when *that bit* changes, and nothing else". The
build percentage on the last line, the connection count in a status bar,
the clock in the corner of a full-screen program -- all things a reader
wants told about without hearing the rest of the screen.

A region is a rectangle of the character grid: a range of lines, and
optionally a range of columns within them. Both ends are inclusive,
because that is how a reader describes what they want ("lines 3 to 5"),
and both are clamped when read, so a region outlasting a resize reports
what is still there rather than raising.

Stateful but pure: no Orca, no AT-SPI, no display.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


def new_lines(previous: list[str], current: list[str]) -> list[str]:
    """The lines of ``current`` that were not in ``previous``, in order.

    Compared as a **multiset**, not by position, and this is the whole
    point. A terminal region scrolls: when one line is added at the bottom,
    every line above it shifts up, so a positional diff reports the entire
    region as changed. Asking instead "which lines are here that were not
    here before" reports only the line that genuinely arrived.

    Duplicates are counted rather than collapsed, so output that really
    does repeat a line is reported again.
    """

    remaining = Counter(previous)
    added: list[str] = []
    for line in current:
        if remaining.get(line, 0) > 0:
            remaining[line] -= 1
        else:
            added.append(line)
    return added


def line_index_for_offset(text: str, offset: int) -> int:
    """Which line of ``text`` the character at ``offset`` falls on, from 0.

    Flat review reports a position as an offset into the accessible's text,
    while a region is addressed by line. Counting the newlines before the
    offset converts one to the other. An offset past the end lands on the
    last line rather than raising, because a region marked a moment ago
    should survive the screen having moved on.
    """

    if offset <= 0 or not text:
        return 0
    return text.count("\n", 0, min(offset, len(text)))


def region_from_marks(name: str, first: int, second: int) -> "Region":
    """A whole-width region spanning two marked lines, in either order.

    Marking bottom-up is as natural as top-down when you are moving a
    review cursor, so the two marks are sorted rather than trusted.
    """

    return Region(name, min(first, second), max(first, second))


def describe_span(first: int, second: int) -> str:
    """How to name a region spanning two marked lines, for speech."""

    low, high = min(first, second), max(first, second)
    if low == high:
        return f"line {low + 1}"
    return f"lines {low + 1} to {high + 1}"


@dataclass(frozen=True)
class Region:
    """A rectangle of a terminal's character grid, inclusive at both ends.

    ``last_line`` of -1 means "the last line there is", which is what makes
    a status line at the bottom of the screen watchable without knowing how
    tall the terminal is.
    """

    name: str
    first_line: int
    last_line: int
    first_column: int = 0
    last_column: int = -1

    def extract(self, lines: list[str]) -> str:
        """The region's current text, joined with newlines.

        Out-of-range coordinates are clamped rather than refused: a region
        set up when the window was taller should still report the part of
        itself that exists.
        """

        if not lines:
            return ""
        last_line = len(lines) - 1 if self.last_line < 0 else min(self.last_line, len(lines) - 1)
        first_line = max(0, min(self.first_line, last_line))
        out = []
        for line in lines[first_line:last_line + 1]:
            end = len(line) if self.last_column < 0 else min(self.last_column + 1, len(line))
            start = max(0, min(self.first_column, end))
            out.append(line[start:end])
        return "\n".join(out)

    def describe(self) -> str:
        """How to tell the reader what this region covers."""

        if self.first_line == self.last_line:
            where = f"line {self.first_line + 1}"
        elif self.last_line < 0:
            where = f"line {self.first_line + 1} to the end"
        else:
            where = f"lines {self.first_line + 1} to {self.last_line + 1}"
        if self.first_column == 0 and self.last_column < 0:
            return f"{self.name}: {where}"
        if self.first_column == self.last_column:
            return f"{self.name}: {where}, column {self.first_column + 1}"
        columns = (
            f"columns {self.first_column + 1} to the end"
            if self.last_column < 0
            else f"columns {self.first_column + 1} to {self.last_column + 1}"
        )
        return f"{self.name}: {where}, {columns}"


@dataclass
class RegionSet:
    """The regions being watched, and what they last said."""

    regions: dict[str, Region] = field(default_factory=dict)
    #: The lines each region held when last checked, for the multiset diff.
    _last: dict[str, list[str]] = field(default_factory=dict, repr=False)

    def add(self, region: Region, lines: list[str] | None = None) -> None:
        """Start watching ``region``.

        The current text is recorded straight away when ``lines`` is given,
        so that marking a region does not immediately report it as changed.
        """

        self.regions[region.name] = region
        text = region.extract(lines) if lines else ""
        self._last[region.name] = text.split("\n") if text else []

    def remove(self, name: str) -> bool:
        """Stop watching the named region. True if there was one."""

        self._last.pop(name, None)
        return self.regions.pop(name, None) is not None

    def clear(self) -> None:
        """Stop watching everything."""

        self.regions.clear()
        self._last.clear()

    def names(self) -> list[str]:
        """The watched regions' names, in the order they were added."""

        return list(self.regions)

    def describe_all(self) -> list[str]:
        """One description per watched region, for reading the list out."""

        return [region.describe() for region in self.regions.values()]

    def changes(self, lines: list[str]) -> list[tuple[str, list[str]]]:
        """``(name, the lines that are new)`` for every region that changed.

        Only the new lines, not the region's whole text. A region covering
        the content area of a screen is tens of lines; re-speaking all of
        them because one arrived is no use to anybody.

        A region is omitted entirely when nothing is new. A region that has
        become empty, having had something in it, is reported with an
        **empty list** -- something vanishing from a status line is news.
        So callers must test membership, not the truthiness of the lines.
        """

        changed: list[tuple[str, list[str]]] = []
        for name, region in self.regions.items():
            current = region.extract(lines).split("\n") if region.extract(lines) else []
            previous = self._last.get(name, [])
            if current == previous:
                continue
            self._last[name] = current
            if not current:
                changed.append((name, []))
                continue
            added = new_lines(previous, current)
            if added:
                changed.append((name, added))
        return changed
