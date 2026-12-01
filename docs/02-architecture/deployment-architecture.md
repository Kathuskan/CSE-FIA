# Deployment Architecture

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Two-Step Path: Local-First → Lightweight Public Beta) / `PROPOSED` (Specific Hosting Vendors) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 17, ADR-009) |

## Five Operational Environments

1. **Local Development (MacBook Air M3):** FastAPI + React dev servers, local SQLite (via SQLAlchemy), local Qdrant (embedded/Docker), Ollama local LLM, local MLflow.
2. **Offline Ingestion (MacBook Air M3):** Isolated CLI executing Docling/pdfplumber, accounting checks, human spot-check export, `cse_narrative_staging` indexing, and two-phase publication.
3. **Local Testing & Evaluation:** `pytest` suite + RAGAS/MLflow benchmarking on the golden CSE dataset.
4. **Local-Only Serving (Phase 1–5 Gate):** Containerized `docker-compose` monolith running locally (`$0` hosting).
5. **Lightweight Public Web Beta (Phase 6 Release):** Login-free, IP rate-limited public web deployment.

## Public Beta Deployment Diagram

```mermaid
flowchart LR
    Users["Sri Lankan Retail
Beta Users"]
    CDN["Static Frontend Host
(Cloudflare Pages / Vercel
Free Tier — HTTPS)"]
    API["Single Backend Container
(Railway / Render / Fly.io / VPS)
FastAPI + SlowAPI Rate Limiter +
ONNX Reranker (Optional)"]
    DB[("Verified SQLite Volume
or Managed Postgres Free Tier
(Read-Only App Role)")]
    QCloud[("Qdrant Cloud Free Tier (1 GB)
cse_narrative_prod
(TLS + API Key)")]
    LLM["Low-Cost Cloud LLM API
(Hard Monthly Spend Cap +
Circuit Breaker)"]
    Dev["Solo Developer (M3 Air)
Offline Ingestion & Two-Phase Publish"]

    Users -->|"HTTPS"| CDN
    CDN -->|"CORS-Restricted REST"| API
    API --> DB
    API --> QCloud
    API --> LLM
    Dev -.->|"Offline Verified Snapshots &
Two-Phase Release"| DB
    Dev -.->|"Verified Prod Chunks"| QCloud
```

## Local-Only vs. Public Beta Component Delta

| Dimension | Local-Only Serving | Lightweight Public Beta |
| :--- | :--- | :--- |
| **Database** | Local SQLite file (read-only mount). | Persistent SQLite volume or managed PostgreSQL free tier + automated daily remote backups. |
| **Qdrant** | Local embedded / Docker container. | Qdrant Cloud Free Tier (1 GB) with TLS + API key. |
| **LLM Inference** | Ollama local + cloud API for evals. | Low-cost cloud LLM API with hard billing cap + circuit breaker. |
| **Security & Abuse** | Localhost only. | HTTPS, strict CORS allowlist, IP-based rate limiting on `/analyst/query`, zero PII / zero login. |
| **Secrets & Logs** | Local gitignored `.env`; file logs. | Hosting platform secret manager; centralized structured JSON logs (IP-hashed, no PII). |
| **Estimated Cost** | `$0` hosting (+ small eval API spend). | `~$5–$20/month` total (container + capped cloud LLM API). |
