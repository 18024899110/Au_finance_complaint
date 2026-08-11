"""Make the Worker application package importable for Worker-specific tests."""

from __future__ import annotations

import sys
from pathlib import Path

WORKER_APP_ROOT = Path(__file__).resolve().parents[1]
API_APP_ROOT = WORKER_APP_ROOT.parents[1] / "api"

for app_root in (API_APP_ROOT, WORKER_APP_ROOT):
    sys.path.insert(0, str(app_root))
