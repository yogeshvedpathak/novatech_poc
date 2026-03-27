"""HubSpot API client.

Covers three endpoints needed for the CRM integration:
  - Contact search (find by email address)
  - Email engagement creation (Engagements v1 API)
  - Review task creation (CRM v3 Tasks API)

Uses Bearer token auth (HubSpot private app access token).
All methods are synchronous and raise HubSpotError on non-2xx responses.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import httpx

from crm_bridge.models import ContactMatch

logger = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "https://api.hubapi.com"


class HubSpotError(Exception):
    """Raised when the HubSpot API returns a non-2xx response."""

    def __init__(self, status: int, body: str):
        self.status = status
        super().__init__(f"HubSpot API error {status}: {body[:300]}")


class HubSpotClient:
    """Thin synchronous HTTP client for the HubSpot CRM API.

    Usage:
        with HubSpotClient(access_token=os.environ["HUBSPOT_ACCESS_TOKEN"]) as client:
            contact = client.find_contact_by_email("client@example.com")
    """

    def __init__(self, access_token: str, base_url: str = _DEFAULT_BASE_URL):
        self._base_url = base_url.rstrip("/")
        self._http = httpx.Client(
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            timeout=10.0,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "HubSpotClient":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Contact lookup
    # ------------------------------------------------------------------

    def find_contact_by_email(self, email: str) -> Optional[ContactMatch]:
        """Search for a HubSpot contact by exact email address.

        Returns a ContactMatch if found, None if no matching contact exists.
        Raises HubSpotError on API failure.
        """
        payload = {
            "filterGroups": [{
                "filters": [{
                    "propertyName": "email",
                    "operator": "EQ",
                    "value": email.lower(),
                }]
            }],
            "properties": ["email", "firstname", "lastname"],
            "limit": 1,
        }
        resp = self._http.post(
            f"{self._base_url}/crm/v3/objects/contacts/search",
            json=payload,
        )
        self._raise_for_status(resp)

        results = resp.json().get("results", [])
        if not results:
            logger.debug("No HubSpot contact found for %s", email)
            return None

        hit = results[0]
        props = hit.get("properties", {})
        return ContactMatch(
            contact_id=hit["id"],
            email=props.get("email", email),
            first_name=props.get("firstname") or None,
            last_name=props.get("lastname") or None,
        )

    # ------------------------------------------------------------------
    # Email engagement creation
    # ------------------------------------------------------------------

    def create_email_engagement(
        self,
        contact_id: str,
        from_address: str,
        to_address: str,
        subject: str,
        received_at: datetime,
    ) -> str:
        """Log an incoming email as an EMAIL engagement on a HubSpot contact.

        Uses the Engagements v1 API which is still active on free tier and
        bundles engagement + associations + metadata in a single call.

        Returns the engagement ID as a string.
        Raises HubSpotError on API failure.
        """
        payload = {
            "engagement": {
                "active": True,
                "type": "EMAIL",
                # HubSpot expects millisecond epoch timestamp
                "timestamp": int(received_at.timestamp() * 1000),
            },
            "associations": {
                "contactIds": [int(contact_id)],
            },
            "metadata": {
                "from": {"email": from_address},
                "to": [{"email": to_address}],
                "subject": subject,
                "direction": "INCOMING",
            },
        }
        resp = self._http.post(
            f"{self._base_url}/engagements/v1/engagements",
            json=payload,
        )
        self._raise_for_status(resp)
        engagement_id = str(resp.json()["engagement"]["id"])
        logger.info(
            "Created email engagement %s for contact %s (%s)",
            engagement_id, contact_id, from_address,
        )
        return engagement_id

    # ------------------------------------------------------------------
    # Review task creation
    # ------------------------------------------------------------------

    def create_review_task(
        self,
        from_address: str,
        subject: str,
        advisor_email: str,
    ) -> str:
        """Create a high-priority review task when a sender cannot be matched.

        The task prompts the advisor to verify the sender and log the
        communication manually, preventing compliance gaps from unknown contacts.

        Returns the task ID as a string.
        Raises HubSpotError on API failure.
        """
        payload = {
            "properties": {
                "hs_task_subject": (
                    f"Unknown client contact — review and log: {from_address}"
                ),
                "hs_task_body": (
                    f"An email from {from_address} was classified as client-facing "
                    f"by Mailsort but could not be matched to a HubSpot contact.\n\n"
                    f"Subject: {subject}\n\n"
                    f"Please verify the sender, add them as a contact if appropriate, "
                    f"and log the communication manually."
                ),
                "hs_task_status": "NOT_STARTED",
                "hs_task_priority": "HIGH",
            }
        }
        resp = self._http.post(
            f"{self._base_url}/crm/v3/objects/tasks",
            json=payload,
        )
        self._raise_for_status(resp)
        task_id = str(resp.json()["id"])
        logger.info(
            "Created review task %s for unmatched sender %s (advisor: %s)",
            task_id, from_address, advisor_email,
        )
        return task_id

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        if resp.status_code >= 400:
            raise HubSpotError(resp.status_code, resp.text)
