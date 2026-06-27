"""Shared fixtures for C1.3 durable-execution tests.

Uses the REAL ``SqliteAuditLog`` from the C0.2 spine (tests MAY import siblings).
Every fixture uses a unique per-test temp dir and cleans up its connections/files.
"""

from __future__ import annotations

import pytest
from antfarm_c02_spine import SqliteAuditLog
from antfarm_c13_durable import AnchorStore, DurableExecutor


@pytest.fixture
def audit(tmp_path):
    """A real on-disk SQLite audit log (on-disk so a privileged 2nd connection can
    tamper with it at rest in the anchor test)."""
    db = tmp_path / "audit.sqlite"
    log = SqliteAuditLog(str(db))
    try:
        yield log
    finally:
        log.close()


@pytest.fixture
def audit_path(tmp_path):
    return str(tmp_path / "audit.sqlite")


@pytest.fixture
def executor(audit, tmp_path):
    ex = DurableExecutor(audit, str(tmp_path / "index.sqlite"))
    try:
        yield ex
    finally:
        ex.close()


@pytest.fixture
def anchor(tmp_path):
    return AnchorStore(str(tmp_path / "anchor.log"))
