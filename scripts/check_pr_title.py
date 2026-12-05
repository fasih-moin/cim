"""Fail unless a pull-request title is a Conventional Commits subject line.

Phase 2 squash-merges every PR, so the PR title becomes the commit subject on
main. Accepted form: ``type(optional-scope)!: description`` where ``type`` is one
of TYPES, the scope is lower-case, the description does not end with a period,
and the whole title fits in MAX_LENGTH characters. Standard library only: the
merge gate runs this before installing any dependencies.
"""

from __future__ import annotations

import argparse
import re
import sys

TYPES = (
    "build",
    "chore",
    "ci",
    "docs",
    "feat",
    "fix",
    "perf",
    "refactor",
    "revert",
    "style",
    "test",
)
MAX_LENGTH = 72
TITLE = re.compile(
    r"^(?P<type>[a-z]+)"
    r"(?:\((?P<scope>[a-z0-9][a-z0-9._/-]*)\))?"
    r"(?P<breaking>!)?"
    r": (?P<description>\S.*)$"
)


def problems(title: str) -> list[str]:
    """Return every reason the title is rejected; an empty list means it is valid."""
    found: list[str] = []
    if len(title) > MAX_LENGTH:
        found.append(f"longer than {MAX_LENGTH} characters ({len(title)})")
    match = TITLE.match(title)
    if match is None:
        found.append("not of the form 'type(scope): description'")
        return found
    if match.group("type") not in TYPES:
        found.append(f"type '{match.group('type')}' is not one of: {', '.join(TYPES)}")
    if match.group("description").rstrip().endswith("."):
        found.append("description ends with a period")
    if match.group("description") != match.group("description").rstrip():
        found.append("trailing whitespace")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("title", help="the pull-request title to check")
    args = parser.parse_args(argv)
    found = problems(args.title)
    if found:
        print(f"FAIL: PR title {args.title!r}", file=sys.stderr)
        for reason in found:
            print(f"  - {reason}", file=sys.stderr)
        print("Expected e.g. 'feat(broker): add hash-chained event log'", file=sys.stderr)
        return 1
    print(f"OK PR title: {args.title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
