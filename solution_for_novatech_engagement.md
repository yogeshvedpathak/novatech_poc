# NovaTech Financial — Solutions Engineering Engagement

---

## Section 1: Discovery & Scoping

### Top 10 Discovery Questions

**Q1: What specific SEC/FINRA rules govern your retention obligations — are you registered as an RIA, a broker-dealer, or both?**
This is the single most consequential technical decision in the engagement. SEC Rule 17a-4 (BD) requires WORM-format, 3–6 year retention with regulator access; RIA obligations under Advisers Act Rule 204-2 are similar but differ in scope. The answer determines whether we need a tamper-proof archive, what metadata must be captured, and whether our existing archiving vendor is legally sufficient — which directly affects the build-vs-extend decision.

**Q2: Walk me through exactly what your current archiving service captures, how it integrates with Fastmail today, and when that contract renews.**
We need to know if the archiver is IMAP-based (passive capture) or has an API we can trigger. If it's capturing everything regardless of classification, that's a safety net — but if it only captures what advisors manually file, we have a critical gap. The contract renewal date determines whether we augment it or replace it, and prevents us from duplicating spend unnecessarily (Dana already raised this concern).

**Q3: What does success look like quantitatively for the pilot, and who signs off on it?**
"Reduce triage time" and "improve compliance capture" are directionally useful but not sufficient to determine go/no-go for full rollout. We need a number: 80% reduction in triage time? 95% client email capture rate? Zero compliance misses? Without agreed metrics, the CCO, advisors, and Dana will all have different definitions of success at the end of the pilot, which creates a political problem that kills broader rollout.

**Q4: Can you share 2–3 weeks of anonymized email metadata (sender domains, subject patterns, volume) from the pilot team's mailboxes?**
This is the data we need to tune the classifier before go-live. Without it, we're launching cold with a generic model against NovaTech-specific patterns. The first week of advisor experience is make-or-break (Dana's own words) — training on real data before launch is the single highest-leverage action we can take against the adoption risk.

**Q5: Who are the key stakeholders beyond you — specifically the CCO, and a representative advisor from the pilot team — and can we get them in the room together?**
Dana is the technology buyer but the CCO is the compliance buyer and the advisors are the end users. These three groups have different (and potentially conflicting) definitions of "good." Getting them aligned on taxonomy, accuracy thresholds, and override behavior before we write a line of code prevents a scenario where we build to Dana's spec and then the CCO or advisors reject it at pilot launch.

**Q6: What is the agreed folder taxonomy for the pilot team, and is there organizational will to standardize it before we begin?**
Classification is only as useful as the folder structure it maps to. If each of the 12 pilot advisors keeps a different folder hierarchy, we have 12 target schemas, not one. Standardizing the taxonomy is not a technical task — it's a change management task that IT can't own alone. We need advisory and compliance leadership to mandate it, and we need the agreed categories (Client Communication, Prospect, Internal, Market Research, Vendor/Admin, Compliance Flag) before we design the rule engine.

**Q7: What is the timeline and scope plan for migrating the acquired firms off Google Workspace and M365, and is there flexibility there?**
Two acquired firms on different email platforms is a scope fork in the road. If they're migrating to Fastmail within 6 months, we design a Fastmail-first architecture and accept a temporary gap. If migration is 12–18 months out (or undefined), we need IMAP bridge support from day one, which is meaningfully more complex to build and operate. We need a real answer here, not "planned but not yet scheduled."

**Q8: How accurate is the HubSpot contact database today, and what's the matching key — is email domain + name reliable, or are there exceptions?**
The CRM integration is the third-highest priority outcome, but it depends entirely on reliable contact matching. If HubSpot has 40% advisor adoption and stale/duplicate records, our auto-matching will produce noise (wrong contact associations) which is worse than no automation. We need to understand data quality before committing to the integration scope, or we need to scope a data hygiene sprint as a prerequisite.

**Q9: What infrastructure is available for self-hosting, and what are the security/approval constraints?** (on-prem vs. cloud, existing servers, network connectivity across Charlotte/Atlanta/Nashville, data-at-rest encryption requirements, vendor approval process)
Dana's data sensitivity concern points directly to self-hosted LLM inference — we can't send email content to OpenAI or a public API without legal review and likely a BAA. If NovaTech has no GPU capacity and no cloud account with a data processing agreement in place, we need to either size a hardware procurement, establish a private cloud deployment, or scope the engagement to include vendor approval. This has significant cost and timeline implications.

**Q10: What is the advisor's expected correction workflow, and what overhead are they willing to accept?**
The feedback loop is how the model improves over time, but it requires advisors to occasionally flag miscategorizations. If the answer is "they won't touch anything outside their email client," we need a passive feedback mechanism (e.g., if an advisor manually moves an email, we capture that as a training signal via JMAP). If there's tolerance for a lightweight correction widget, we can build an active feedback UI. This shapes both the UX design and the retraining architecture.

---

### Risk Assessment: Top 3 Engagement Risks

**Risk 1 — Compliance false confidence (regulatory exposure)**
The CCO is nervous for good reason. A system that classifies *most* client emails correctly but misses some creates a more dangerous situation than the current manual process, because it generates false confidence in compliance coverage while still having gaps. If an SEC examiner finds a client communication that wasn't archived because the classifier labeled it "internal," NovaTech faces sanctions — and so does our firm for delivering the system. Mitigation: design the capture logic to over-classify (flag anything ambiguous as potentially client-facing), require explicit human review for low-confidence cases, and get written legal/CCO sign-off on the acceptable false-negative rate before go-live. This risk does not go away with better accuracy; it requires a governance framework.

**Risk 2 — Advisor adoption collapse in the pilot week**
Dana flagged this herself, but the risk is deeper than she articulated. Advisors managing high-net-worth client relationships operate with extreme low tolerance for error — a misrouted client email that causes a missed follow-up is a relationship and revenue event, not a process inconvenience. If the pilot launches before the model is sufficiently tuned to NovaTech's actual email patterns, first-week accuracy will be poor, advisors will lose trust, and it will take months to recover even if the underlying model improves. Mitigation: do not go live without 2+ weeks of training on real NovaTech email metadata; establish a shadow mode (classify but don't move, just annotate) for the first week of pilot; and identify one tech-forward advisor champion who will actively work with us on tuning before broader rollout.

**Risk 3 — 10x scale ambush from the acquisition roadmap**
NovaTech plans to grow from 200 to 2,000 employees within 18 months through acquisitions. Each acquisition brings a new email platform, new contact list, new folder conventions, and potentially different regulatory profiles. If we design a clean pilot for 12 advisors and a phase 2 for 120, but don't architect for multi-tenancy and platform heterogeneity from the start, we will be asked to rewrite the system mid-engagement rather than extending it. The acquired firms already on Google Workspace and M365 are a preview of this problem. Mitigation: design the data model and ingestion layer for multi-tenant, multi-platform from day one even if we only activate it for Fastmail in the pilot; document the architecture so it's obvious to future engineers how to add a new email platform adapter.

---

## Section 2: Solution Design

### System Architecture

```mermaid
flowchart TB
    subgraph Ingestion["Email Ingestion Layer"]
        FM["Fastmail\nJMAP API\n(EventSource)"]
        IMAP["IMAP Bridge\n(GWS / M365\nacquired firms)"]
        NORM["Normalizer &\nDedup Queue"]
    end

    subgraph Classification["Classification Engine"]
        RULE["Rule-Based Classifier\n(sender allowlist/blocklist,\ndomain patterns, subject regex)"]
        LLM["LLM Classifier\n(self-hosted inference,\ncontextual understanding)"]
        CONF["Confidence Scorer\n& Decision Router"]
        HRQ["Human Review Queue\n(low-confidence emails)"]
    end

    subgraph Actions["Action & Integration Layer"]
        FOLDER["Folder Router\n(JMAP setKeywords\n+ moveMessages)"]
        COMP["Compliance Flagging\n(immutable capture log)"]
        CRM["HubSpot CRM\nContact Matcher\n& Activity Logger"]
        ARCH["Archive Bridge\n(existing archiver\nor internal WORM store)"]
    end

    subgraph Feedback["Feedback & Learning"]
        FUI["Advisor Feedback Widget\n(browser extension or\nweb overlay)"]
        MJMAP["Passive Signal Capture\n(monitor JMAP\nmanual moves)"]
        RETRAIN["Retraining Pipeline\n(nightly batch)"]
    end

    subgraph Persistence["Data Layer"]
        PG[("PostgreSQL\n— classification log\n— audit trail\n— tenant config\n— feedback")]
        REDIS[("Redis\nJob Queue\n(Celery)")]
    end

    subgraph Observability["Admin & Compliance Dashboard"]
        DASH["Web Dashboard\n— accuracy trends\n— capture rates\n— anomaly flags\n— per-advisor/team views"]
    end

    FM -->|"new message events"| NORM
    IMAP -->|"polled via IMAP IDLE"| NORM
    NORM --> REDIS
    REDIS --> RULE
    RULE -->|"high-confidence match"| CONF
    RULE -->|"no match / ambiguous"| LLM
    LLM --> CONF
    CONF -->|"confidence >= threshold"| FOLDER
    CONF -->|"client-facing flag"| COMP
    CONF -->|"confidence < threshold"| HRQ
    HRQ -->|"advisor-reviewed & confirmed"| FOLDER
    FOLDER -->|"JMAP API call"| FM
    COMP --> ARCH
    COMP --> CRM
    CRM -->|"create engagement"| HUBSPOT["HubSpot CRM API"]
    FOLDER --> PG
    COMP --> PG
    CRM --> PG
    HRQ --> FUI
    FUI --> PG
    MJMAP -->|"move events = implicit feedback"| PG
    PG --> RETRAIN
    RETRAIN --> LLM
    PG --> DASH
```

---

### Classification Pipeline: End-to-End Flow

```
1. ARRIVAL
   Fastmail emits a JMAP state change event (EventSource).
   Worker pulls message metadata + body (or summary) via JMAP.
   Message is normalized: sender, subject, snippet, thread context, timestamp.
   Deduplication check against processed-message log.

2. RULE-BASED PASS (fast, deterministic, ~5ms)
   Check sender against:
     - Known client email addresses (from HubSpot contacts)
     - Known internal domains (@novatech.com)
     - Vendor/newsletter blocklist (Mailchimp headers, List-Unsubscribe)
     - Market research domains (Bloomberg, Morningstar, etc.)
   If match + confidence > 0.90 → assign category, skip LLM, go to step 4.
   If no match or partial match → pass to LLM.

3. LLM CLASSIFICATION PASS (contextual, ~200-800ms)
   Prompt includes: sender, subject, first 500 chars of body, thread summary.
   Requested output: category label + confidence score + reasoning snippet.
   Self-hosted model (Ollama + Mistral 7B or Llama 3.1 8B on CPU/GPU).
   If LLM confidence > configurable threshold (default 0.75) → proceed.
   If below threshold → route to Human Review Queue.

4. DECISION ROUTING
   High confidence, non-client:    → move to appropriate folder via JMAP.
   High confidence, client-facing: → move to folder + flag for compliance capture.
   Low confidence:                 → soft-label (annotate, don't move) + queue for advisor review.

5. COMPLIANCE CAPTURE
   Any email labeled client-facing or compliance-flagged:
     - Write immutable record to PostgreSQL (message-id, sender, recipient,
       timestamp, classification, confidence, advisor_id, tenant_id).
     - Forward to Archive Bridge (existing archiver via IMAP inject, or
       internal WORM-compliant store if archiver is insufficient).
     - Trigger HubSpot contact lookup + activity creation.

6. CRM INTEGRATION
   Lookup HubSpot contact by sender email address (exact match first,
   then domain + name fuzzy match).
   If contact found: create Engagement (type=EMAIL) with subject, timestamp,
   direction, advisor association.
   If contact not found: create a "Review Needed" task for advisor, log
   unmatched sender for manual HubSpot reconciliation.
   Never create contacts automatically — prevents polluting HubSpot with
   false positives.

7. FEEDBACK LOOP
   Passive: Monitor JMAP for advisor-initiated message moves; capture as
   implicit classification corrections.
   Active: Advisor sees low-confidence emails in a lightweight review widget;
   clicks correct category in one action.
   Nightly batch: Collect labeled samples from both signals → fine-tune
   rule engine and update LLM few-shot examples.
```

---

### Key Technology Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Email API | JMAP (Fastmail-native) via Mailsort adaptation | JMAP is push-based, efficient, and already implemented in Mailsort. Avoids the IMAP polling overhead at scale. |
| LLM inference | Self-hosted Ollama (Mistral 7B or Llama 3.1 8B) | Client data cannot leave their environment. Self-hosted on their infrastructure eliminates the need for a BAA with a third-party API provider and directly addresses Dana's data sensitivity concern. CPU inference is sufficient for email-length text at their volume. |
| Classification strategy | Hybrid rule-based + LLM, not LLM-only | Rule-based is fast, auditable, and 100% consistent for known senders — which covers a large fraction of volume (known clients, known internal senders). LLM handles ambiguity. Auditors can read a rule; they can't interrogate a neural network. |
| Job queue | Celery + Redis | Email processing is inherently async. Celery gives us per-advisor worker isolation, retry logic, and dead-letter queuing without custom infrastructure. IT team can operate Redis in Docker. |
| Database | PostgreSQL | Structured audit log with tenant isolation, ACID guarantees for the compliance record. Not NoSQL — we need queryable, tamper-resistant records. |
| Deployment | Docker Compose (pilot) → Kubernetes (full firm) | Matches IT team's existing comfort and tooling. Compose is sufficient for 12-advisor pilot; migrate to k8s before full 120-advisor rollout when horizontal scaling becomes necessary. |
| Dashboard | FastAPI + server-rendered HTML (HTMX) or simple React | Compliance dashboard doesn't need a complex SPA. Fast to build, easy for IT to maintain. Interactive enough for accuracy charts and anomaly tables. |
| HubSpot tier | Free tier API (no upgrade needed) | Free tier supports Contacts, Engagements, and Tasks APIs — everything we need. No license cost pressure on the client. |

---

### Addressing Compliance Requirements

**Capture strategy: over-classify, never under-classify.**
The system is configured with asymmetric error tolerance: a false positive (non-client email flagged as client-facing) is a minor annoyance; a false negative (client email missed) is a regulatory event. Any email where the LLM is uncertain is flagged as potentially client-facing and captured. Advisors see these in a low-confidence review queue but they are archived regardless.

**Immutable audit log.**
Every classification decision is written to PostgreSQL with: message-id, sender, recipient, subject hash, classification label, confidence score, model version, timestamp, advisor_id, and whether it was subsequently corrected. This log is append-only (no update/delete permissions on the classification_log table). This gives the CCO a full audit trail that can be produced to regulators.

**Archive bridge.**
We assess the existing archiving service in discovery (Q2). If it meets Rule 17a-4 / Advisers Act requirements for WORM storage with regulator-accessible retrieval, we forward compliance-flagged emails to it via IMAP injection or API. If it doesn't meet requirements, we build an internal WORM store (immutable S3-compatible storage + retention lock, self-hosted with MinIO if needed). We do not replace the existing service without legal sign-off.

**Data residency.**
All processing occurs on NovaTech's infrastructure. Email content never transits to a third-party API. The self-hosted LLM addresses this directly. HubSpot receives only metadata (subject, timestamp, sender email, advisor association) — not email body content.

---

### Build vs. Buy vs. Adapt

**Adapt from Mailsort:**
- JMAP client and event listener (already working with Fastmail, well-tested)
- Rule-based classification core (extend with NovaTech-specific categories and sender lists)
- Basic message normalization pipeline

**Build:**
- Multi-tenant data model and per-advisor worker isolation
- LLM classification layer with self-hosted Ollama integration
- Confidence scoring and human review queue
- HubSpot CRM contact matcher and engagement logger
- Archive bridge (assess existing archiver; build if insufficient)
- Compliance capture audit log
- Admin/compliance dashboard
- Feedback capture (passive JMAP move monitoring + active advisor widget)
- Retraining pipeline

**Buy/reuse:**
- Ollama for LLM runtime (open-source, no license cost)
- Celery + Redis for job queue (established OSS)
- PostgreSQL (existing OSS, IT team likely already operates it)
- Existing email archiving service (if legally sufficient — avoid replacing a contract mid-term)

---

### Team Planning: First Two-Week Sprint

**Solution Pod Structure:**
- **SE Lead** — Engagement lead, architecture owner, stakeholder interface
- **Backend Engineer (Eng 1)** — Classification engine, JMAP integration, data layer
- **Integration Engineer (Eng 2)** — HubSpot integration, multi-tenant model, compliance bridge
- **Full-stack / DevOps (Eng 3)** — Dashboard UI, Docker deployment, CI/CD, advisor feedback UI

---

**Sprint 1 Goal:** Deployable proof-of-concept that classifies emails for a single advisor mailbox, routes them into folders, logs to the audit trail, and matches to a HubSpot contact — running in Docker on NovaTech-like infrastructure.

| Track | Owner | Days 1–5 | Days 6–10 |
|---|---|---|---|
| **Architecture & Discovery** | SE Lead | Finalize discovery call (Q1–Q10), produce architecture doc, agree on folder taxonomy with NovaTech, get sample email metadata from pilot team | Review sprint output with Dana + CCO, adjust scope based on feedback, write data flow diagram for compliance review |
| **Classification Engine** | Eng 1 | Fork Mailsort, refactor for multi-mailbox worker model, add Celery+Redis job queue, stand up Ollama with Mistral 7B locally | Implement rule-based classifier with NovaTech sender categories, wire LLM classifier, implement confidence router, write classification_log schema to PG |
| **Integrations** | Eng 2 | Set up HubSpot developer account, explore Contacts + Engagements API, design contact matching logic (exact + fuzzy), stub the archive bridge interface | Implement HubSpot contact matcher (email-first, domain+name fallback), implement engagement creation, implement compliance capture write path to PG |
| **Platform & UX** | Eng 3 | Docker Compose setup (app + PG + Redis + Ollama), CI pipeline (lint + test on PR), environment config management | Build minimal compliance dashboard (FastAPI, classification log table view, accuracy counter), implement passive JMAP move-event capture for feedback |

**Definition of Done for Sprint 1:**
- [ ] Single advisor mailbox connected via JMAP
- [ ] Incoming email classified within 2 seconds (rule or LLM path)
- [ ] Client-facing email moved to correct folder AND logged in audit trail
- [ ] At least one HubSpot contact matched and engagement created
- [ ] Docker Compose stack deploys from `docker compose up` with no manual steps
- [ ] Compliance dashboard shows last 50 classified emails with labels and confidence
- [ ] Demo-able to Dana and CCO at sprint review

**What Sprint 1 does NOT include (deferred to Sprint 2):**
- Multi-advisor / multi-tenant support
- Advisor feedback UI
- Retraining pipeline
- Low-confidence human review queue
- Full-firm folder taxonomy migration

This sequencing is intentional: deliver a working, demoable single-user pipeline first. Multi-tenancy is the highest complexity addition and should only begin once the core classification logic is validated against real NovaTech email patterns.

---

## Section 3: Identified Gap — HubSpot CRM Integration

### What Mailsort Does Not Have

Mailsort has zero CRM integration. The codebase explicitly marks it out of scope — no mention of HubSpot, Salesforce, or any external CRM anywhere in the source, docs, or planning files. The system classifies and routes emails entirely within Fastmail and stops there.

### Why This Is the Highest-Value Gap for NovaTech

NovaTech's #3 priority (and arguably the most measurable ROI driver) is automatically linking classified client emails to HubSpot contact records — eliminating the manual logging step that advisors currently skip 60% of the time. Dana's exact words: *"If we could automatically surface client emails and link them to the right contact in HubSpot, that would be a game-changer for our CRM data quality."*

The classification engine Mailsort already provides is the prerequisite — it can identify which emails are client-facing. What's missing is the downstream action: once an email is classified as a client communication, nothing happens in HubSpot. No engagement is created, no contact is matched, no advisor task is generated.

### Required Behavior

| Scenario | Required Action |
|---|---|
| Classified as client-facing, sender found in HubSpot | Create `Email` engagement on the contact record (subject, timestamp, direction, advisor) |
| Classified as client-facing, sender not in HubSpot | Create a review task for the advisor: "Unknown client contact — verify and log" |
| Classified as prospect | Create engagement + flag deal association for review |
| Misclassification corrected by advisor | No retroactive CRM action (avoid polluting HubSpot with bad data) |

### Why the Free Tier Is Sufficient

HubSpot's free CRM exposes the Contacts, Engagements (v1), and Tasks APIs with no rate limit that would be a concern at NovaTech's email volumes (~30 client emails/day × 120 advisors = ~3,600 API calls/day at full rollout, well within free tier limits). No paid tier upgrade is needed to build this.

### Architectural Insertion Point

The integration slots cleanly into Mailsort's existing flow without touching the classification pipeline. In `mover.py`, after a `should_move=True` decision is confirmed and the classification indicates a client-facing category, a new `CRMBridge` component fires asynchronously. It does not block the email move, requires no changes to the rule engine or LLM classifier, and logs its own outcome to the audit trail alongside the existing `audit_log` record.

```
Existing Mailsort flow:
  classify() → gate() → move() → log()

Extended flow:
  classify() → gate() → move() → log()
                                    ↓ (if client-facing)
                               CRMBridge.sync()
                                 ├─ lookup_contact(sender_email)
                                 ├─ create_engagement() or create_task()
                                 └─ log_crm_outcome()
```

---

## Section 4: 

### Every AI tool you used during this assignment and what you used it for 

I used an LLM to analyze NovaTech's customer engagement brief, ensuring their requirements and priorities were  fully considered before any design decisions were made. I also used it to structure my discovery questions and develop the system architecture.

I used Claude Code to implement the proof-of-concept code extending the Mailsort codebase with the HubSpot CRM integration. I also used Claude Code to format and compile the proposal document produced for this assessmen


### One specific moment where AI significantly accelerated your work — what did you ask, what did it produce, and why was it valuable?

The most impactful moment was at the start of the assignment, when I framed my prompt with a specific role: "You're a well-seasoned solutions engineer who has designed and successfully rolled out solutions for data-intensive, highly regulated customers." This role framing proved especially valuable when generating the top 10 discovery questions and the risk assessment. Rather than producing generic technical questions, the model focused on what actually matters before a second customer conversation — stakeholder alignment, regulatory specifics, budget ownership, and adoption risk. The output reflected the kind of judgment a senior SE would exercise in practice, not just a checklist of technical requirements. Without that role context, the same prompt would likely have produced much shallower results.

### One specific moment where AI led you astray or wasn’t helpful — what happened, and how did you recover?

I won’t say the agent led me astray or wasn’t helpful but I just wanted tweak a single question and it redid some other questions that were consistent with assessment.  In the process it also consumed a lot of tokens. 

Another challenge was to keep up with the output the agent was producing. It produced the proposal with few hundred lines with complex architecture diagram. Given the time constraints for this assignment I felt rushed to review everything in detail. 

### How you would set up agentic workflows for a team of 4 working on this engagement day-to-day. What tools, what processes, what guardrails?

#### The framing principle

For this engagement specifically: **automate the tedious, gate the consequential.**

NovaTech's CCO is already nervous. Any agentic workflow that touches audit logging, compliance capture logic, or data handling should require a human to explicitly approve before it merges — not because agents are unreliable, but because you need a human in the accountability chain for a regulated system. Everything else is fair game to automate aggressively.

---

#### Workflows worth setting up

**1. PR review agent (daily, highest ROI)**

Every PR gets an automated first-pass review before a human looks at it. The agent reads the diff, checks it against established patterns, and leaves inline comments.

What it checks for this codebase specifically:
- Any change to `bridge.py` that could cause `sync()` to raise — the no-raise contract is load-bearing for compliance
- Database writes that skip `commit()` — a silent compliance hole
- New HubSpot API calls that don't call `_raise_for_status()`
- Tests that mock the database instead of using in-memory SQLite (Mailsort's pattern is real DB always)
- New classification categories not added to `DEFAULT_CLIENT_FACING_FOLDERS` and not tested

How: Claude Code subagent triggered via GitHub Actions on PR open/push. Reads the diff, reads the files touched, leaves a structured review comment. Does not block merge — it's advisory.

Guardrail: The agent comments but never approves. Human approval is still required. It cannot merge.

---

**2. Test generation agent (on-demand, not automatic)**

When an engineer adds a new method to `client.py` or `bridge.py`, they invoke the agent to generate a matching test file skeleton following the project's conventions — correct fixture usage, `pytest-httpx` mock pattern, in-memory DB, error path coverage.

This is valuable because the testing conventions here are deliberate and non-obvious to new contributors. The agent codifies them.

How: A slash command in Claude Code: `/generate-tests src/crm_bridge/client.py::create_note_engagement`. The agent reads the method, reads `tests/test_client.py` for pattern reference, and writes the test skeleton.

Guardrail: Agent writes to a new file, never edits existing test files. Engineer reviews and runs before committing.

---

**3. Compliance diff scanner (on merge to main)**

Every merge to main triggers a scan that looks specifically for changes to the audit trail. It answers one question: *did this change alter what gets written to `crm_sync_log` or when?*

If yes, it posts a summary to a dedicated Slack/Teams channel that the SE Lead and CCO contact can monitor. Not a blocker — a paper trail.

Why: When NovaTech's CCO eventually asks "did the system's capture behavior change between these dates," you want an answer that doesn't require `git blame` archaeology.

How: GitHub Action post-merge. Agent reads the diff against `db.py`, `bridge.py`, and any migration files, produces a plain-English summary: "This merge added the `error` field to the audit log. No existing fields were removed or renamed."

---

**4. HubSpot API contract monitor (weekly)**

HubSpot deprecates and updates APIs. The Engagements v1 endpoint is marked legacy. A weekly agent checks HubSpot's changelog and your API usage against their published deprecation notices.

How: Scheduled GitHub Action, agent fetches HubSpot's developer changelog, compares against the endpoints in `client.py`, and opens a GitHub issue if a deprecation is relevant.

---

**5. Onboarding agent for new advisors/tenants (when multi-tenant is built)**

When rolling out to a new advisory team, there's a checklist: verify Fastmail JMAP connectivity, verify HubSpot contact list is current, run bootstrap, confirm first classification pass. This is a perfect candidate for a guided agentic workflow that a non-engineer (Dana, an IT admin) can trigger.

How: A CLI command (`crm-bridge onboard --advisor advisor@novatech.com`) that runs the checklist steps sequentially with checkpoints, produces a readiness report, and fails loudly with actionable errors rather than silently producing a misconfigured state.

---

#### What NOT to automate

| Tempting automation | Why to avoid it |
|---|---|
| Auto-merge PRs that pass CI | Small team, regulated domain — human judgment on every merge is the right call |
| Auto-update HubSpot contacts from email metadata | The design explicitly avoids auto-creating contacts; an agent doing this silently is worse |
| Auto-remediate failing compliance audit rows | Any retroactive change to the audit log is a regulatory red flag |
| Auto-deploy to NovaTech's infrastructure | Requires their IT team's explicit approval; surprising deployments kill trust |
| LLM-assisted classification tuning without review | Model behavior changes should be deliberate and documented |

---

#### Team process

**Daily standup integration:** Before standup, a lightweight agent queries open PRs, failing CI runs, and the previous day's CRM sync error rate from the audit log. Posts a 5-line digest to the team channel. Engineers walk into standup already knowing the system's health.

**Sprint planning:** The SE Lead uses an agent to turn the sprint plan into tracked GitHub Issues with labels, estimates, and assignees. One prompt, not 45 minutes of ticket creation.

**Incident response:** If NovaTech reports a compliance concern ("we think an email wasn't captured"), the first step is a structured query against `crm_sync_log`. An agent can take the advisor's email address and a date range and produce a human-readable report: what was classified, what was synced, what errored. This takes 20 minutes manually and 30 seconds with an agent.

---

#### Guardrails that matter for this engagement specifically

**1. No agent touches compliance-path code without two human approvals.**
Anything in `bridge.py`'s `_do_sync()`, `db.py`'s `log_sync_result()`, or any migration that modifies `crm_sync_log` requires two human reviewers. Configure this as a CODEOWNERS rule.

**2. Agents operate on branches, never main.**
No agent has push access to `main` or `production`. All agent-generated code lands on a branch and goes through the normal PR process.

**3. All agent actions are logged.**
If a Claude Code session makes changes during a review or generation task, the session output is captured and linked to the PR. When NovaTech asks "who made this decision," the answer should always be traceable to a human who reviewed and approved agent output.

**4. API credentials are never in scope for agents.**
Agents running in CI have access to test credentials only. The `HUBSPOT_ACCESS_TOKEN` for production lives in a secrets manager that CI agents cannot read. The `.env.example` pattern already establishes this; enforce it at the infrastructure level.

**5. Define the human-in-the-loop threshold explicitly.**
Write it down: *"Any change that alters what data is written to the audit log, when it is written, or who can read it requires CCO sign-off before deployment."* Agents should be configured to flag this category proactively, but the decision always stays with a person.

---

#### Practical starting point for the first sprint

Don't set up all of this at once. In sprint 1, do two things:

1. **PR review agent** — highest ROI, lowest risk, immediately improves code quality without changing any deployment process
2. **Compliance diff scanner** — sets the right tone with NovaTech early; shows the CCO that changes to capture behavior are tracked and communicated, not silent

Everything else can be added incrementally as the team builds confidence in the patterns.
