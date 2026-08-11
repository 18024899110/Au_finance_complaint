"""Make the Worker application package importable for Worker-specific tests."""

from __future__ import annotations

import sys
from pathlib import Path

WORKER_APP_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKER_APP_ROOT))
