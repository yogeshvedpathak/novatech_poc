"""Shared pytest fixtures for crm_bridge tests."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from crm_bridge.db import AuditDB
from crm_bridge.models import Classification, EmailFeatures, MoveDecision


@pytest.fixture
def db() -> AuditDB:
    """In-memory audit DB with schema applied."""
    database = AuditDB(":memory:")
    database.connect()
    yield database
    database.close()


@pytest.fixture
def client_decision() -> MoveDecision:
    """A MoveDecision targeting a client-facing folder (INBOX/Clients)."""
    return MoveDecision(
        email_id="email-001",
        features=EmailFeatures(
            email_id="email-001",
            from_address="john.doe@clientfirm.com",
            from_domain="clientfirm.com",
            to_addresses=["advisor@novatech.com"],
            subject="Q1 Portfolio Review",
            received_at=datetime(2026, 3, 1, 9, 0, 0, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Clients",
            confidence=0.92,
            source="rule",
        ),
        should_move=True,
    )


@pytest.fixture
def prospect_decision() -> MoveDecision:
    """A MoveDecision targeting the Prospects folder."""
    return MoveDecision(
        email_id="email-002",
        features=EmailFeatures(
            email_id="email-002",
            from_address="new.lead@startup.io",
            from_domain="startup.io",
            to_addresses=["advisor@novatech.com"],
            subject="Interested in wealth management services",
            received_at=datetime(2026, 3, 2, 10, 30, 0, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Prospects",
            confidence=0.88,
            source="llm",
        ),
        should_move=True,
    )


@pytest.fixture
def non_client_decision() -> MoveDecision:
    """A MoveDecision targeting a non-client folder (no CRM action needed)."""
    return MoveDecision(
        email_id="email-003",
        features=EmailFeatures(
            email_id="email-003",
            from_address="news@morningstar.com",
            from_domain="morningstar.com",
            to_addresses=["advisor@novatech.com"],
            subject="Morning Market Brief — March 2026",
            received_at=datetime(2026, 3, 1, 7, 0, 0, tzinfo=timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Market Research",
            confidence=0.97,
            source="rule",
        ),
        should_move=True,
    )
