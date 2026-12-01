# Data Flow Architecture

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 6, 9, 11, 13) |

## Dual Request Lifecycles

CSE-FIA separates runtime traffic into two completely isolated data-flow paths so LLM latency or outages never degrade deterministic financial views.

```mermaid
sequenceDiagram
    actor User as Retail Investor
    participant FE as React Frontend
    participant API as FastAPI Monolith
    participant DB as Relational DB (Read-Only)
    participant Calc as Python Calc Engine
    participant QD as Qdrant Prod
    participant LLM as Swappable LLM

    rect rgb(235, 245, 255)
        Note over User,Calc: Path A — Deterministic Dashboard, Valuation & Peer Comparison (Zero LLM)
        User->>FE: Opens Company Profile / Enters Share Price / Compares Peers
        FE->>API: GET /financials or POST /valuation or POST /compare
        API->>DB: Query PUBLISHED authoritative FinancialFacts & Citations
        DB-->>API: Exact Decimal rows + Provenance
        API->>Calc: Compute Ratios / Valuations / Mismatch Warnings
        Calc-->>API: Verified Results + Lineage + Value Status
        API-->>FE: JSON Response (< 2s)
    end

    rect rgb(245, 240, 255)
        Note over User,LLM: Path B — Grounded AI Analyst Query
        User->>FE: Submits natural-language question
        FE->>API: POST /api/v1/analyst/query
        API->>API: Pre-Guardrail Check (Advice / Live Price / Uncovered Ticker)
        API->>DB: Fetch verified structured facts (if Quantitative/Hybrid)
        API->>Calc: Execute deterministic Python math
        API->>QD: Hybrid Search (Dense + BM25, active_release_id) + Optional Rerank
        QD-->>API: Top-k Narrative Chunks with printed_page_label
        API->>LLM: Synthesize plain-English answer from EvidenceBundle ONLY
        LLM-->>API: Draft Answer with Citation Badges
        API->>API: Post-Generation Citation & Numeric Verifier
        API-->>FE: Verified Answer + Citations + Disclaimer (< 10s median)
    end
```

## Key Data-Flow Guarantees

1. **Read-Only Production Boundary:** Online serving requests never mutate `FINANCIAL_FACT`, `ANNUAL_REPORT`, or Qdrant collections.
2. **Evidence-Bounded Synthesis:** The LLM receives *only* pre-verified SQL/Python JSON outputs and numbered Qdrant chunks—never raw database credentials or unverified staging records.
3. **Graceful Degradation:** Any timeout or `5xx` from the LLM adapter triggers a clean `503` on `/analyst/query` while Path A remains 100% operational.
