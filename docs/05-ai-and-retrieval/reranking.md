# Reranking Strategy

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (`ADR-005`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 11.1, ADR-005) |

## Benchmark-Gated Activation Policy

Cross-Encoder reranking is preserved in the CSE-FIA architecture and activated via an objective, evidence-driven benchmark gate on the **macOS MacBook Air M3**:

| Configuration | Description | Role in MVP |
| :--- | :--- | :--- |
| **Config A (Baseline)** | Qdrant Dense + BM25 + RRF (no reranker) | Initial Batch 1 MVP baseline (~20–60 ms retrieval latency, minimal RAM). |
| **Config B (Reference)** | Hybrid + PyTorch Cross-Encoder (`ms-marco-MiniLM-L-6-v2`) | Avoided in production due to heavy PyTorch image (1.5–3 GB) and higher CPU RAM. |
| **Config C (Target Optimization)** | Hybrid + **ONNX-quantized Cross-Encoder** (`ONNX Runtime` INT8) | Promoted to production if MLflow proves **≥ +5% absolute gain** in Context Precision or Top-5 Context Recall (or lifts Faithfulness toward ≥ 0.90) while keeping median AI latency **< 10s**. |

## Operational Notes (MacBook Air M3)
* Rerank top-20 RRF candidates down to top-5 evidence chunks (~80–250 ms on M3 CPU via ONNX Runtime, ~150–300 MB RAM).
* Reranker toggle is controlled cleanly via environment configuration (`ENABLE_RERANKER=true|false`) for reproducible A/B runs in MLflow.
