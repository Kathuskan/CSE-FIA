# Component Architecture

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 7, ADR-001–ADR-008) |

## Component Interaction Diagram

```mermaid
flowchart LR
    UI["React + Vite Frontend
(Directory, Profile, Compare, Chat)"]
    API["FastAPI Modular Monolith"]

    subgraph DeterministicCore["Zero-LLM Deterministic Core"]
        Cat["Catalog & Glossary Service"]
        Dash["Dashboard & Peer Service"]
        Calc["Pure Python Calculation Engine"]
        Cite["Citation & Provenance Manager"]
    end

    subgraph AIAnalystCore["AI Analyst Subsystem"]
        Graph["Thin LangGraph DAG"]
        Guard["Pre/Post Guardrail & Citation Verifier"]
        Ret["Hybrid Retriever + Optional ONNX Reranker"]
        LLM["Swappable LLM Adapter"]
    end

    DB[("SQLite / SQLAlchemy
(Read-Only)")]
    QD[("Qdrant Prod
(active_release_id)")]

    UI <-->|"REST JSON"| API
    API --> Cat & Dash & Graph
    Cat --> DB
    Dash --> DB & Calc & Cite
    Graph --> Guard
    Guard --> DB & Ret & Calc & LLM & Cite
    Ret --> QD
```

## Component Responsibilities

| Component | Core Responsibility | Key Dependency / Boundary |
| :--- | :--- | :--- |
| **Offline Ingestion CLI** | Runs 9-stage PDF acquisition, parsing, normalization, accounting checks, human verification export, and two-phase publication. | Sole writer to SQL DB and Qdrant staging/prod collections. |
| **Catalog & Glossary Service** | Serves the 11-company directory, Batch 1/2 publish flags, missing-year notes, beginner tooltips, and starter prompts. | Read-only SQL access; zero LLM dependency. |
| **Dashboard & Peer Service** | Aggregates Layer 1 Basics, Layer 2 Group-default Financial Health Snapshot, risks, and Layer 3 Peer Comparison with mismatch warnings. | Read-only SQL + Calculation Engine; zero LLM dependency. |
| **Pure Python Calculation Engine** | Computes all 19 Bank, Corporate, and Valuation metrics, YoY growth, and peer comparability flags using `decimal.Decimal`. | Zero LLM or network imports; 100% unit-tested. |
| **Citation & Provenance Manager** | Formats `[Company Year AR, p. X]` badges, maps official external URLs, serves short excerpts, and traces derived calculation lineage. | Shared across Dashboard, Peer Compare, and AI Analyst. |
| **Thin LangGraph DAG** | Orchestrates deterministic 4–5 node AI Analyst workflow (`classify → retrieve → calculate → verify → synthesize`). | Wraps pure Python services; no unconstrained autonomous loops. |
| **Pre/Post Guardrail & Citation Verifier** | Enforces non-advice/scope refusals pre-generation and validates 100% citation membership & numeric fidelity post-generation. | Blocks fabricated pages and ungrounded numbers before response return. |
| **Hybrid Retriever & ONNX Reranker** | Executes dense + BM25 sparse search in Qdrant with metadata filters (`ticker`, `fiscal_year`, `release_id`), RRF fusion, and benchmark-gated ONNX reranking. | Queries `cse_narrative_prod` exclusively. |
| **Swappable LLM Adapter** | Uniform provider interface supporting local Ollama (offline dev) and low-cost cloud LLM API (production grounding). | Configured via env vars; circuit breaker isolates outages from Layers 1 & 2. |
