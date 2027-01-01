"""Root test bootstrap for the bootstrapper template repository.

The scaffolded projects import the worker pool as ``core.worker_pool`` (the
bootstrappers copy ``worker_pool.py`` into each project's ``core/`` package and
run ``pytest`` with ``pythonpath = ["."]``). At the repository root the very
same module lives directly at ``worker_pool.py``, so this conftest registers
it under the ``core.worker_pool`` name and puts the repo root on ``sys.path``;
``pytest test_worker_pool.py`` then runs unchanged from a clean checkout.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import worker_pool  # noqa: E402  (repo-root module, re-exported as core.worker_pool)

if "core" not in sys.modules:
    _core = types.ModuleType("core")
    _core.__path__ = []  # the real core/ package only exists inside projects
    _core.__doc__ = "Compat alias so root-level tests can import core.worker_pool."
    sys.modules["core"] = _core

sys.modules.setdefault("core.worker_pool", worker_pool)
sys.modules["core"].worker_pool = worker_pool  # type: ignore[attr-defined]
