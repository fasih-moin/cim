"""The worker tests run the broker daemon with the fake adapters of `tests/connections`."""

from __future__ import annotations

import sys
from pathlib import Path

CONNECTIONS_TESTS = str(Path(__file__).resolve().parents[1] / "connections")
if CONNECTIONS_TESTS not in sys.path:
    sys.path.insert(0, CONNECTIONS_TESTS)
