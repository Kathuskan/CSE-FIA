# Security Model

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Core Controls) / `PROPOSED` (Public Beta Implementation Details) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 16, Section 17) |

## Defense-in-Depth Controls

* **Read-Only Production Database:** The FastAPI serving process connects with a strictly read-only role/mode; only the offline ingestion CLI can write.
* **Zero LLM-Generated SQL:** Queries execute exclusively through parameterized, pre-written Python repository functions—eliminating SQL injection via prompt injection.
* **Offline PDF Isolation:** Raw annual report PDFs remain strictly on offline ingestion storage and are never mounted into the online serving container.
* **Secret Management:** Cloud LLM and Qdrant Cloud API keys are loaded strictly server-side from gitignored `.env` locally or hosting platform secret vaults in public beta—never committed to git or bundled into frontend assets.
* **Abuse & Cost Protection (Public Beta):** HTTPS only, strict CORS origin allowlist, IP-based rate limiting (`SlowAPI` / reverse proxy) on `/api/v1/analyst/query`, and a hard monthly billing cap on the cloud LLM provider account.
