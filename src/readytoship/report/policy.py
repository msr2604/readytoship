"""Exit codes: the contract with CI."""

from __future__ import annotations

from readytoship.core import Level, Report

OK = 0  # nothing at or above the fail-on level
FAILED = 1  # at least one finding at or above the fail-on level
USAGE = 2  # bad input: unreadable app, unknown option
CHECK_ERROR = 3  # a check failed; the report is incomplete
INTERNAL = 4  # readytoship itself failed


def exit_code(report: Report, fail_on: Level = Level.BLOCKER) -> int:
    if report.errors:
        return CHECK_ERROR
    return FAILED if any(f.level >= fail_on for f in report.findings) else OK
