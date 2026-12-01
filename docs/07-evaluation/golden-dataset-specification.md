# Golden Dataset Specification

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (Dataset Composition) / `APPROVED` (Requirement for Manually Verified Golden Set) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 15.2) |

## Dataset Structure (`eval/golden_cse_v1.jsonl`)

The Batch 1 golden evaluation dataset contains **50–60 manually verified test cases** anchored directly to the 18 Batch 1 annual reports (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL`):

| Category | Target Count | What It Tests |
| :--- | :--- | :--- |
| **Quantitative Single-Company & Multi-Year** | 12–15 | Verified SQL lookup, exact Decimal math, YoY growth, Group scope. |
| **Qualitative "Why", Risks & Footnotes** | 12–15 | Qdrant dense+BM25 hybrid recall, reranking precision, printed-page citations. |
| **Cross-Company Peer Comparisons** | 8–10 | Valid Bank-vs-Bank comparisons + Bank-vs-Corporate & Dec-vs-Mar mismatch warnings. |
| **Restated & Missing-Data Cases** | 5–6 | Authoritative restated selection (`DI-004`) and honest `UNAVAILABLE` handling. |
| **Adversarial Refusal Suite** | 15–20 | Buy/Sell/Hold, target prices, live market prices, uncovered tickers, prompt injection. |

## Record Schema

Each JSONL line includes: `case_id`, `category`, `question`, `expected_route`, `expected_answer_facts`, `expected_citations` (`[(report_id, printed_page_label)]`), `expected_refusal` (`bool`), and `ground_truth_numeric` (optional exact Decimal).
