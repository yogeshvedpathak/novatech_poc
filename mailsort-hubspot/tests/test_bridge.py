"""Unit tests for CRMBridge routing and error-handling logic.

The HubSpotClient is replaced with a MagicMock so these tests verify
the bridge's decision logic without any HTTP calls. The AuditDB uses
an in-memory SQLite database.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from crm_bridge.bridge import CRMBridge, DEFAULT_CLIENT_FACING_FOLDERS
from crm_bridge.client import HubSpotError
from crm_bridge.db import AuditDB
from crm_bridge.models import Classification, ContactMatch, EmailFeatures, MoveDecision

ADVISOR = "advisor@novatech.com"


def _bridge(db: AuditDB, client=None) -> CRMBridge:
    if client is None:
        client = MagicMock()
    return CRMBridge(client=client, db=db, advisor_email=ADVISOR)


# ------------------------------------------------------------------
# Non-client-facing folder → skipped, no API calls
# ------------------------------------------------------------------

def test_non_client_folder_outcome_is_skipped(db, non_client_decision):
    mock_client = MagicMock()
    bridge = _bridge(db, mock_client)
    result = bridge.sync(non_client_decision)

    assert result.outcome == "skipped"
    mock_client.find_contact_by_email.assert_not_called()
    mock_client.create_email_engagement.assert_not_called()
    mock_client.create_review_task.assert_not_called()


def test_skipped_result_has_no_ids(db, non_client_decision):
    result = _bridge(db).sync(non_client_decision)
    assert result.contact_id is None
    assert result.engagement_id is None
    assert result.task_id is None
    assert result.error is None


def test_skipped_result_is_logged(db, non_client_decision):
    _bridge(db).sync(non_client_decision)
    rows = db.get_recent_results()
    assert len(rows) == 1
    assert rows[0]["outcome"] == "skipped"


# ------------------------------------------------------------------
# Client-facing folder + contact found → engagement created
# ------------------------------------------------------------------

def test_engagement_created_when_contact_found(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = ContactMatch(
        contact_id="12345",
        email="john.doe@clientfirm.com",
        first_name="John",
        last_name="Doe",
    )
    mock_client.create_email_engagement.return_value = "67890"

    result = _bridge(db, mock_client).sync(client_decision)

    assert result.outcome == "engagement_created"
    assert result.contact_id == "12345"
    assert result.engagement_id == "67890"
    assert result.task_id is None
    assert result.error is None


def test_engagement_call_receives_correct_arguments(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = ContactMatch(
        contact_id="12345", email="john.doe@clientfirm.com"
    )
    mock_client.create_email_engagement.return_value = "67890"

    _bridge(db, mock_client).sync(client_decision)

    mock_client.create_email_engagement.assert_called_once_with(
        contact_id="12345",
        from_address="john.doe@clientfirm.com",
        to_address=ADVISOR,
        subject="Q1 Portfolio Review",
        received_at=datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
    )


def test_engagement_result_is_logged(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = ContactMatch(
        contact_id="12345", email="john.doe@clientfirm.com"
    )
    mock_client.create_email_engagement.return_value = "67890"

    _bridge(db, mock_client).sync(client_decision)

    row = db.get_result_by_email_id("email-001")
    assert row is not None
    assert row["outcome"] == "engagement_created"
    assert row["contact_id"] == "12345"
    assert row["engagement_id"] == "67890"


# ------------------------------------------------------------------
# Client-facing folder + contact NOT found → review task created
# ------------------------------------------------------------------

def test_task_created_when_contact_not_found(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.return_value = "99001"

    result = _bridge(db, mock_client).sync(client_decision)

    assert result.outcome == "task_created"
    assert result.task_id == "99001"
    assert result.contact_id is None
    assert result.engagement_id is None
    assert result.error is None


def test_task_call_receives_correct_arguments(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.return_value = "99001"

    _bridge(db, mock_client).sync(client_decision)

    mock_client.create_review_task.assert_called_once_with(
        from_address="john.doe@clientfirm.com",
        subject="Q1 Portfolio Review",
        advisor_email=ADVISOR,
    )


def test_create_engagement_is_not_called_when_no_contact(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.return_value = "t-1"

    _bridge(db, mock_client).sync(client_decision)

    mock_client.create_email_engagement.assert_not_called()


# ------------------------------------------------------------------
# Error handling — HubSpot failures never propagate
# ------------------------------------------------------------------

def test_hubspot_api_error_returns_error_outcome(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.side_effect = HubSpotError(500, "Internal Error")

    result = _bridge(db, mock_client).sync(client_decision)  # must not raise

    assert result.outcome == "error"
    assert "500" in result.error


def test_unexpected_exception_returns_error_outcome(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.side_effect = ConnectionError("network timeout")

    result = _bridge(db, mock_client).sync(client_decision)

    assert result.outcome == "error"
    assert result.error is not None


def test_engagement_creation_failure_returns_error(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = ContactMatch(
        contact_id="1", email="c@c.com"
    )
    mock_client.create_email_engagement.side_effect = HubSpotError(403, "Forbidden")

    result = _bridge(db, mock_client).sync(client_decision)

    assert result.outcome == "error"
    assert "403" in result.error


def test_task_creation_failure_returns_error(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.side_effect = HubSpotError(429, "Rate limited")

    result = _bridge(db, mock_client).sync(client_decision)

    assert result.outcome == "error"


def test_error_outcome_is_always_logged(db, client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.side_effect = HubSpotError(401, "Unauthorized")

    _bridge(db, mock_client).sync(client_decision)

    row = db.get_result_by_email_id("email-001")
    assert row is not None
    assert row["outcome"] == "error"
    assert row["error"] is not None


# ------------------------------------------------------------------
# Audit logging completeness
# ------------------------------------------------------------------

def test_every_sync_call_produces_a_log_row(db, client_decision, non_client_decision, prospect_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.return_value = "t-1"
    bridge = _bridge(db, mock_client)

    bridge.sync(client_decision)     # task_created
    bridge.sync(non_client_decision) # skipped
    bridge.sync(prospect_decision)   # task_created (no contact)

    rows = db.get_recent_results()
    assert len(rows) == 3


def test_outcome_counts_summary(db, client_decision, non_client_decision):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.side_effect = [
        ContactMatch(contact_id="1", email="j@c.com"),  # for client_decision
    ]
    mock_client.create_email_engagement.return_value = "e-1"
    bridge = _bridge(db, mock_client)

    bridge.sync(client_decision)
    bridge.sync(non_client_decision)

    counts = db.outcome_counts()
    assert counts["engagement_created"] == 1
    assert counts["skipped"] == 1


# ------------------------------------------------------------------
# Configurable client-facing folders
# ------------------------------------------------------------------

def test_default_folders_include_clients_and_prospects():
    assert "INBOX/Clients" in DEFAULT_CLIENT_FACING_FOLDERS
    assert "INBOX/Prospects" in DEFAULT_CLIENT_FACING_FOLDERS
    assert "INBOX/Compliance" in DEFAULT_CLIENT_FACING_FOLDERS


def test_custom_folder_set_overrides_defaults(db):
    mock_client = MagicMock()
    mock_client.find_contact_by_email.return_value = None
    mock_client.create_review_task.return_value = "t-custom"

    bridge = CRMBridge(
        client=mock_client,
        db=db,
        advisor_email=ADVISOR,
        client_facing_folders=frozenset({"INBOX/VIP Clients"}),
    )

    vip_decision = MoveDecision(
        email_id="e-vip",
        features=EmailFeatures(
            email_id="e-vip",
            from_address="vip@fund.com",
            from_domain="fund.com",
            to_addresses=[ADVISOR],
            subject="Fund Allocation",
            received_at=datetime(2026, 3, 1, 10, 0, 0, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/VIP Clients",
            confidence=0.95,
            source="rule",
        ),
        should_move=True,
    )

    result = bridge.sync(vip_decision)
    assert result.outcome == "task_created"


def test_default_folder_does_not_trigger_sync_with_custom_set(db):
    """INBOX/Clients should be skipped when a custom folder set is used that doesn't include it."""
    mock_client = MagicMock()
    bridge = CRMBridge(
        client=mock_client,
        db=db,
        advisor_email=ADVISOR,
        client_facing_folders=frozenset({"INBOX/VIP Clients"}),
    )

    # client_decision targets INBOX/Clients, not in the custom set
    standard_decision = MoveDecision(
        email_id="e-std",
        features=EmailFeatures(
            email_id="e-std",
            from_address="c@c.com",
            from_domain="c.com",
            to_addresses=[ADVISOR],
            subject="Hello",
            received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Clients",
            confidence=0.90,
            source="rule",
        ),
        should_move=True,
    )

    result = bridge.sync(standard_decision)
    assert result.outcome == "skipped"
    mock_client.find_contact_by_email.assert_not_called()
