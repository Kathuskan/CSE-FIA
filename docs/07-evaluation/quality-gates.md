# Quality Gates & Exit Thresholds

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (PRD v1.1 Deliverable E Targets) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Deliverable E), Approved Technical Architecture v1.1 (Section 15.1) |

## Approved MVP Exit Thresholds

| Gate Dimension | Approved Threshold | Enforcement Mechanism |
| :--- | :--- | :--- |
| **Published Financial Accuracy** | **100%** exact match on published core metrics (`0` unverified facts) | Mandatory accounting sanity checks + human spot-check gate (`VERIFIED → PUBLISHED`). |
| **Automated Pre-Review Extraction** | **≥ 95%** automated cell accuracy *(productivity metric only — never a publish gate)* | Parser benchmark against manually verified Batch 1 sample. |
| **Calculation Correctness** | **100%** deterministic match (`0` arithmetic errors) | Automated `pytest` suite over all 19 metrics + edge cases. |
| **Citation Correctness** | **≥ 98%** citation accuracy; **0%** fabricated page numbers | Pre-response citation verifier + golden dataset audit. |
| **Retrieval Performance** | **≥ 85%** Context Recall; **≥ +15%** relative lift over Naive RAG | RAGAS evaluation logged in MLflow. |
| **Answer Grounding** | **≥ 0.90** RAGAS Faithfulness score | RAGAS evaluation logged in MLflow. |
| **Hallucination Reduction** | **≥ 50%** hallucination reduction vs. Naive RAG | Comparative MLflow audit. |
| **Refusal Compliance** | **100%** refusal accuracy on adversarial advice/live-price/out-of-scope suite | Automated adversarial test suite. |
| **Beginner Usability** | **100%** tooltip coverage; **≥ 4/5** clarity rating from 3–5 beginner testers | Structured beginner walkthrough before public beta. |
| **Reliability & Latency** | **100%** Layers 1 & 2 uptime during LLM outage; **< 2s** dashboard; **< 10s** median AI response | Fault-injection test + latency benchmark. |
