# Risks and Mitigations Register

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Active Risk Register) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 18), Approved Technical Architecture v1.1 (Section 21) |

| Risk ID | Risk Description | Likelihood | Impact | Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| **RSK-001** | Complex or partially scanned CSE PDFs reduce automated table extraction accuracy. | High | High | Docling + pdfplumber + OCR fallback; mandatory human spot-check gate (`100%` published accuracy); mark unresolvable metrics `UNAVAILABLE`. |
| **RSK-002** | Silent errors from Group/Company mix-ups, unit scales (`LKR '000` vs. `Mn`), parentheses negatives, or restated figures. | High | High | Explicit `FinancialFact` metadata (`DI-001`–`DI-009`), exact `Decimal` storage, append-only restatements, automated accounting equation checks. |
| **RSK-003** | Cross-store inconsistency between SQL and Qdrant during publication or rollback. | Medium | High | Isolated `cse_narrative_staging` collection + two-phase `PUBLICATION_RELEASE` pointer with point-count parity verification. |
| **RSK-004** | External CSE/IR citation URLs expire or move (link rot). | Medium | Medium | Periodic URL health check script; fallback to company IR archive page + short preserved excerpt. |
| **RSK-005** | Low-cost cloud LLM drops or fabricates citation badges. | Medium | High | Deterministic pre-response citation verifier with single-pass regeneration and evidence-only fallback; benchmarked in RAGAS + MLflow. |
| **RSK-006** | Public beta traffic spikes exhaust LLM budget or degrade latency. | Medium | Medium | IP-based rate limiting, hard monthly billing cap, circuit breaker, and graceful degradation keeping Layers 1 & 2 100% online. |
| **RSK-007** | MacBook Air M3 memory pressure or thermal throttling during batch PDF parsing. | Medium | Medium | Isolate offline ingestion from runtime Ollama; parse 1 PDF sequentially with cached intermediate artifacts; prefer ONNX over PyTorch. |
