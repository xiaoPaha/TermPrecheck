"""Run TermPrecheck directly from a source checkout."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from termprecheck.cli import main  # noqa: E402

raise SystemExit(main())
