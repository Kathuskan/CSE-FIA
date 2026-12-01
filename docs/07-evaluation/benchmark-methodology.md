# Benchmark Methodology

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 11.1, 15.2, ADR-005) |

## Three-Way Controlled Comparison

Every major iteration runs the exact same golden dataset across three controlled configurations logged side-by-side in MLflow:

1. **Baseline — Naive RAG:** Fixed-size text chunking + dense-only vector search + single LLM prompt (no structured DB, no BM25, no reranker, no deterministic Python calculator).
2. **Config A — CSE-FIA Hybrid Baseline:** Verified structured DB + deterministic Python math + Qdrant Dense + BM25 + RRF + Thin LangGraph DAG + citation verifier (reranker disabled).
3. **Config C — CSE-FIA Hybrid + ONNX Cross-Encoder:** Identical to Config A with ONNX-quantized Cross-Encoder reranking enabled (`top-20 → top-5`).

## Reranker Promotion Rule (`ADR-005`)

Config C is promoted to production if MLflow demonstrates **≥ +5% absolute gain** in `Context Precision` or Top-5 `Context Recall` (or lifts `Faithfulness` toward `≥ 0.90`) while keeping median AI Analyst latency **< 10s** and container memory within MacBook Air M3 / beta limits.
