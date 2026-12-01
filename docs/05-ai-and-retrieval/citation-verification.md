# Citation Verification Gate

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 12.2) |

## Pre-Response Verification Steps

Every AI Analyst draft response passes through a deterministic Python verifier before reaching the user:
1. **Badge Parsing:** Extract all inline citation tokens matching `[<TICKER> <YEAR> AR, p. <LABEL>]`.
2. **Evidence-Set Membership:** Confirm 100% of cited `(report_id, printed_page_label)` pairs exist in the current request's retrieved `EvidenceBundle` (SQL facts + reranked Qdrant chunks). Zero fabricated page numbers are permitted.
3. **Numeric Consistency Check:** Confirm key monetary figures and ratios stated in the prose match the exact verified SQL/Python outputs passed into synthesis.
4. **Refusal / Advice Leak Check:** Scan output for prohibited prescriptive phrases (*"you should buy"*, *"strong buy"*, *"target price"*).

## Failure Handling

* **First Failure:** Trigger one bounded regeneration pass in the Thin LangGraph DAG instructing the LLM to fix the exact violation.
* **Second Failure:** Suppress unverified sentences and return a deterministic evidence-only fallback listing verified SQL facts and cited excerpts—never return an unverified or fabricated citation.
