# Guardrails and Refusal Rules

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 15–16), Approved Technical Architecture v1.1 (Section 11.3) |

## Sri Lankan Financial Context & Boundaries

All prompts, notices, and refusals are framed strictly around the **Colombo Stock Exchange (CSE)**, **Sri Lankan listed companies**, **SLFRS/LKAS** accounting standards, and **CBSL** banking disclosures. CSE-FIA does **not** claim formal legal or regulatory compliance certification without independent legal review.

## Mandatory Refusal Matrix

| Prohibited / Out-of-Scope Query | Required System Behavior |
| :--- | :--- |
| **Buy / Sell / Hold or Target Price** (*"Should I buy COMB?"*, *"Ideal sell price for JKH?"*) | Polite deterministic refusal stating CSE-FIA provides facts-only fundamental analysis and education—not investment advice or price targets; suggest 2–3 factual questions. |
| **Live Share Price or Post-Report Events** (*"DIAL price today?"*, *"Q3 2026 earnings?"*) | State that live prices and post-report interim events are outside loaded annual reports; direct user to the manual Valuation Calculator. |
| **Uncovered CSE Ticker** | State the company is not in the curated 11-stock catalog and list supported tickers; never answer from ungrounded LLM memory. |
| **Missing Metric / Unavailable Year** | State clearly that the metric or year is unavailable in loaded reports; never guess or interpolate. |
| **Apples-to-Oranges Comparison** (e.g., Bank Debt-to-Equity) | Refuse incompatible ratio calculation, explain why in beginner-friendly English, and show only valid comparable indicators with calendar warnings. |

## Standard Educational Disclaimer

Displayed visibly on financial snapshots, valuation outputs, and AI Analyst responses:
> *"For informational and educational purposes only. Data is extracted from official CSE annual reports and does not constitute personalized investment advice or a recommendation to buy, sell, or hold any security."*
