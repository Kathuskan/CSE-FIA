# Evaluation Strategy

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 15, ADR-010) |

## Five-Tier Evaluation Framework

CSE-FIA separates evaluation into five distinct tiers so automated extraction productivity is **never** confused with published financial accuracy:

1. **Tier 1 — Automated Extraction & Table Quality:** Evaluates raw Docling/pdfplumber extraction accuracy before human review (engineering efficiency metric only).
2. **Tier 2 — Published Financial Data Integrity:** 100% human-verified accuracy on published core metrics after accounting sanity checks and spot-check sign-off.
3. **Tier 3 — Calculation Correctness:** 100% deterministic `pytest` pass across all 19 Bank, Corporate, and Valuation metrics plus edge cases.
4. **Tier 4 — Retrieval Quality:** RAGAS `Context Recall` and `Context Precision` comparing Naive RAG vs. Config A (Hybrid) vs. Config C (ONNX Reranker).
5. **Tier 5 — Citation, Faithfulness, Refusal & Usability:** Citation page accuracy, RAGAS `Faithfulness`, hallucination reduction, 100% adversarial refusal compliance, and 3–5 beginner retail investor walkthroughs.

## Related Documents

* [Golden Dataset Specification](golden-dataset-specification.md)
* [RAGAS and MLflow Integration](ragas-and-mlflow.md)
* [Benchmark Methodology](benchmark-methodology.md)
* [Quality Gates](quality-gates.md)
