"""Pydantic models for the CRM Bridge.

The EmailFeatures, Classification, and MoveDecision types mirror the
interfaces defined in Mailsort's jmap/models.py. In production these
would be imported directly from the mailsort package. They are
redefined here as minimal standalone versions so the bridge can run
and be tested without requiring a full Mailsort installation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# Mailsort interface types (mirror mailsort.jmap.models)
# ---------------------------------------------------------------------------

class EmailFeatures(BaseModel):
    """Extracted features from a JMAP email. Mirrors Mailsort's EmailFeatures."""
    email_id: str
    from_address: str
    from_domain: str
    to_addresses: list[str]
    subject: str
    received_at: datetime


class Classification(BaseModel):
    """Result of classifying an email. Mirrors Mailsort's Classification."""
    folder_path: str
    confidence: float
    source: str  # "thread" | "rule" | "llm" | "manual"
    reasoning: Optional[str] = None


class MoveDecision(BaseModel):
    """Final move decision from Mailsort's mover. Mirrors Mailsort's MoveDecision."""
    email_id: str
    features: EmailFeatures
    classification: Classification
    should_move: bool
    skip_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# CRM Bridge domain models
# ---------------------------------------------------------------------------

class ContactMatch(BaseModel):
    """A contact record found in HubSpot."""
    contact_id: str
    email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None

    @property
    def display_name(self) -> str:
        parts = [p for p in (self.first_name, self.last_name) if p]
        return " ".join(parts) if parts else self.email


class CRMSyncResult(BaseModel):
    """Outcome of a single CRM sync attempt for one email."""
    email_id: str
    from_address: str
    subject: str
    advisor_email: str
    # Set when a matching contact was found
    contact_id: Optional[str] = None
    # Set when an email engagement was successfully created
    engagement_id: Optional[str] = None
    # Set when no contact was found and a review task was created instead
    task_id: Optional[str] = None
    # "engagement_created" | "task_created" | "skipped" | "error"
    outcome: str
    error: Optional[str] = None
    synced_at: datetime
