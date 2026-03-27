"""Unit tests for the HubSpot API client.

All HTTP calls are intercepted by pytest-httpx — no real network access.
Tests verify correct request construction, response parsing, and error
handling for each of the three API methods.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pytest_httpx import HTTPXMock

from crm_bridge.client import HubSpotClient, HubSpotError

FAKE_TOKEN = "test-pat-abc123"
BASE = "https://api.hubapi.com"


@pytest.fixture
def client() -> HubSpotClient:
    return HubSpotClient(access_token=FAKE_TOKEN, base_url=BASE)


# ------------------------------------------------------------------
# find_contact_by_email
# ------------------------------------------------------------------

def test_find_contact_returns_match(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={
            "results": [{
                "id": "12345",
                "properties": {
                    "email": "john.doe@clientfirm.com",
                    "firstname": "John",
                    "lastname": "Doe",
                },
            }]
        },
    )
    contact = client.find_contact_by_email("john.doe@clientfirm.com")

    assert contact is not None
    assert contact.contact_id == "12345"
    assert contact.first_name == "John"
    assert contact.last_name == "Doe"
    assert contact.display_name == "John Doe"
    assert contact.email == "john.doe@clientfirm.com"


def test_find_contact_returns_none_when_not_found(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    contact = client.find_contact_by_email("unknown@nobody.com")
    assert contact is None


def test_find_contact_display_name_email_fallback(client, httpx_mock: HTTPXMock):
    """Contact with no name fields falls back to email address for display."""
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={
            "results": [{
                "id": "99999",
                "properties": {"email": "anon@example.com"},
            }]
        },
    )
    contact = client.find_contact_by_email("anon@example.com")
    assert contact is not None
    assert contact.display_name == "anon@example.com"


def test_find_contact_raises_on_401(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        status_code=401,
        text='{"message": "Invalid API key. Please see https://knowledge.hubspot.com/..."}',
    )
    with pytest.raises(HubSpotError) as exc_info:
        client.find_contact_by_email("test@example.com")
    assert exc_info.value.status == 401


def test_find_contact_raises_on_500(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        status_code=500,
        text="Internal Server Error",
    )
    with pytest.raises(HubSpotError) as exc_info:
        client.find_contact_by_email("test@example.com")
    assert exc_info.value.status == 500


def test_find_contact_lowercases_email_in_request(client, httpx_mock: HTTPXMock):
    """Emails are normalized to lowercase before searching."""
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    client.find_contact_by_email("JOHN.DOE@ClientFirm.COM")
    request = httpx_mock.get_requests()[0]
    body = request.content.decode()
    assert "john.doe@clientfirm.com" in body


# ------------------------------------------------------------------
# create_email_engagement
# ------------------------------------------------------------------

def test_create_email_engagement_returns_id(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        json={"engagement": {"id": 67890, "type": "EMAIL"}},
    )
    engagement_id = client.create_email_engagement(
        contact_id="12345",
        from_address="john@clientfirm.com",
        to_address="advisor@novatech.com",
        subject="Q1 Portfolio Review",
        received_at=datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
    )
    assert engagement_id == "67890"


def test_create_email_engagement_sends_correct_payload(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        json={"engagement": {"id": 1, "type": "EMAIL"}},
    )
    received_at = datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc)
    client.create_email_engagement(
        contact_id="12345",
        from_address="client@firm.com",
        to_address="advisor@novatech.com",
        subject="Test Subject",
        received_at=received_at,
    )
    import json
    request = httpx_mock.get_requests()[0]
    body = json.loads(request.content)
    assert body["engagement"]["type"] == "EMAIL"
    assert body["associations"]["contactIds"] == [12345]
    assert body["metadata"]["subject"] == "Test Subject"
    assert body["metadata"]["direction"] == "INCOMING"
    assert body["metadata"]["from"]["email"] == "client@firm.com"
    assert body["metadata"]["to"][0]["email"] == "advisor@novatech.com"
    # Timestamp in milliseconds
    assert body["engagement"]["timestamp"] == int(received_at.timestamp() * 1000)


def test_create_email_engagement_raises_on_rate_limit(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/engagements/v1/engagements",
        status_code=429,
        text='{"message": "You have reached your secondly limit."}',
    )
    with pytest.raises(HubSpotError) as exc_info:
        client.create_email_engagement(
            contact_id="1",
            from_address="c@c.com",
            to_address="a@a.com",
            subject="sub",
            received_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    assert exc_info.value.status == 429


# ------------------------------------------------------------------
# create_review_task
# ------------------------------------------------------------------

def test_create_review_task_returns_id(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        json={"id": "99001", "properties": {}},
    )
    task_id = client.create_review_task(
        from_address="unknown@mystery.com",
        subject="Investment Proposal",
        advisor_email="advisor@novatech.com",
    )
    assert task_id == "99001"


def test_create_review_task_includes_sender_in_subject(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        json={"id": "1"},
    )
    client.create_review_task(
        from_address="mystery@fund.io",
        subject="Proposal",
        advisor_email="a@a.com",
    )
    import json
    request = httpx_mock.get_requests()[0]
    body = json.loads(request.content)
    props = body["properties"]
    assert "mystery@fund.io" in props["hs_task_subject"]
    assert props["hs_task_status"] == "NOT_STARTED"
    assert props["hs_task_priority"] == "HIGH"


def test_create_review_task_raises_on_server_error(client, httpx_mock: HTTPXMock):
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/tasks",
        status_code=503,
        text="Service Unavailable",
    )
    with pytest.raises(HubSpotError) as exc_info:
        client.create_review_task("u@u.com", "subj", "a@a.com")
    assert exc_info.value.status == 503


# ------------------------------------------------------------------
# Auth headers
# ------------------------------------------------------------------

def test_all_requests_include_bearer_token(client, httpx_mock: HTTPXMock):
    """Every request must carry the Authorization header."""
    httpx_mock.add_response(
        method="POST",
        url=f"{BASE}/crm/v3/objects/contacts/search",
        json={"results": []},
    )
    client.find_contact_by_email("test@example.com")
    request = httpx_mock.get_requests()[0]
    assert request.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"


def test_context_manager_closes_client():
    """Using the client as a context manager should not raise."""
    with HubSpotClient(access_token="dummy", base_url=BASE) as c:
        assert c is not None
    # If close() raises, the test fails — that's the assertion
