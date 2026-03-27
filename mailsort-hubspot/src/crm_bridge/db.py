"""SQLite audit log for CRM sync outcomes.

Mirrors Mailsort's db/database.py pattern: thin sqlite3 wrapper,
WAL mode, row_factory for dict-like access, context manager lifecycle.

The crm_sync_log table stores every sync attempt — including skipped
and errored ones — giving the compliance team a full record of what
the bridge did for each classified email.
"""

from __future__ import annotations

import sqlite3
from typing import Optional

from crm_bridge.models import CRMSyncResult


class AuditDB:
    """Thin SQLite wrapper that records CRM sync outcomes."""

    def __init__(self, path: str = ":memory:"):
        self._path = path
        self._conn: Optional[sqlite3.Connection] = None

    def connect(self) -> None:
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._run_migrations()

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "AuditDB":
        self.connect()
        return self

    def __exit__(self, *_) -> None:
        self.close()

    @property
    def conn(self) -> sqlite3.Connection:
        if not self._conn:
            raise RuntimeError("AuditDB not connected — call connect() or use as context manager")
        return self._conn

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def log_sync_result(self, result: CRMSyncResult) -> None:
        """Persist a CRMSyncResult. Called after every sync attempt."""
        self.conn.execute(
            """
            INSERT INTO crm_sync_log
                (email_id, from_address, subject, advisor_email,
                 contact_id, engagement_id, task_id, outcome, error, synced_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.email_id,
                result.from_address,
                result.subject,
                result.advisor_email,
                result.contact_id,
                result.engagement_id,
                result.task_id,
                result.outcome,
                result.error,
                result.synced_at.isoformat(),
            ),
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_recent_results(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM crm_sync_log ORDER BY synced_at DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def get_result_by_email_id(self, email_id: str) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM crm_sync_log WHERE email_id = ? ORDER BY synced_at DESC LIMIT 1",
            (email_id,),
        ).fetchone()

    def outcome_counts(self) -> dict[str, int]:
        """Return a {outcome: count} summary — useful for the compliance dashboard."""
        rows = self.conn.execute(
            "SELECT outcome, COUNT(*) as cnt FROM crm_sync_log GROUP BY outcome"
        ).fetchall()
        return {r["outcome"]: r["cnt"] for r in rows}

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _run_migrations(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crm_sync_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                email_id      TEXT NOT NULL,
                from_address  TEXT NOT NULL,
                subject       TEXT NOT NULL,
                advisor_email TEXT NOT NULL,
                contact_id    TEXT,
                engagement_id TEXT,
                task_id       TEXT,
                outcome       TEXT NOT NULL,
                error         TEXT,
                synced_at     TEXT NOT NULL
            )
            """
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_crm_email_id ON crm_sync_log(email_id)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_crm_outcome ON crm_sync_log(outcome)"
        )
        self.conn.commit()
