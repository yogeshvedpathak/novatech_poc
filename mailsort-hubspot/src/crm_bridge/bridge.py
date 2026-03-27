"""CRM Bridge — integration point between Mailsort and HubSpot CRM.

Insertion point in Mailsort's pipeline:
    classify() → gate() → move() → log()
                                       ↓ (if client-facing)
                                  CRMBridge.sync()
                                    ├─ find_contact_by_email()
                                    ├─ create_email_engagement()  (contact found)
                                    │    or create_review_task()  (not found)
                                    └─ log_sync_result()

The bridge is called AFTER mover.py confirms should_move=True. It never
raises — any API or unexpected error is caught, logged, and returned as
outcome="error" so it cannot block the email classification pipeline.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from crm_bridge.client import HubSpotClient, HubSpotError
from crm_bridge.db import AuditDB
from crm_bridge.models import CRMSyncResult, MoveDecision

logger = logging.getLogger(__name__)

# Folder paths that indicate a client-facing classification.
# In production this comes from config.yaml so each firm can define
# their own taxonomy. This default matches NovaTech's agreed structure.
DEFAULT_CLIENT_FACING_FOLDERS: frozenset[str] = frozenset({
    "INBOX/Clients",
    "INBOX/Client Communications",
    "INBOX/Prospects",
    "INBOX/Compliance",
})


class CRMBridge:
    """Synchronises Mailsort move decisions to HubSpot CRM.

    For each client-facing email:
      - If the sender matches a HubSpot contact → create an Email engagement
      - If no contact match → create a high-priority review task for the advisor

    All outcomes (including skips and errors) are written to the audit DB.

    Args:
        client:                 HubSpotClient instance.
        db:                     AuditDB for persisting sync outcomes.
        advisor_email:          Email address of the advisor who owns the mailbox.
                                Used as the "to" address on engagement records and
                                for task assignment context.
        client_facing_folders:  Set of folder paths that trigger a CRM sync.
                                Defaults to DEFAULT_CLIENT_FACING_FOLDERS.
    """

    def __init__(
        self,
        client: HubSpotClient,
        db: AuditDB,
        advisor_email: str,
        client_facing_folders: Optional[frozenset[str]] = None,
    ):
        self._client = client
        self._db = db
        self._advisor_email = advisor_email
        self._client_facing = client_facing_folders or DEFAULT_CLIENT_FACING_FOLDERS

    def sync(self, decision: MoveDecision) -> CRMSyncResult:
        """Process one Mailsort move decision.

        Returns a CRMSyncResult describing the outcome. Never raises.
        """
        if not self._is_client_facing(decision):
            result = self._skipped(decision)
            self._db.log_sync_result(result)
            return result

        try:
            result = self._do_sync(decision)
        except HubSpotError as exc:
            logger.error(
                "HubSpot API error syncing email %s from %s: %s",
                decision.email_id, decision.features.from_address, exc,
            )
            result = self._error(decision, str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "Unexpected error syncing email %s", decision.email_id
            )
            result = self._error(decision, f"unexpected: {exc}")

        self._db.log_sync_result(result)
        return result

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _is_client_facing(self, decision: MoveDecision) -> bool:
        return decision.classification.folder_path in self._client_facing

    def _do_sync(self, decision: MoveDecision) -> CRMSyncResult:
        features = decision.features
        contact = self._client.find_contact_by_email(features.from_address)

        if contact:
            engagement_id = self._client.create_email_engagement(
                contact_id=contact.contact_id,
                from_address=features.from_address,
                to_address=self._advisor_email,
                subject=features.subject,
                received_at=features.received_at,
            )
            logger.info(
                "Engagement %s created for contact %s (%s) — email %s",
                engagement_id, contact.contact_id, features.from_address, decision.email_id,
            )
            return CRMSyncResult(
                email_id=features.email_id,
                from_address=features.from_address,
                subject=features.subject,
                advisor_email=self._advisor_email,
                contact_id=contact.contact_id,
                engagement_id=engagement_id,
                outcome="engagement_created",
                synced_at=datetime.now(timezone.utc),
            )

        # No contact found — create a review task so the advisor can log it manually
        task_id = self._client.create_review_task(
            from_address=features.from_address,
            subject=features.subject,
            advisor_email=self._advisor_email,
        )
        logger.info(
            "Review task %s created for unmatched sender %s — email %s",
            task_id, features.from_address, decision.email_id,
        )
        return CRMSyncResult(
            email_id=features.email_id,
            from_address=features.from_address,
            subject=features.subject,
            advisor_email=self._advisor_email,
            task_id=task_id,
            outcome="task_created",
            synced_at=datetime.now(timezone.utc),
        )

    def _skipped(self, decision: MoveDecision) -> CRMSyncResult:
        return CRMSyncResult(
            email_id=decision.features.email_id,
            from_address=decision.features.from_address,
            subject=decision.features.subject,
            advisor_email=self._advisor_email,
            outcome="skipped",
            synced_at=datetime.now(timezone.utc),
        )

    def _error(self, decision: MoveDecision, error: str) -> CRMSyncResult:
        return CRMSyncResult(
            email_id=decision.features.email_id,
            from_address=decision.features.from_address,
            subject=decision.features.subject,
            advisor_email=self._advisor_email,
            outcome="error",
            error=error,
            synced_at=datetime.now(timezone.utc),
        )
