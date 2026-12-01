# LLM Provider Integration

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Swappable Adapter `ADR-007`) / `PENDING PRODUCT OWNER APPROVAL` (Specific Cloud Vendor & Monthly Spend Cap) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 7, 11, 17, ADR-007) |

## Provider-Agnostic Adapter Interface

Application logic never calls vendor SDKs directly. All synthesis and lightweight classification calls pass through a swappable `LLMProvider` adapter configured via environment variables:
* **Local Development Mode (`Ollama`):** Runs locally on MacBook Air M3 Metal acceleration at `$0` API cost for offline pipeline development and smoke testing.
* **Production & Evaluation Mode (Low-Cost Cloud LLM API):** Used for reliable citation-grounded synthesis (`>= 0.90` Faithfulness target) and RAGAS benchmarking, avoiding expensive GPU hosting for public beta.

## Resilience & Cost Controls

* **Strict Timeouts & Circuit Breaker:** Prevents hanging requests when an external API degrades.
* **Graceful Degradation (`NFR-008`):** If the LLM adapter fails or hits its billing cap, `/analyst/query` returns a friendly `503` while Layers 1, 2, Valuation Calculator, and Structured Peer Comparison stay 100% online.
* **No Secrets in Code:** API keys are injected exclusively via gitignored `.env` locally or hosting secret vaults in public beta.
