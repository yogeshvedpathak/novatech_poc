# mailsort-hubspot

HubSpot CRM integration bridge for [Mailsort](https://github.com/wleggette/mailsort).

Built as a proof-of-concept for the NovaTech Financial engagement.

---

## What was built and why

Mailsort classifies emails and routes them into folders. It stops there — nothing happens downstream. For NovaTech Financial, that's not enough. Their advisors are supposed to log every client interaction in HubSpot CRM, but adoption is around 40% because the logging step is manual and easy to skip.

This package adds the downstream action Mailsort is missing: after a move decision is made for a client-facing email, `CRMBridge` is called. It looks up the sender in HubSpot, then either creates an **Email engagement** on the contact record (if the sender is found) or creates a **high-priority review task** (if not). The advisor gets credit for the interaction without ever touching HubSpot manually.

Every outcome — engagement created, task created, skipped, or error — is written to a local SQLite audit log so the compliance team has a complete record of what the bridge did for each classified email.

### Why this gap over multi-tenancy or the compliance archive?

Multi-tenancy is the most architecturally significant gap, but it doesn't produce a visible outcome — it's scaffolding. The HubSpot integration is the highest-ROI gap for a one-sprint POC because:

1. It has a working API (free tier, no credit card)
2. It directly addresses Dana's stated pain point with clear before/after metrics (40% → ~100% CRM capture rate for classified emails)
3. It demonstrates the downstream integration pattern that will be reused for the compliance archive bridge
4. It's scoped: three API endpoints, one insertion point in the pipeline

---

## Architecture

### Insertion point in Mailsort's pipeline

```
Mailsort today:
  classify() → gate() → move() → log()

With CRMBridge:
  classify() → gate() → move() → log()
                                     │
                                     └─ (if client-facing folder)
                                        CRMBridge.sync(decision)
                                          ├─ find_contact_by_email()
                                          │
                                          ├─ [contact found]
                                          │   create_email_engagement()
                                          │   → engagement logged on contact record
                                          │
                                          └─ [contact not found]
                                              create_review_task()
                                              → high-priority task for advisor
```

The bridge is called **after** `mover.py` confirms `should_move=True`. It never raises — any API failure is caught, logged, and returned as `outcome="error"` so it cannot block the email classification pipeline.

### Components

```
src/crm_bridge/
├── models.py     Pydantic models: MoveDecision (mirrors Mailsort), ContactMatch, CRMSyncResult
├── client.py     HubSpot API client — contact search, engagement creation, task creation
├── bridge.py     CRMBridge — routing logic, error handling, folder classification check
└── db.py         SQLite audit log — records every sync outcome
```

### HubSpot API endpoints used

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/crm/v3/objects/contacts/search` | Find contact by sender email address |
| `POST` | `/engagements/v1/engagements` | Create an EMAIL activity on a contact (free tier) |
| `POST` | `/crm/v3/objects/tasks` | Create a review task when sender is unknown |

The Engagements v1 API is used (not the newer v3 Emails object) because it handles association in a single call and is supported on the free CRM tier without additional scopes.

---

## Setup

### Requirements

- Python 3.12+
- A HubSpot account (free tier works — developer sandbox recommended for testing)

### Install

```bash
git clone <this-repo>
cd mailsort-hubspot
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### HubSpot credentials (for live validation only — not needed for tests)

1. Go to `https://app.hubspot.com/private-apps`
2. Create a private app with these scopes:
   - `crm.objects.contacts.read`
   - `crm.objects.engagements.write`
   - `crm.objects.tasks.write`
3. Copy the access token into your environment:

```bash
cp .env.example .env
# Edit .env and set HUBSPOT_ACCESS_TOKEN=<your token>
```

---

## Running the tests

The test suite requires **no API credentials** and makes no network calls. All HTTP interactions are intercepted by `pytest-httpx`.

```bash
pytest
```

Expected output:
```
40 passed in 0.15s
```

With coverage:
```bash
pytest --cov=crm_bridge --cov-report=term-missing
```

---

## Validating against a real HubSpot account

Once you have a valid `HUBSPOT_ACCESS_TOKEN`, run this script to validate the full integration path:

```python
import os
from datetime import datetime, timezone
from crm_bridge import CRMBridge, HubSpotClient
from crm_bridge.db import AuditDB
from crm_bridge.models import Classification, EmailFeatures, MoveDecision

token = os.environ["HUBSPOT_ACCESS_TOKEN"]

# 1. Seed a test contact in your HubSpot account first (via the HubSpot UI)
#    then replace this address with the contact's email.
KNOWN_CONTACT_EMAIL = "test.contact@example.com"
ADVISOR_EMAIL       = "you@yourfirm.com"

with HubSpotClient(access_token=token) as client, AuditDB(":memory:") as db:
    bridge = CRMBridge(client=client, db=db, advisor_email=ADVISOR_EMAIL)

    # Should produce outcome="engagement_created"
    known = MoveDecision(
        email_id="validate-001",
        features=EmailFeatures(
            email_id="validate-001",
            from_address=KNOWN_CONTACT_EMAIL,
            from_domain=KNOWN_CONTACT_EMAIL.split("@")[1],
            to_addresses=[ADVISOR_EMAIL],
            subject="Validation test — known contact",
            received_at=datetime.now(timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Clients", confidence=0.95, source="rule"
        ),
        should_move=True,
    )

    # Should produce outcome="task_created"
    unknown = MoveDecision(
        email_id="validate-002",
        features=EmailFeatures(
            email_id="validate-002",
            from_address="definitely.not.in.crm@unknown.io",
            from_domain="unknown.io",
            to_addresses=[ADVISOR_EMAIL],
            subject="Validation test — unknown sender",
            received_at=datetime.now(timezone.utc),
        ),
        classification=Classification(
            folder_path="INBOX/Clients", confidence=0.88, source="llm"
        ),
        should_move=True,
    )

    r1 = bridge.sync(known)
    r2 = bridge.sync(unknown)

    print(f"Known contact:   outcome={r1.outcome}  engagement_id={r1.engagement_id}")
    print(f"Unknown contact: outcome={r2.outcome}  task_id={r2.task_id}")
    print(f"\nAudit log rows: {len(db.get_recent_results())}")
    print(f"Outcome counts: {db.outcome_counts()}")
```

After running, verify in HubSpot:
- The known contact's timeline shows a new **Email** activity
- The Tasks view shows a new high-priority task for the unknown sender

---

## Wiring into Mailsort

In Mailsort's `orchestrator.py`, add the bridge call after `log_decisions()`:

```python
# After existing move + log steps:
for decision in move_decisions:
    if decision.should_move and decision.moved:
        crm_bridge.sync(decision)
```

The `MoveDecision` type in this package mirrors Mailsort's `mailsort.jmap.models.MoveDecision` field-for-field. In production, import the type from `mailsort` directly and remove the local definition in `models.py`.

The `client_facing_folders` set should be populated from config to match NovaTech's agreed folder taxonomy.

---

## Testing approach

The test structure mirrors Mailsort's conventions:

| Layer | File | What it tests |
|---|---|---|
| Unit — HTTP client | `test_client.py` | Request construction, response parsing, error types. `pytest-httpx` intercepts all HTTP at the transport level — same pattern Mailsort uses for JMAP. |
| Unit — bridge logic | `test_bridge.py` | Routing decisions, error handling, audit logging. `MagicMock` replaces the HTTP client so tests are pure Python with no I/O. |
| Integration | `test_integration.py` | Full stack: real `HubSpotClient` + real `AuditDB` + mocked HTTP. Verifies that data flows end-to-end from a `MoveDecision` through to a persisted `CRMSyncResult`. |

**Key testing decisions:**

- **No mocking of the database.** `AuditDB` uses in-memory SQLite (`:memory:`), same as Mailsort. This means DB writes are real — the tests catch schema bugs, missing commits, and query errors that a mock would silently swallow.

- **Error paths are first-class tests.** Nine of the forty tests cover failure modes (401, 429, 500, ConnectionError, ValueError). The bridge's core contract — *it never raises, it always logs* — is asserted directly.

- **`pytest-httpx` intercepts at the transport layer.** Every HTTP call is controlled and asserted. Tests verify not just return values but also request payload shape (correct timestamp format, lowercase email normalization, correct JSON structure) because a wrong payload to HubSpot is a silent failure in production.

- **Fixtures are minimal and purpose-named.** `client_decision`, `prospect_decision`, `non_client_decision` in `conftest.py` are the three scenarios the bridge needs to distinguish. Tests pick the fixture that matches their scenario without re-specifying the full decision structure each time.

- **Integration tests own the full wiring assertion.** Unit tests verify components in isolation. The integration suite verifies composition: that `CRMBridge._do_sync()` passes the right arguments to `HubSpotClient`, which constructs the right HTTP payload, and that the result is correctly mapped and persisted to `AuditDB`.
