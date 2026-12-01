# Architecture Overview

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 2, 4, 6) |

## Architectural Thesis

CSE-FIA enforces a **strict separation between deterministic financial truth and probabilistic language synthesis**:
1. **Offline Verified Structured Plane:** Official CSE annual reports are ingested, normalized, accounting-validated, and human-verified offline before atomic publication into a relational database (`SQLite` via `SQLAlchemy` ORM, upgradeable to PostgreSQL).
2. **Deterministic Python Calculation Engine:** All 19 Bank, Corporate, and Valuation metrics plus YoY growth and peer alignment warnings run in pure Python (`decimal.Decimal`) with zero LLM involvement.
3. **Isolated Hybrid Narrative Retrieval & Thin LangGraph Orchestrator:** Qualitative prose, risk disclosures, and footnotes are indexed in **Qdrant** (dense + BM25 sparse) using isolated `staging` and `prod` collections, served via a **Thin LangGraph DAG** wrapping pure Python services, a benchmark-gated **ONNX Cross-Encoder reranker**, and a **swappable LLM adapter** (Ollama locally, low-cost cloud API in production).
4. **Modular Monolith Serving Plane:** A single **FastAPI** backend serves versioned REST APIs to a **React + Vite + TypeScript + Tailwind** frontend, keeping solo-developer maintenance minimal on a **macOS MacBook Air M3**.

## High-Level Architecture Diagram

```mermaid
flowchart TB
    subgraph OfflinePlane["1. Offline Ingestion & Verification Plane (Local M3 CLI)"]
        Ingest["Document Ingestion &
SHA-256 / Duplicate Check"]
        Parse["Table-Aware PDF Parser
(Docling + pdfplumber)"]
        Norm["CSE Normalizer
(Units, Negatives, Scope, Pages)"]
        AutoCheck["Automated Accounting &
Consistency Checks"]
        HumanGate["Human Spot-Check &
Exception Resolution"]
        NarrIdx["Narrative Chunker &
Hybrid Embedder"]
        PubCoord["Two-Phase Publication
Coordinator"]
    end

    subgraph DataPlane["2. Isolated Staging & Production Data Stores"]
        SQL[("Relational Financial DB
(SQLite / SQLAlchemy)
Exact DECIMAL +
PUBLICATION_RELEASE")]
        QStage[("Qdrant Staging
cse_narrative_staging
(Inaccessible to Prod)")]
        QProd[("Qdrant Production
cse_narrative_prod
(Filtered by active_release_id)")]
    end

    subgraph ServingPlane["3. Online Serving Plane (Modular Monolith — FastAPI)"]
        FE["Web Frontend
(React + Vite + TS + Tailwind)"]
        GW["FastAPI Gateway + Rate Limiter
(Read-Only DB Connection)"]
        Dash["Catalog, Dashboard &
Peer Comparison Service"]
        Calc["Pure Python Calculation Engine
(decimal.Decimal, Zero LLM)"]
        Orch["Thin LangGraph DAG
AI Analyst Orchestrator"]
        Guard["Pre- & Post-Generation
Guardrail & Citation Verifier"]
        Rerank["Benchmark-Gated ONNX
Cross-Encoder Reranker"]
        LLMAdapt["Swappable LLM Adapter
(Ollama Dev / Cloud API Prod)"]
    end

    subgraph EvalPlane["4. Offline Evaluation Plane"]
        Golden["Manually Verified
Golden CSE Dataset"]
        Naive["Naive RAG Baseline"]
        RAGAS["RAGAS + Custom Python
Evaluators"]
        MLF["MLflow Tracking Server"]
    end

    Ingest --> Parse --> Norm --> AutoCheck --> HumanGate
    HumanGate -->|"VERIFIED"| PubCoord
    Parse --> NarrIdx --> QStage
    QStage -->|"Verified Chunks Only"| PubCoord
    PubCoord -->|"Phase 1: Tag release_id"| QProd
    PubCoord -->|"Phase 2: Atomic SQL Flip"| SQL

    FE <-->|"REST JSON"| GW
    GW --> Dash
    GW --> Orch
    Dash --> SQL
    Dash --> Calc
    Orch --> Guard
    Guard --> SQL
    Guard --> QProd
    QProd --> Rerank --> Orch
    Orch --> Calc
    Orch --> LLMAdapt

    Golden --> Naive --> RAGAS
    Golden --> Orch
    Orch --> RAGAS --> MLF
```

## Related Architecture Documents

* [System Context](system-context.md)
* [Component Architecture](component-architecture.md)
* [Data Flow](data-flow.md)
* [Ingestion Architecture](ingestion-architecture.md)
* [Retrieval and AI Architecture](retrieval-and-ai-architecture.md)
* [Deployment Architecture](deployment-architecture.md)
* [Architecture Decision Records Index](architecture-decisions/ADR-INDEX.md)
