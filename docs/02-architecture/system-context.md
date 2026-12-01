# System Context

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 5) |

## Context Diagram

```mermaid
flowchart LR
    Investor["Sri Lankan Retail Investor
(Beginner User)"]
    Operator["Solo Developer / Operator
(macOS MacBook Air M3)"]
    CSE["Official CSE & Company IR
(Annual Report PDFs & Public URLs)"]
    LLM["Swappable LLM Provider
(Local Ollama Dev / Low-Cost Cloud API)"]

    subgraph CSEFIA["CSE Financial Intelligence Agent (CSE-FIA)"]
        Online["Online Web Application
(Layers 1, 2, 3 + Citations + Guardrails)"]
        Offline["Offline Ingestion, Verification
& RAGAS/MLflow Evaluation Suite"]
    end

    Investor -->|"Views Basics, Financials,
Valuation, Peer Comps & AI Q&A"| Online
    Online -.->|"Public Citation Links
(No PDF Re-hosting)"| CSE
    Online <-->|"Grounded Synthesis Only
(Zero LLM Math)"| LLM
    Operator -->|"Acquires PDFs, Reviews Exceptions,
Approves Publication, Runs Evals"| Offline
    CSE -->|"Official Annual Report PDFs
(Internal Processing Only)"| Offline
    Offline -->|"Two-Phase Verified Release"| Online
```

## External Actors & Trust Boundaries

| Actor / External System | Interaction | Trust Boundary Rule |
| :--- | :--- | :--- |
| **Sri Lankan Retail Investor** | Browses curated CSE companies, checks valuation with manual LKR price, compares peers, asks AI Analyst questions. | Zero login / zero PII in MVP; all chat and numeric inputs strictly sanitized; IP rate-limited on AI endpoints in public beta. |
| **Solo Developer / Operator** | Runs offline PDF ingestion, reviews accounting exceptions, approves human spot-check gate, executes RAGAS/MLflow benchmarks. | Exclusive write access to staging/production data stores; online serving app operates read-only. |
| **Official CSE & Company IR** | Source of official annual report PDFs and public external citation URLs. | Raw PDFs remain strictly internal to offline storage and are never mounted or served by the public web container. |
| **Swappable LLM Provider** | Performs plain-English synthesis strictly over verified DB JSON and reranked evidence passages. | Never performs financial arithmetic; never receives raw SQL access; API keys stored server-side only. |
