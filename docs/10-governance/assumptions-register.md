# Assumptions Register

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `REFERENCE` (Requires Validation in Phase 0 / Phase 1) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1, Approved Technical Architecture Proposal v1.1 (Section 15.2) |

| ID | Assumption | Validation Timing & Action |
| :--- | :--- | :--- |
| **ASM-001** | All 18 Batch 1 CSE annual reports are publicly downloadable as machine-readable digital PDFs (minimal full-page scans). | Phase 0 PDF acquisition & text-density audit. |
| **ASM-002** | `PKME` (PickMe) has fewer than 3 CSE-listed annual reports due to recent listing. | Confirm exact available CSE annual reports prior to Batch 2 ingestion. |
| **ASM-003** | Official CSE or company IR URLs remain stable enough for external public citation linking without re-hosting PDFs. | Verify all 18 Batch 1 URLs in Phase 0; add periodic link-health check. |
| **ASM-004** | A low-cost cloud LLM API meets `>= 0.90` Faithfulness and `>= 98%` citation accuracy within solo-dev monthly budget. | Empirically validate during Phase 4 RAGAS benchmarking in MLflow. |
| **ASM-005** | Annual report *Share Information* sections consistently disclose annual share-price highs/lows across Batch 1. | Audit Batch 1 reports in Phase 1; mark missing items `UNAVAILABLE`. |
| **ASM-006** | Qdrant local/free-tier + ONNX-quantized Cross-Encoder run comfortably within MacBook Air M3 RAM and a `<= 2 GB RAM` beta container. | Profile memory & latency during Phase 3–4 benchmarking. |
