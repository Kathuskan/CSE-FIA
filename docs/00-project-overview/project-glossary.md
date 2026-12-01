# Project Glossary

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `REFERENCE` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Sections 11–12), Approved Technical Architecture v1.1 (Sections 8, 10–12) |

## Sri Lankan Financial & CSE Terms

| Term | Beginner-Friendly Definition |
| :--- | :--- |
| **CSE** | Colombo Stock Exchange — Sri Lanka's official securities exchange. |
| **SLFRS / LKAS** | Sri Lanka Financial Reporting Standards / Sri Lanka Accounting Standards governing listed company financial statements. |
| **CBSL** | Central Bank of Sri Lanka — regulator defining banking disclosure standards (e.g., Basel III CAR, SLFRS 9 Stage 3 ratios). |
| **Group (Consolidated)** | Combined financial results of the parent holding company *plus* all of its subsidiaries. Default MVP scope. |
| **Company (Standalone)** | Financial results of the parent legal entity alone, excluding subsidiary operations. |
| **Restated Figure** | A prior-year comparative figure revised in a later annual report (e.g., due to accounting policy changes or discontinued operations). CSE-FIA preserves both original and restated records. |
| **NIM (Net Interest Margin)** | A bank's core lending profit spread: Net Interest Income divided by Average Interest-Earning Assets. |
| **Cost-to-Income Ratio** | A bank's operating expenses divided by total operating income (lower generally indicates better efficiency). |
| **Stage 3 Impaired Loans** | Under SLFRS 9, loans that are credit-impaired (defaulted or seriously overdue) as a percentage of gross loans. |
| **Tier 1 / Total CAR** | Capital Adequacy Ratio — a bank's regulatory capital buffer relative to risk-weighted assets. |
| **CASA Ratio** | Share of a bank's deposits held in low-cost Current and Savings Accounts. |
| **ROE (Return on Equity)** | Profit attributable to shareholders divided by average shareholders' equity. |
| **DPS (Dividend Per Share)** | Total annual dividend declared per ordinary share for the fiscal year. |
| **NAV per Share** | Net Asset Value (book value) per ordinary share at fiscal year-end. |
| **Operating / Net Margin** | Operating Profit (EBIT) or Profit After Tax (PAT) as a percentage of total Revenue. |
| **Debt-to-Equity** | Total interest-bearing debt divided by total equity (applicable to Corporates, not Banks). |
| **Interest Coverage** | Operating Profit (EBIT) divided by Finance Costs — measures ability to service debt interest. |
| **OCF / FCF** | Operating Cash Flow (cash from core business) and Free Cash Flow (`OCF - Capital Expenditure`). |

## System & Governance Terms

| Term | Definition |
| :--- | :--- |
| **FinancialFact** | Atomic database record representing one financial figure with full temporal, unit, scope, restatement, and page provenance. |
| **Printed Page Label** | Page number printed on the annual report page itself (may be Arabic like `"114"` or Roman numeral like `"xii"`). |
| **PDF Page Index** | 1-based physical page position inside the PDF file (`1` = first page). |
| **Two-Phase Publication** | Coordinated commit promoting verified Qdrant chunks under a `release_id` before atomically flipping `PUBLICATION_RELEASE` in SQL. |
| **RRF (Reciprocal Rank Fusion)** | Rank-merging algorithm combining dense vector search and BM25 keyword search results. |
| **RAGAS / MLflow** | Evaluation framework (RAGAS) and experiment tracker (MLflow) used to benchmark CSE-FIA against a naive RAG baseline. |
