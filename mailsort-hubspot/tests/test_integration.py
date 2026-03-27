"""End-to-end integration tests.

Wires the full stack together:
    CRMBridge → HubSpotClient → pytest-httpx mock → AuditDB (in-memory)

These tests exercise the real HTTP client and real DB writes — no Mocks.
They verify that the components compose correctly and that data flows
end-to-end from a MoveDecision through to a logged CRMSyncResult.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pytest_httpx import HTTPXMock

from crm_bridge.bridge import CRMBridge
from crm_bridge.client import HubSpotClient
from crm_bridge.models import Classification, EmailFeatures, MoveDecision

ADVISOR = "advisor@novatech.com"
FAKE_TOKEN = "test-access-token"
BASE = "https://api.hubapi.com"


@pytest.fixture
def hs_client() -> HubSpotClient:
    return HubSpotClient(access_token=FAKE_TOKEN, base_url=BASE)


@pytest.fixture
def bridge(hs_client, db) -> CRMBridge:
    return CRMBridge(client=hs_client, db=db, advisor_email=ADVISOR)


def _decision(
    email_id: str,
    from_address: str,
    subject: str,
    folder_path: str,
    received_at: datetime | None = None,
) -> MoveDecision:
    return MoveDecision(
        email_id=email_id,
        features=EmailFeatures(
            email_id=email_id,
            from_address=from_address,
            from_domain=from_address.split("@", 1)[1],
            to_addresses=[ADVISOR],
            subject=subject,
            received_at=received_at or datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path=folder_path,
            confidence=0.93,
            source="rule",
        ),
        should_move=True,
    )


# ------------------------------------------------------------------
# Happy path: contact found → engagement created
# ------------------------------------------------------------------

def test_contact_found_engagement_created(bridge, db, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={
            "results": [{
                "id": "55001",
                "properties": {
                    "email": "alice@wealth.com",
                    "firstname": "Alice",
                    "lastname": "Chen",
                },
            }]
        },
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        json={"engagement": {"id": 77001, "type": "EMAIL"}},
    )

    result = bridge.sync(
        _decision("e-alice", "alice@wealth.com", "Year-end rebalancing", "INBOX/Clients")
    )

    assert result.outcome == "engagement_created"
    assert result.contact_id == "55001"
    assert result.engagement_id == "77001"
    assert result.task_id is None
    assert result.error is None

    # Verify persistence
    row = db.get_result_by_email_id("e-alice")
    assert row["outcome"] == "engagement_created"
    assert row["contact_id"] == "55001"
    assert row["engagement_id"] == "77001"
    assert row["advisor_email"] == ADVISOR


# ------------------------------------------------------------------
# Happy path: contact not found → review task created
# ------------------------------------------------------------------

def test_contact_not_found_task_created(bridge, db, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        json={"id": "88001", "properties": {}},
    )

    result = bridge.sync(
        _decision("e-unknown", "mystery@fund.io", "Investment Proposal", "INBOX/Clients")
    )

    assert result.outcome == "task_created"
    assert result.task_id == "88001"
    assert result.contact_id is None
    assert result.engagement_id is None

    row = db.get_result_by_email_id("e-unknown")
    assert row["task_id"] == "88001"


# ------------------------------------------------------------------
# Non-client folder → skipped, zero HTTP calls
# ------------------------------------------------------------------

def test_non_client_folder_makes_no_api_calls(bridge, db, httpx_mock: HTTPXMock):
    result = bridge.sync(
        _decision("e-mkt", "news@morningstar.com", "Morning Brief", "INBOX/Market Research")
    )

    assert result.outcome == "skipped"
    assert httpx_mock.get_requests() == []

    row = db.get_result_by_email_id("e-mkt")
    assert row["outcome"] == "skipped"


# ------------------------------------------------------------------
# HubSpot returns error → error outcome, still persisted
# ------------------------------------------------------------------

def test_api_error_produces_error_outcome(bridge, db, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        status_code=503,
        text="Service temporarily unavailable",
    )

    result = bridge.sync(
        _decision("e-err", "client@firm.com", "Urgent request", "INBOX/Clients")
    )

    assert result.outcome == "error"
    assert result.error is not None
    assert "503" in result.error

    row = db.get_result_by_email_id("e-err")
    assert row["outcome"] == "error"


# ------------------------------------------------------------------
# Prospect folder also triggers CRM sync
# ------------------------------------------------------------------

def test_prospect_folder_triggers_sync(bridge, db, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        json={"id": "t-prospect"},
    )

    result = bridge.sync(
        _decision("e-lead", "hot.lead@startup.io", "Interested in advisory", "INBOX/Prospects")
    )

    assert result.outcome == "task_created"
    assert result.task_id == "t-prospect"


# ------------------------------------------------------------------
# Mixed batch: three decisions, all different outcomes
# ------------------------------------------------------------------

def test_mixed_batch_three_decisions(bridge, db, httpx_mock: HTTPXMock):
    # Decision 1: client, contact found → engagement
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": [{"id": "10001", "properties": {"email": "a@client.com"}}]},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        json={"engagement": {"id": 100, "type": "EMAIL"}},
    )
    # Decision 2: client, contact not found → task
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        json={"id": "t2"},
    )
    # Decision 3: non-client → skipped (no HTTP calls)

    d1 = _decision("e1", "a@client.com", "Portfolio review", "INBOX/Clients")
    d2 = _decision("e2", "new@prospect.io", "New inquiry", "INBOX/Prospects")
    d3 = _decision("e3", "news@bloomberg.com", "Markets today", "INBOX/Market Research")

    r1 = bridge.sync(d1)
    r2 = bridge.sync(d2)
    r3 = bridge.sync(d3)

    assert r1.outcome == "engagement_created"
    assert r2.outcome == "task_created"
    assert r3.outcome == "skipped"

    counts = db.outcome_counts()
    assert counts["engagement_created"] == 1
    assert counts["task_created"] == 1
    assert counts["skipped"] == 1
    assert len(db.get_recent_results()) == 3


# ------------------------------------------------------------------
# Engagement payload contains correct timestamp
# ------------------------------------------------------------------

def test_engagement_timestamp_is_milliseconds(bridge, db, httpx_mock: HTTPXMock):
    """HubSpot expects timestamps in milliseconds — verify conversion."""
    import json as _json

    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": [{"id": "1", "properties": {"email": "c@c.com"}}]},
    )
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        json={"engagement": {"id": 1}},
    )

    received_at = datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc)
    bridge.sync(
        _decision("e-ts", "c@c.com", "Timestamp test", "INBOX/Clients", received_at=received_at)
    )

    engagement_request = httpx_mock.get_requests()[1]
    body = _json.loads(engagement_request.content)
    expected_ms = int(received_at.timestamp() * 1000)
    assert body["engagement"]["timestamp"] == expected_ms
