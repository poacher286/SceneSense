"""Test hermeticity for config env overrides (issue #25).

An ambient SCENESENSE_* var or a developer's repo-root .env must never change
what the suite sees: one module loads config at collection time
(tests/unit/decision/test_decision_engine.py:13), which no autouse fixture
can reach — hence the import-time scrub as well.
"""

import os

import pytest

_PREFIX = "SCENESENSE_"


def _scrub() -> None:
    for key in [k for k in os.environ if k.startswith(_PREFIX)]:
        del os.environ[key]


_scrub()  # collection-time ConfigLoader().load() happens before fixtures run


@pytest.fixture(autouse=True)
def _hermetic_config_env(monkeypatch, tmp_path):
    import config.loader

    _scrub()
    # raising=False: the seam is Task 3's; the suite must stay green before it lands.
    monkeypatch.setattr(
        config.loader, "_env_file", lambda: tmp_path / ".env", raising=False
    )
