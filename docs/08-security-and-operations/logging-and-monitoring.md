# Logging and Monitoring

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 16, Section 17) |

## Structured Operational Logging

All backend components emit structured JSON logs capturing:
* Request metadata: `timestamp`, `request_id`, `endpoint`, `http_status`, `latency_ms`.
* AI Analyst telemetry: `route_used`, `retrieval_ms`, `rerank_enabled`, `llm_provider`, `llm_tokens_in/out`, `citation_verification_passed`, `refusal_triggered`.
* Error telemetry: sanitized exception type, circuit-breaker state (`CLOSED | OPEN`), and HTTP fallback status—never logging API keys or secrets.

## Health & Cost Monitoring

* Poll `/api/v1/health` to monitor `structured_core` and `ai_analyst` independently.
* Track monthly cloud LLM API spend against the Product Owner-approved billing cap (`PENDING PRODUCT OWNER APPROVAL` on exact dollar ceiling).
