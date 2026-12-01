# RAGAS and MLflow Integration

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (`ADR-010`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 15.2, ADR-010) |

## Evaluation Stack

* **RAGAS:** Computes standardized `Context Recall`, `Context Precision`, `Faithfulness`, and `Answer Relevancy` over retrieved contexts and generated responses.
* **Custom Deterministic Python Evaluators:**
  * `numeric_exact_match`: Verifies zero arithmetic/extraction drift against ground-truth Decimals.
  * `citation_page_accuracy`: Verifies 100% of cited `(report_id, printed_page_label)` pairs match verified provenance (`0%` fabricated pages).
  * `adversarial_refusal_rate`: Verifies `100%` refusal compliance on prohibited advice/live-price prompts.
* **Local MLflow Tracking Server:** Logs every benchmark run with full reproducibility metadata: `git_commit_sha`, `release_id`, `chunk_size`, `embedding_model`, `reranker_enabled`, `llm_provider`, `orchestrator_mode`, aggregate metrics, and per-question failure CSV artifacts.
