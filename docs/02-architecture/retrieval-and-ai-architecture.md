# Retrieval and AI Architecture Overview

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Core Pattern) / `PENDING PRODUCT OWNER APPROVAL` (Cloud LLM Vendor Selection) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 11, ADR-004–ADR-007) |

## Architectural Summary

The AI Analyst combines **structured SQL retrieval**, **deterministic Python math**, and **Qdrant hybrid narrative retrieval** inside a **Thin LangGraph DAG** (`ADR-006`):
* **Structured Layer:** Answers quantitative metrics, multi-year trends, and peer ratios directly from verified relational tables + Python calculation functions.
* **Hybrid Narrative Layer:** Uses Qdrant dense vector embeddings + BM25 sparse keyword search merged via Reciprocal Rank Fusion (RRF), strictly filtered by `ticker`, `fiscal_year`, and `active_release_id`.
* **Benchmark-Gated Reranking (`ADR-005`):** Starts with Config A (Hybrid baseline) on Batch 1 and promotes **Config C (ONNX-quantized Cross-Encoder)** once MLflow proves **≥ +5% absolute gain** in Context Precision or Top-5 Context Recall while maintaining `< 10s` median latency.
* **Swappable LLM Adapter (`ADR-007`):** Uses local **Ollama** for zero-cost offline development and a **low-cost cloud LLM API** (specific vendor & monthly spend cap `PENDING PRODUCT OWNER APPROVAL`) for production grounding fidelity.

## Detailed AI & Retrieval Documentation

* [AI Analyst Workflow](../05-ai-and-retrieval/ai-analyst-workflow.md)
* [Hybrid Retrieval](../05-ai-and-retrieval/hybrid-retrieval.md)
* [Reranking Strategy](../05-ai-and-retrieval/reranking.md)
* [LLM Provider Integration](../05-ai-and-retrieval/llm-provider-integration.md)
* [Guardrails and Refusals](../05-ai-and-retrieval/guardrails-and-refusals.md)
* [Citation Verification](../05-ai-and-retrieval/citation-verification.md)
