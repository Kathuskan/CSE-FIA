# Operational Runbook

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 9, 16, 17) |

## Routine Operations

* **Adding / Updating an Annual Report:** Run offline CLI Stages 1–7 on MacBook Air M3 → complete human spot-check verification → run Stage 8–9 two-phase publisher → verify `/api/v1/health` and spot-check company profile.
* **Responding to Cloud LLM Outage or Spend Cap:** Confirm circuit breaker trips cleanly, verify `/api/v1/health` reports `structured_core: ok` and `ai_analyst: degraded`, and confirm Layers 1 & 2 remain accessible to users.
* **Responding to Broken External CSE Citation URLs:** Run periodic URL health check script; update `ANNUAL_REPORT.official_source_url` to the company's stable Investor Relations archive URL via a minor metadata release.
* **Emergency Data Rollback:** Execute the release-pointer rollback procedure to restore the previous `PUBLICATION_RELEASE` and clean up orphaned Qdrant points.
