# CSE Financial Intelligence Agent (CSE-FIA) — Product Requirements Document & MVP Specification

| Document Metadata | Value |
| :--- | :--- |
| **Product Name** | CSE Financial Intelligence Agent (CSE-FIA) |
| **Document Type** | Product Requirements Document (PRD) & MVP Specification |
| **Version** | v1.1 (Approved by Product Owner) |
| **Date** | December 1, 2026 |
| **Product Owner** | Human Product Owner (Solo Developer) |
| **Status** | Approved — Ready for Technical Architecture Stage |

> **Governance Note:** All product discovery findings, recommendations (`REC-001`–`REC-006`), open questions (`OQ-001`–`OQ-007`), and MVP success criteria have been reviewed and formally approved by the Product Owner. Technical architecture decisions remain deferred to the upcoming Technical Architecture stage; technical direction items below represent approved discovery inputs, not a finalized system architecture.

---

# Deliverable A — Product Requirements Document (PRD)

## 1. Executive Summary

The **CSE Financial Intelligence Agent (CSE-FIA)** is a beginner-friendly, facts-only fundamental financial intelligence platform designed for Sri Lankan individual retail investors. It transforms dense Colombo Stock Exchange (CSE) annual reports (typically 250–450 pages each) into structured, verified financial snapshots, plain-English explanations, sector-aware peer comparisons, and citation-backed AI answers.

To balance solo-developer feasibility, low operating cost, and high data reliability, the MVP uses a **pre-loaded curated library of 11 popular CSE companies** rolled out in two batches (Batch 1: 6 companies, 18 annual reports assuming availability; Batch 2: 5 companies). The system deliberately excludes live CSE market-data feeds and investment advice, instead combining verified Group (Consolidated) annual-report financials with an optional manual share-price input for live valuation ratios (P/E, P/B, Dividend Yield). The MVP will be validated locally on Batch 1 and launched as a **lightweight, login-free, IP rate-limited public beta** in English.

## 2. Product Vision

Empower everyday Sri Lankan retail investors—regardless of financial or technical background—to understand, evaluate, and compare CSE-listed businesses directly from official annual reports with complete transparency, zero jargon barriers, and verifiable page-level evidence.

## 3. Problem Statement

Individual retail investors on the Colombo Stock Exchange face three compounding barriers when evaluating companies:

1. **Document Overload:** CSE annual reports routinely span 250–450 pages of dense accounting disclosures, footnotes, and multi-column tables that non-accountants lack the time or training to navigate.
2. **Terminology & Comparability Traps:** Beginners struggle to interpret financial metrics, distinguish between Bank and Corporate accounting structures, reconcile Group versus Company figures, normalize units (`LKR '000` vs. `LKR Millions`), and account for differing financial year-ends (December 31 vs. March 31).
3. **Trust & Reliability Gap:** Informal social media tips lack factual grounding, while generic AI PDF tools frequently misread financial tables, ignore parentheses indicating negative numbers, miss restated prior-year figures, or hallucinate unsupported numbers without verifiable page citations.

## 4. Target Users and Personas

**Primary Target Audience (Confirmed):** Sri Lankan individual retail investors who are beginners in financial analysis and want factual company fundamentals without reading full annual reports.

*Note: The personas below are illustrative archetypes synthesized from discovery findings to guide UX and requirements (not real individuals).*

| Persona | Profile | Primary Goals | Key Frustrations |
| :--- | :--- | :--- | :--- |
| **Persona 1: First-Time Retail Investor** | Salaried professional in Sri Lanka exploring CSE stocks for long-term savings and dividends; limited accounting background. | Understand what a company actually does; check if profits and dividends are reliable; learn financial terms in plain English. | Intimidated by 350-page PDFs; unsure what ratios like ROE, NIM, or Stage 3 loans mean; worried about relying on unverified social media rumors. |
| **Persona 2: Developing Self-Directed Investor** | Active CSE retail investor comparing 2–3 familiar blue-chip or bank stocks before deciding where to research further. | Compare multi-year profitability, cash flow vs. profit, debt/safety, and dividends across peers; verify "why" profit or impairments changed. | Manually pulling numbers across multiple PDFs is slow; easily tripped up by Group vs. Company columns, different fiscal year-ends, and restated numbers. |

## 5. User Needs and Pain Points

| Need ID | User Need | Underlying Pain Point |
| :--- | :--- | :--- |
| **UN-001** | Understand a company's business model quickly. | Annual reports bury plain-English business and segment explanations across lengthy chairman/CEO reviews. |
| **UN-002** | Assess profitability, reliability, and dividend sustainability. | Raw income statements, cash flows, and dividend notes are scattered across hundreds of pages. |
| **UN-003** | Learn financial concepts while evaluating real stocks. | Beginners do not know what metrics mean or how to interpret them without leaving the app to search definitions. |
| **UN-004** | Compare peer companies fairly. | Comparing banks to non-banks or Dec 31 to Mar 31 companies leads to misleading conclusions without explicit guardrails. |
| **UN-005** | Check current valuation without complex tools. | Annual reports lack today's share price, preventing immediate P/E, P/B, and Dividend Yield checks. |
| **UN-006** | Trust every number and AI explanation. | Users cannot blindly trust AI outputs unless every figure and narrative claim links back to the exact annual report and printed page. |

## 6. Product Goals and Measurable Outcomes

| Goal ID | Product Goal | Measurable Outcome (Approved) |
| :--- | :--- | :--- |
| **PG-001** | Deliver verified, zero-fabrication fundamental data for curated CSE companies. | 100% verified accuracy on published core metrics, ≥95% automated pre-review extraction accuracy, and 100% deterministic Python calculation. |
| **PG-002** | Make CSE annual report analysis accessible to financial and technical beginners. | 100% of displayed financial metrics include inline plain-English tooltips; ≥4/5 clarity rating from 3–5 beginner Sri Lankan retail testers. |
| **PG-003** | Establish verifiable trust through exact source provenance. | ≥98% citation accuracy across the evaluation set and 0% fabricated page numbers; every material figure and claim carries a clickable citation. |
| **PG-004** | Quantitatively outperform naive RAG on CSE filings. | ≥85% Context Recall (≥+15% relative lift over naive RAG), ≥0.90 Faithfulness, and ≥50% hallucination reduction tracked via RAGAS and MLflow. |
| **PG-005** | Ship a maintainable MVP rapidly as a solo developer on a low-cost stack. | Batch 1 (6 companies, up to 18 reports) validated end-to-end before Batch 2 expansion, followed by a lightweight public beta release. |

## 7. Product Scope

### 7.1 Confirmed Curated Company Catalog (11 Companies)

| Rollout Batch | Ticker | Company Name | Sector Schema | Financial Year-End | Initial Report Target |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Batch 1** | `COMB` | Commercial Bank of Ceylon PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `HNB` | Hatton National Bank PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `SAMP` | Sampath Bank PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `DIAL` | Dialog Axiata PLC | Corporate (Non-Bank) | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `JKH` | John Keells Holdings PLC | Corporate (Non-Bank) | March 31 | 3 latest consecutive annual reports |
| **Batch 1** | `ACL` | ACL Cables PLC | Corporate (Non-Bank) | March 31 | 3 latest consecutive annual reports |
| **Batch 2** | `HHL` | Hemas Holdings PLC | Corporate (Non-Bank) | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `HAYL` | Hayleys PLC | Corporate (Non-Bank) | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `SINS` | Singer (Sri Lanka) PLC | Corporate (Non-Bank) | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `LIOC` | Lanka IOC PLC | Corporate (Non-Bank) | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `PKME` | Digital Mobility Solutions Lanka PLC (PickMe) | Corporate (Non-Bank) | March 31 | Available official CSE annual reports only (pre-IPO prospectus excluded; shorter history labeled explicitly) |

*Note: Batch 1 expects 18 annual reports (6 companies × 3 years), assuming availability. Unavailable or missing years must be explicitly documented in the catalog and UI; unrelated reporting periods must never be silently substituted.*

### 7.2 Scope Boundaries Summary

* **In Scope (MVP):** Pre-loaded curated catalog (Batch 1 validated first, then Batch 2), Curated Company Directory home screen + top-level Companies/Compare navigation, 3-layer beginner UX (Company Basics, Financial Health Snapshot with Group/Consolidated default, Peer Comparison & AI Analyst), manual share-price valuation calculator, inline financial term tooltips, clickable source-excerpt preview, curated beginner starter questions, offline ingestion and verification pipeline, exact page citations, strict refusal guardrails, English-only interface, RAGAS + MLflow benchmarking, and deployment as a lightweight public beta (no login, IP rate-limited).
* **Deferred to V2:** Full standalone Beginner Financial Knowledge Base articles, quarterly interim financial statements, broader CSE sector expansion beyond the 11 curated companies, optional user PDF uploads, Group vs. Company UI toggle, and potential Sinhala/Tamil language support (to be decided in V2).
* **Explicitly Excluded:** Buy/Sell/Hold recommendations, target price predictions, personalized portfolio/investment advice, paid live CSE market-data feeds, automated CSE web scraping for live prices, and public re-hosting of raw annual report PDFs.

## 8. Functional Requirements

| Req ID | Module | Requirement Description | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| **FR-001** | Company Catalog | Maintain a curated catalog of the 11 approved CSE companies with ticker, legal name, sector classification (Bank vs. Corporate), financial year-end, available annual report years, and documented missing/unavailable years. | Must | Approved |
| **FR-002** | Company Catalog | Enforce phased rollout support so Batch 1 (6 companies) can be ingested, validated, and operated independently before Batch 2 (5 companies) is enabled. | Must | Approved |
| **FR-003** | Layer 1 — Company Basics | Display plain-English company overview, core business description ("what the company does"), main revenue segments, sector, financial year-end, and list of loaded annual report years with source citations. | Must | Approved |
| **FR-004** | Layer 2 — Financial Health Snapshot | Display verified multi-year Group (Consolidated) financial trends (falling back to Company only when no Group exists) covering profitability, cash flow vs. reported profit, dividend history, and sector-appropriate financial safety metrics (Bank schema vs. Corporate schema). | Must | Approved |
| **FR-005** | Layer 2 — Financial Health Snapshot | Display plain-English explanations of key risks disclosed in the company's annual reports, each grounded with exact annual report and printed page citations. | Must | Approved |
| **FR-006** | Layer 2 — Beginner Tooltips | Provide inline hover/click tooltips ("hidden labels") explaining every displayed financial term and ratio in beginner-friendly language. | Must | Approved |
| **FR-007** | Layer 2 — Share Info & Valuation Calculator | Display historical annual share-price highs and lows extracted from annual report *Share Information* sections (preserving exact reporting period and basis) when disclosed. | Should | Approved |
| **FR-008** | Layer 2 — Valuation Calculator | Allow the user to manually enter a current share price (LKR) and deterministically compute P/E, P/B, and Dividend Yield using verified financial figures, clearly labeling the reporting period, basis (Group/Company), and calculation assumptions. | Must | Approved |
| **FR-009** | Layer 3 — Peer Comparison | Allow side-by-side comparison of 2 or more curated companies across matching financial metrics and multi-year periods using verified structured data. | Must | Approved |
| **FR-010** | Layer 3 — Peer Comparison Guardrails | Automatically detect and display prominent warnings when a user compares companies with mismatched sectors (Bank vs. Corporate), mismatched financial year-ends (Dec 31 vs. Mar 31), or incomparable/missing reporting periods. | Must | Approved |
| **FR-011** | Layer 3 — AI Analyst | Provide an interactive AI analyst interface where users can ask natural-language questions about single companies, multi-year trends, or cross-company comparisons grounded exclusively in loaded annual reports. | Must | Approved |
| **FR-012** | AI Analyst — Routed Execution | Route incoming queries through a predictable workflow: Classify query → Retrieve verified structured figures and/or narrative passages → Execute deterministic Python calculations → Synthesize beginner-friendly answer with citations. | Must | Approved |
| **FR-013** | Financial Calculation Engine | Execute all financial ratios, growth rates, valuation calculations, and cross-company numeric comparisons via deterministic Python functions—never via LLM mental arithmetic. | Must | Approved |
| **FR-014** | Citation Management | Attach clickable source citations to every verified financial figure, risk bullet, and material AI analytical claim, identifying the annual report, printed page number (and PDF index internally), and linking to official CSE/company sources without re-hosting full PDFs. | Must | Approved |
| **FR-015** | Citation Management | Allow users to click a citation to inspect the supporting source excerpt or structured provenance record behind the claim for fast verification. | Should | Approved |
| **FR-016** | Data Integrity & Missing Data | Clearly distinguish between **Reported** figures (directly from statements), **Derived** figures (calculated in Python), and **Unavailable** figures (not disclosed or unreadable in the report), without fabricating values. | Must | Approved |
| **FR-017** | Refusal & Boundary Guardrails | Refuse requests for Buy/Sell/Hold advice, target prices, live market prices, future predictions, or information outside loaded annual reports, explaining the limitation clearly and redirecting to available factual analysis. | Must | Approved |
| **FR-018** | Evaluation & Monitoring | Provide an offline evaluation pipeline using RAGAS and MLflow to benchmark CSE-FIA against a naive RAG baseline on retrieval recall, citation accuracy, answer grounding, and hallucination reduction. | Must | Approved |
| **FR-019** | Beginner Starter Prompts | Display curated beginner-friendly example questions on company and comparison views to reduce blank-screen friction. | Should | Approved |
| **FR-020** | Entry Point & Navigation | Provide a Curated Company Directory home screen (grouped into Sri Lankan Banks and Non-Bank Companies with a quick search box) and top-level navigation between **Companies** and **Compare**, leading into each company's 3-layer profile. | Must | Approved |

## 9. Non-Functional Requirements

| Req ID | Category | Requirement Description | Priority | Status |
| :--- | :--- | :--- | :--- | :--- |
| **NFR-001** | Accuracy & Grounding | Zero fabricated financial figures; all numeric derivations must be reproducible via deterministic Python code from verified database records. | Must | Approved |
| **NFR-002** | Latency (Dashboard) | Pre-loaded Company Basics (Layer 1) and Financial Health Snapshot (Layer 2) load in under 2 seconds from the structured database. | Should | Approved |
| **NFR-003** | Latency (AI Analyst) | End-to-end AI analyst responses (classification, hybrid retrieval, reranking, Python math, synthesis) complete within 10 seconds median under typical operation. | Should | Approved |
| **NFR-004** | Cost & Local-First Operation | Core storage, structured DB, vector/BM25 retrieval, and local reranking run locally/low-cost; LLM provider is swappable via an abstraction layer (local Ollama for dev, low-cost cloud API for production). | Must | Approved |
| **NFR-005** | Traceability & Auditability | Every structured metric row stores provenance metadata: company ticker, fiscal year, statement type, scope (Group/Company), original unit, normalized unit, printed page number, PDF page index, restatement flag, and official source URL. | Must | Approved |
| **NFR-006** | Usability (Beginner-Friendly) | All UI copy and AI explanations use clear, jargon-free English accessible to first-time retail investors, with non-intrusive inline definitions for every financial term. | Must | Approved |
| **NFR-007** | Maintainability (Solo Dev) | Ingestion, validation, calculation, retrieval, and evaluation pipelines are modular, repeatable, and maintainable by a solo developer using AI coding agents, avoiding unnecessary multi-agent complexity. | Must | Approved |
| **NFR-008** | Reliability & Graceful Degradation | If the external LLM API is unavailable or rate-limited, Layers 1 and 2 (Company Basics, Verified Financial Health Snapshot, Valuation Calculator, Structured Peer Table) remain 100% operational. | Must | Approved |
| **NFR-009** | Deployment & Abuse Control | Validate locally on Batch 1 first, then deploy as a lightweight, login-free public beta protected by IP-based rate limiting and LLM API spend guardrails. | Must | Approved |
| **NFR-010** | Language Scope | MVP interface, tooltips, and AI analyst responses are strictly English-only (plain, beginner-friendly English); multilingual support is deferred for V2 evaluation. | Must | Approved |

## 10. User Journeys and Workflows

**Approved Entry Point & Navigation Structure (`OQ-001` / `REC-002`):**
* **Home Screen:** Curated Company Directory with a quick ticker/name search box and two clean card groups—**Sri Lankan Banks** (`COMB`, `HNB`, `SAMP`) and **Non-Bank Companies** (`JKH`, `DIAL`, `ACL`, plus Batch 2 once enabled).
* **Top Navigation:** Persistent navigation switching between **Companies** (Directory & 3-Layer Company Profile) and **Compare** (Peer Comparison workspace).

### Journey 1: First-Time Company Understanding (Home → Layers 1 & 2)
1. User lands on the **Curated Company Directory** and clicks a company card (e.g., `COMB` or `JKH`) or filters via the search box.
2. System opens the Company Profile starting with **Layer 1 (Company Basics)**: plain-English overview, revenue segments, sector, fiscal year-end, and covered annual report years.
3. User moves smoothly to **Layer 2 (Financial Health Snapshot)**: views 3-year Group (Consolidated) trends (profitability, cash flow vs. profit, dividends, sector-specific safety ratios) and plain-English risks with citation badges.
4. User hovers/clicks on an unfamiliar metric (e.g., *Stage 3 Impaired Loans* or *Interest Coverage*) to read its beginner-friendly tooltip, or clicks a citation badge to inspect the supporting excerpt and official source link.

### Journey 2: Quick Valuation Check with Manual Share Price (Layer 2)
1. On a company's Financial Health Snapshot, user locates the **Valuation Calculator**.
2. User enters today's CSE share price in LKR (e.g., `125.50`).
3. System validates input (positive numeric value), runs deterministic Python calculations using verified EPS, NAV per share, and DPS from the latest loaded annual report, and outputs **P/E**, **P/B**, and **Dividend Yield**.
4. System explicitly displays the fiscal year-end, Group/Company basis, and calculation formulas/assumptions (and marks any ratio `Unavailable` if an underlying input is missing).

### Journey 3: Cross-Company Peer Comparison (Compare View — Layer 3)
1. User clicks **Compare** in top navigation and selects two or more companies (e.g., `COMB` vs. `SAMP`, or `COMB` vs. `JKH`).
2. System checks sector and fiscal year-end compatibility:
   * *Same sector & calendar (`COMB` vs. `SAMP`):* Displays aligned Bank ratio comparison table with multi-year trends and citations.
   * *Mismatched sector or calendar (`COMB` vs. `JKH`):* Displays a clear warning banner explaining why Bank vs. Corporate metrics and Dec 31 vs. Mar 31 periods are not directly apples-to-apples, and restricts comparison to safe overlapping indicators (e.g., ROE, DPS, Net Profit trend) with explicit calendar labels.

### Journey 4: Evidence-Backed Deep Dive via AI Analyst (Layer 3)
1. User clicks a curated starter question or types a natural-language question (e.g., *"Why did HNB's impairment charges change in 2024 compared to 2023?"* or *"Compare COMB and SAMP's dividend consistency over the last 3 years."*).
2. System classifies the query, checks scope/compliance guardrails, retrieves verified structured numbers (if quantitative) and reranked narrative chunks (if qualitative), runs Python calculations where needed, and synthesizes a plain-English response.
3. Every financial figure and factual claim displays a clickable citation (e.g., `[HNB 2024 AR, p. 142]`) with an inline source-excerpt preview and official external link.
4. If the user asks *"Should I buy HNB tomorrow?"*, the system refuses politely, states it provides facts only, and offers factual metrics to review instead.

## 11. Financial Metric Requirements

### 11.1 Global Metric Rules (Approved)
1. **Consolidated Default (Approved — `REC-001`):** Display **Group (Consolidated)** figures by default across the MVP whenever a company has subsidiaries, falling back to **Company (Standalone)** only when no Group statement exists, and always labeling the basis explicitly (`Group` or `Company`). A Group/Company UI toggle is deferred to V2.
2. **Unit Normalization:** Normalize all monetary amounts to a single canonical internal unit (e.g., `LKR Millions` for display, exact `LKR` or `LKR Thousands` internally) while preserving the original reported unit in provenance metadata.
3. **Missing Disclosures:** Not every metric is disclosed in every annual report. If a reported metric or required formula input is absent or ambiguous, display **`Not Disclosed / Unavailable`** with an explanation—never estimate or fabricate.
4. **Reported vs. Derived Tagging:** Every displayed metric must indicate whether it is **Directly Reported** in the annual report (e.g., bank-disclosed NIM or CAR) or **Derived via Python** from reported line items.

### 11.2 Bank Ratio Schema (`COMB`, `HNB`, `SAMP`)

| Metric | Basis / Source | Standard Formula / Definition | Reporting-Period Rule | Missing-Data Rule |
| :--- | :--- | :--- | :--- | :--- |
| **Net Interest Margin (NIM)** | Reported (preferred) or Derived | `Net Interest Income / Average Interest-Earning Assets × 100%` (prefer bank's CBSL-basis disclosed NIM if stated) | Full fiscal year (12M ended Dec 31) | Mark unavailable if neither disclosed nor inputs exist |
| **Cost-to-Income Ratio** | Reported (preferred) or Derived | `Total Operating Expenses / Total Operating Income × 100%` (note whether VAT/SSCL on financial services is included per bank definition) | Full fiscal year (Dec 31) | Flag definition variance across banks if applicable |
| **Stage 3 Impaired Loans (Ratio)** | Reported (SLFRS 9 / CBSL basis) | `Impaired Loans (Stage 3) / Total Gross Loans & Advances × 100%` (specify Gross vs. Net of impairment allowance) | As at balance sheet date (Dec 31) | Do not substitute old NPL definitions silently; label exact basis |
| **Tier 1 Capital Adequacy Ratio** | Reported (CBSL Basel III) | `Tier 1 Capital / Risk-Weighted Assets × 100%` | As at balance sheet date (Dec 31) | Must be taken directly from regulatory disclosure; never guessed |
| **Total Capital Adequacy Ratio** | Reported (CBSL Basel III) | `Total Capital (Tier 1 + Tier 2) / Risk-Weighted Assets × 100%` | As at balance sheet date (Dec 31) | Must be taken directly from regulatory disclosure |
| **CASA Ratio** | Reported (preferred) or Derived | `(Current Accounts + Savings Accounts) / Total Customer Deposits × 100%` | As at balance sheet date (Dec 31) | Mark unavailable if deposit breakdown is not disclosed |
| **Return on Equity (ROE)** | Reported (preferred) or Derived | `Profit Attributable to Equity Holders / Average Shareholders' Equity × 100%` | Full fiscal year (Dec 31) | Explicitly label Average vs. Closing equity if derived |
| **Dividend Per Share (DPS)** | Reported | Total cash/scrip dividend declared per ordinary voting share for the financial year (distinguish Voting vs. Non-Voting where applicable) | Fiscal year declared | Show `LKR 0.00` only if explicitly declared zero; otherwise `Not Disclosed` |

### 11.3 Corporate Ratio Schema (`DIAL`, `JKH`, `ACL`, `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`)

| Metric | Basis / Source | Standard Formula / Definition | Reporting-Period Rule | Missing-Data Rule |
| :--- | :--- | :--- | :--- | :--- |
| **Revenue** | Reported | Total consolidated revenue / turnover from continuing operations | Full fiscal year (Dec 31 or Mar 31) | Label discontinued operations separately if restated |
| **Operating Margin** | Derived (or Reported) | `Operating Profit (EBIT) / Revenue × 100%` | Full fiscal year | Mark unavailable if Revenue = 0 or EBIT not isolatable |
| **Net Profit Margin** | Derived (or Reported) | `Profit After Tax (PAT) / Revenue × 100%` (specify Total PAT vs. Attributable to Equity Holders) | Full fiscal year | Mark unavailable if Revenue = 0 |
| **Debt-to-Equity** | Derived (or Reported) | `Total Interest-Bearing Debt (incl. Lease Liabilities if stated) / Total Equity` | As at fiscal year-end | Flag negative equity explicitly; do not show misleading ratio |
| **Interest Coverage** | Derived (or Reported) | `Operating Profit (EBIT) / Finance Costs (Interest Expense)` | Full fiscal year | If Finance Costs = 0 or net finance income, display `N/A (No net interest expense)` |
| **Cash Flow** | Reported & Derived | Operating Cash Flow (OCF), Free Cash Flow (`OCF - Capital Expenditure`), and `OCF / Net Profit` comparison | Full fiscal year | Clearly separate Operating vs. Free Cash Flow |
| **Return on Equity (ROE)** | Derived (or Reported) | `Profit Attributable to Equity Holders / Average Equity Attributable to Owners × 100%` | Full fiscal year | Flag negative equity; label Average vs. Closing equity |
| **Dividend Per Share (DPS)** | Reported | Total dividend declared per ordinary share for the financial year | Fiscal year declared | Show `LKR 0.00` only if explicitly zero; otherwise `Not Disclosed` |

### 11.4 Manual Share-Price Valuation Calculator Metrics

| Metric | Formula | Required Verified Input from Report | Edge-Case Handling |
| :--- | :--- | :--- | :--- |
| **P/E Ratio** | `User Share Price / Basic EPS` | Basic Earnings Per Share (latest loaded annual report) | If `EPS <= 0`, display `N/A (Loss-making period)` instead of a negative P/E |
| **P/B Ratio** | `User Share Price / Net Asset Value (NAV) per Share` | Net Asset Value (Book Value) per Share (latest loaded annual report) | If `NAV <= 0`, display `N/A (Negative book value)` |
| **Dividend Yield** | `(Annual DPS / User Share Price) × 100%` | Total Annual DPS (latest loaded annual report) | If `DPS = 0`, display `0.00%`; if DPS unavailable, display `Unavailable` |

*All valuation outputs must display the exact reporting period of the denominator (e.g., "Based on FY ended 31 Mar 2025 Group Basic EPS of LKR X.XX [2025 AR, p. YY]") and note that annual-report figures may lag recent quarterly performance.*

## 12. Data Ingestion and Validation Requirements

### 12.1 CSE-Specific Data Integrity Requirements (All 9 Mandatory)

| Integrity ID | CSE Challenge | Mandatory Handling Requirement |
| :--- | :--- | :--- |
| **DI-001** | **Group vs. Company columns** | Extraction must explicitly parse column headers to separate `Group` and `Company` figures and store `entity_scope` on every record. Never merge or confuse columns. |
| **DI-002** | **Unit normalization (`LKR '000` vs. `LKR Mn`)** | Detect table-level and footnote-level scale headers (e.g., `Rs. '000`, `LKR Millions`, `Rs.`) and convert to a canonical numeric scale while preserving the raw unit in metadata. |
| **DI-003** | **Parentheses as negative values** | Parser must interpret accounting parentheses such as `(1,250)` as `-1250` across all financial statements and tables, never stripping brackets into positive numbers. |
| **DI-004** | **Restated comparative figures** | When a newer annual report restates a prior year's comparative column, treat the latest report's comparative figure as authoritative, set `is_restated = true`, and record both the authoritative report citation and restatement note. |
| **DI-005** | **Dec 31 vs. Mar 31 financial calendars** | Store exact `fiscal_year_end` (`YYYY-MM-DD`) on every record and surface calendar differences prominently during cross-company comparisons. |
| **DI-006** | **Consolidated vs. standalone information** | Clearly tag and display whether metrics, ratios, and narrative claims refer to Consolidated (Group) or Standalone (Company) results. |
| **DI-007** | **Printed page numbers vs. PDF page indices** | Extract and store both `printed_page_number` (displayed to users in citations) and `pdf_page_index` (used internally for verification and snippet extraction). |
| **DI-008** | **Missing, illegible, scanned, or ambiguous tables** | Flag low-confidence, scanned, rotated, or malformed tables into an ingestion exception queue for manual inspection or OCR fallback; never silently ingest unverified guesses. |
| **DI-009** | **Different metric definitions across companies** | Store company-specific metric definition notes (e.g., whether Cost-to-Income includes financial-services taxes, or Gross vs. Net Stage 3 ratio) and display comparability footnotes when peers differ. |

### 12.2 Offline Verification Requirements
Every ingested annual report must pass a structured verification gate before being marked `published` for user access:
1. **Accounting Equation Checks:** Verify `Total Assets == Total Liabilities + Total Equity` (within rounding tolerance) and `Profit Before Tax - Tax Expense ≈ Profit After Tax` where applicable.
2. **Data Type & Unit Validation:** Validate numeric types, sign conventions, percentage bounds (e.g., CAR, CASA, margins), and unit consistency across statements.
3. **Reporting-Period Validation:** Verify consecutive fiscal years, non-overlapping periods, and correct `fiscal_year_end` alignment.
4. **Source-Page Traceability:** Confirm 100% of verified database rows contain non-null report ID, printed page number, and PDF page index.
5. **Human-in-the-Loop Spot Verification:** For the 11 curated companies (starting with Batch 1), generate a concise verification summary sheet comparing extracted key metrics against the original PDF pages for solo-developer sign-off before publishing.
6. **Provenance Labeling:** Tag every output field as `Reported`, `Derived`, or `Unavailable`.

## 13. Citation and Trust Requirements

* **Exact Citation Format:** Every financial metric, risk item, and material AI claim must display a clickable citation badge identifying the company, annual report year, and printed page—for example: `[COMB 2024 AR, p. 114]`.
* **Official External Linking (No Full PDF Re-Hosting):** Raw PDFs remain internal to the ingestion pipeline. Public citation links must point to the official CSE filing page or the company's official Investor Relations annual report URL (clearly indicating the printed page to inspect).
* **Citation Integrity Rule:** The AI analyst must never fabricate a page number or cite a page that does not contain the stated fact. If retrieval cannot locate a verifiable page for a claim, the claim must be omitted or flagged as unverified/unavailable.
* **Source Excerpt Verification (Approved — `REC-003`):** Clicking a citation reveals the short verbatim text snippet or structured table row metadata used to support the claim alongside the official external link, enabling fast user verification.

## 14. AI Analyst Requirements

> **Architecture Status Note:** The technical direction below is an approved input for the upcoming Technical Architecture stage—not a finalized system architecture.

* **Routed Analytical Workflow:** Process queries deterministically through: (1) Query Classification & Guardrail Check → (2) Structured DB Lookup and/or Hybrid Narrative Retrieval (Qdrant + BM25 + Cross-Encoder reranking, with ONNX quantization proposed) → (3) Deterministic Python Calculation → (4) Grounded Plain-English Synthesis with Citations.
* **Two-Layer Separation:** Quantitative lookups, multi-year trends, and cross-company ratio comparisons must pull from the **verified structured database**; qualitative "why" questions, management commentary, risks, and footnotes must pull from the **hybrid narrative retrieval layer**.
* **Beginner-Friendly Synthesis:** Explain financial answers in plain English, define technical terms inline when introduced, and explicitly note fiscal year-ends and Group/Company scope.
* **Provider Abstraction:** Maintain a swappable LLM interface supporting local Ollama (for offline development) and a low-cost cloud LLM API (for reliable citation-grounded production inference).
* **Mandatory Disclaimers:** Display the approved non-advice educational disclaimer visibly within the AI analyst experience.

## 15. Error Handling and Refusal Behavior

| Scenario | Required System Behavior |
| :--- | :--- |
| **Buy / Sell / Hold or Target Price Request** (e.g., *"Should I buy COMB now?"*, *"What is the ideal sell price for JKH?"*) | Politely refuse to give investment advice or price targets. Explain that CSE-FIA provides facts-only fundamental analysis from annual reports, and offer objective metrics the user can review (e.g., profitability, dividend history, key risks). |
| **Live Share Price or Post-Report Events** (e.g., *"What is DIAL's share price today?"*, *"What happened in Q3 2026?"*) | Explicitly state that live market prices and interim/post-report events are outside the loaded annual reports. Direct the user to the manual share-price calculator if they want to compute current valuation ratios. |
| **Uncovered CSE Company** (e.g., asking about a ticker outside the 11 curated stocks) | Clearly state the company is not currently in the curated library and list the supported companies. Never answer from ungrounded LLM memory. |
| **Missing Metric or Unavailable Report Year** (e.g., `PKME` 3 years ago, or an undisclosed ratio) | State clearly that the metric or reporting period is unavailable in the loaded annual reports. Do not guess, interpolate, or substitute another year. |
| **Mismatched Comparison** (e.g., comparing `COMB` and `ACL` on Debt-to-Equity) | Refuse apples-to-oranges ratio calculations (like Bank Debt-to-Equity), explain why in beginner-friendly terms, and show only valid comparable metrics with calendar mismatch warnings. |
| **Invalid Manual Share-Price Input** (e.g., `0`, `-50`, non-numeric text, extreme/blank input) | Reject input gracefully with a clear inline validation message requesting a positive numeric LKR share price; clear stale valuation outputs. |
| **Citation Verification Failure** (e.g., generated answer contains uncited numbers or broken page mapping) | Block or flag the uncited claim before display; fall back to returning only verified structured facts or a clear "insufficient grounded evidence in loaded reports" message. |
| **LLM / Retrieval Backend Error** | Display a friendly error message in the AI analyst panel while keeping Layers 1 and 2 (pre-loaded structured data, valuation calculator, and structured peer table) 100% usable. |

## 16. Security, Privacy, and Legal Considerations

* **SEC Sri Lanka Regulatory Boundary & Approved Disclaimer (`OQ-006`):** CSE-FIA is strictly an educational and factual data-extraction platform. It must never provide personalized financial advice, trade execution, buy/sell ratings, or price predictions. The following approved disclaimer must be visibly displayed on financial snapshots, valuation outputs, and AI chat responses:
  > *"For informational and educational purposes only. Data is extracted from official CSE annual reports and does not constitute investment advice or a recommendation to buy, sell, or hold any security."*
* **Copyright & Annual Report Distribution:** Annual reports are public corporate disclosures, but full PDFs remain copyrighted works of the issuing companies. Raw PDFs must be stored internally for parsing/indexing only; public citations must link to official CSE/company URLs and display only factual data and short, fair-use supporting excerpts.
* **Privacy & Public Beta Controls (`OQ-003`):** The lightweight public beta requires no user login, brokerage credentials, CDS account numbers, or personal financial holdings (zero PII collected), and must enforce IP-based rate limiting and LLM API spend caps to prevent abuse.
* **Prompt Injection & Input Sanitization:** Sanitize user chat inputs and manual numeric inputs; enforce strict system-level refusal prompts and parameterized database queries (never allow raw LLM-generated SQL to mutate the database).

## 17. Constraints and Dependencies

* **Solo Developer Constraint:** Built by one developer assisted by AI coding agents; requirements prioritize simplicity, deterministic pipelines, and low operational overhead.
* **Timeline Constraint:** Ship a working MVP as soon as practical—achieved by validating Batch 1 (6 companies) end-to-end locally before expanding to Batch 2 (5 companies) and launching the lightweight public beta.
* **Budget Constraint:** Low-cost and local-first development (local database, local Qdrant/BM25/ONNX reranker, Ollama for local dev, low-cost cloud LLM API with spend caps for production beta).
* **External Dependencies:** Availability and readability of official CSE annual report PDFs (including `PKME`'s shorter listed history); stability and pricing of the chosen low-cost cloud LLM API; quality of open-source table-aware PDF parsing tools on Sri Lankan report layouts.

## 18. Risks and Mitigations

| Risk ID | Risk Description | Likelihood | Impact | Mitigation Strategy |
| :--- | :--- | :--- | :--- | :--- |
| **RSK-001** | Complex CSE PDF layouts (rotated tables, multi-column spreads, scanned pages) cause extraction errors. | High | High | Offline ingestion with automated accounting equation checks, parentheses-to-negative parsing, and human spot-verification before publishing. |
| **RSK-002** | Silent errors from mixing Group vs. Company columns, LKR '000 vs. Millions, or restated prior-year figures. | High | High | Mandatory schema metadata (`entity_scope`, `raw_unit`, `is_restated`), explicit validation rules, and authoritative latest-report comparative policy. |
| **RSK-003** | Small local LLMs hallucinate citations or fail strict refusal guardrails. | Medium | High | Keep LLM provider swappable; use deterministic Python for all math and a reliable low-cost cloud LLM API for production synthesis; measure via RAGAS + MLflow. |
| **RSK-004** | Scope creep (building full Knowledge Base articles or all 11 companies at once) delays MVP launch. | Medium | High | Strict MoSCoW prioritization; ship Batch 1 (6 companies) end-to-end first; restrict V1 education to inline tooltips. |
| **RSK-005** | Retail users misinterpret facts-only outputs as investment advice or rely on stale annual-report figures. | Medium | High | Prominent reporting-period labels on every metric, clear "annual reports only" notices, and persistent approved non-advice disclaimers. |
| **RSK-006** | Public beta traffic spikes cause unexpected LLM API costs. | Medium | Medium | Enforce IP-based rate limiting, daily/monthly API spend caps, and graceful degradation keeping Layers 1 & 2 online if AI chat is throttled. |

## 19. Open Questions (All Resolved & Approved)

| ID | Question | Approved Resolution | Status |
| :--- | :--- | :--- | :--- |
| **OQ-001** | Primary application entry point and navigation structure. | **Curated Company Directory** home screen (Banks vs. Non-Banks + search bar) with top-level **Companies** and **Compare** navigation leading into each company's 3-layer profile. | **Approved** |
| **OQ-002** | Group (Consolidated) default vs. Group/Company toggle in MVP. | Default strictly to **Group (Consolidated)** in V1 (falling back to Company only if no Group exists) with explicit labeling; defer toggle to V2. | **Approved** |
| **OQ-003** | MVP deployment target. | Validate locally on Batch 1 first, then deploy as a **lightweight public beta** (no login, IP rate-limited). | **Approved** |
| **OQ-004** | Handling of `PKME` (PickMe) in Batch 2. | Ingest **available official CSE annual reports only** (excluding pre-IPO prospectus) and label available years transparently. | **Approved** |
| **OQ-005** | Language scope for MVP. | **English-only** for V1; multilingual support (Sinhala/Tamil) to be decided in V2. | **Approved** |
| **OQ-006** | Exact SEC-conscious non-advice disclaimer wording. | Approved standard educational disclaimer wording (see Section 16). | **Approved** |
| **OQ-007** | Final numeric targets for Deliverable E (MVP Success Criteria). | All proposed numeric targets in Deliverable E approved. | **Approved** |

---

# Deliverable B — MVP Definition (MoSCoW Prioritization)

## 1. Must-Have MVP Functionality (`Must`)

| ID | Capability | Rationale | Status |
| :--- | :--- | :--- | :--- |
| **MVP-M01** | Curated 11-company catalog with Batch 1 (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — 3 years each, 18 reports target) validated end-to-end before Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`). | Core confirmed data scope and solo-build de-risking strategy. | Approved |
| **MVP-M02** | Offline annual report ingestion, table-aware parsing, CSE integrity rules (`DI-001` to `DI-009`), accounting sanity checks, and verified structured database storage. | Guarantees zero-hallucination hard numbers and catches CSE-specific traps before users see data. | Approved |
| **MVP-M03** | Curated Company Directory home screen + Layer 1 (Company Basics) & Layer 2 (Financial Health Snapshot using Group/Consolidated default, Bank vs. Corporate schemas, cash flow vs. profit, dividends, and cited plain-English risks). | Delivers immediate beginner value without blank-chatbox friction. | Approved |
| **MVP-M04** | Inline hover/click beginner tooltips for every displayed financial metric and term. | Core differentiator for financial and technical beginners. | Approved |
| **MVP-M05** | Manual current share-price valuation calculator (P/E, P/B, Dividend Yield) with reporting-period and assumption labels. | Answers retail valuation questions cleanly without paid CSE price feeds. | Approved |
| **MVP-M06** | Layer 3 Peer Comparison with automatic warnings for mismatched sectors, fiscal year-ends, and missing periods. | Prevents misleading apples-to-oranges comparisons across CSE sectors. | Approved |
| **MVP-M07** | Layer 3 AI Analyst using the routed workflow (Classify → Structured DB + Hybrid Retrieval/Reranking → Deterministic Python Math → Cited Synthesis) with swappable LLM provider. | Core agentic financial intelligence capability. | Approved |
| **MVP-M08** | Exact clickable citations (`[Company Year AR, p. X]`) linking to official CSE/company sources, Reported/Derived/Unavailable labeling, approved non-advice disclaimers, and strict refusal guardrails. | Non-negotiable trust and regulatory boundary. | Approved |
| **MVP-M09** | RAGAS + MLflow evaluation pipeline benchmarking CSE-FIA against a naive RAG baseline. | Quantitatively proves retrieval recall, citation accuracy, and hallucination reduction. | Approved |
| **MVP-M10** | Graceful degradation keeping Layers 1 & 2 operational if LLM API fails, plus IP rate limiting for lightweight public beta. | Ensures public beta reliability and cost protection. | Approved |

## 2. Necessary Supporting Functionality (`Should`)

| ID | Capability | Rationale | Status |
| :--- | :--- | :--- | :--- |
| **MVP-S01** | Historical annual share-price high/low display from annual report *Share Information* sections. | Adds historical price context strictly from within annual reports. | Approved |
| **MVP-S02** | Clickable source-excerpt / provenance drawer for citations (`FR-015`). | Lets beginners verify the exact excerpt or table row in seconds. | Approved |
| **MVP-S03** | Curated starter questions per company/comparison view (`FR-019`). | Eliminates blank-chatbox paralysis for beginners. | Approved |
| **MVP-S04** | Ingestion exception report & spot-check verification sheet for solo-developer sign-off. | Keeps offline verification fast and auditable across 18–30+ PDFs. | Approved |

## 3. Deferred V2 Functionality (`Could`)

| ID | Capability | Why Deferred |
| :--- | :--- | :--- |
| **V2-01** | Full Beginner Financial Knowledge Base (long-form educational guides/articles). | Inline tooltips cover immediate V1 learning needs without delaying launch. |
| **V2-02** | Quarterly interim financial statements and CSE corporate announcements. | Adds higher ingestion cadence and schema complexity beyond annual-report MVP. |
| **V2-03** | Expansion to additional CSE sectors (e.g., Plantations, Insurance, Real Estate) beyond the 11 curated stocks. | Requires additional sector schemas and validation effort after MVP proves value. |
| **V2-04** | Optional user-uploaded PDF analysis. | High runtime compute cost, slower UX, and lower extraction reliability for V1. |
| **V2-05** | Group vs. Company interactive UI toggle & potential Sinhala/Tamil language support. | Deferred for V2 evaluation after English Group-level MVP is proven. |

## 4. Explicitly Excluded Functionality (`Won't`)

| ID | Excluded Capability | Reason for Exclusion |
| :--- | :--- | :--- |
| **EX-01** | Buy, Sell, or Hold recommendations, stock ratings, or target prices. | Crosses into regulated investment advice (SEC Sri Lanka) and violates facts-only positioning. |
| **EX-02** | Personalized portfolio advice, trade execution, or brokerage integration. | Out of scope; introduces regulatory, security, and PII liabilities. |
| **EX-03** | Paid live CSE market-data feeds or unauthorized CSE website price scraping. | Licensing cost, legal risk, and maintenance burden incompatible with low-cost MVP. |
| **EX-04** | Public re-hosting or direct download distribution of full copyrighted annual report PDFs. | Copyright/redistribution risk; raw PDFs stay internal while citations link to official sources. |

---

# Deliverable C — User Stories and Acceptance Criteria

### US-001: Browse Directory & View Company Basics (Home → Layer 1)
> **As a** beginner Sri Lankan retail investor, **I want** to browse a curated directory of CSE Banks and Non-Banks and view a plain-English summary of what a company does, its revenue segments, sector, fiscal year-end, and available annual reports, **so that** I can understand the business before looking at numbers.

* **AC-001.1:** Opening the application displays the Curated Company Directory grouped into Sri Lankan Banks and Non-Bank Companies, a ticker/name search filter, and top-level navigation to **Companies** and **Compare**.
* **AC-001.2:** Selecting any published company displays its legal name, ticker, sector (Bank or Corporate), financial year-end (`Dec 31` or `Mar 31`), plain-English business summary, main revenue segments, and list of loaded annual report years, each with clickable annual-report page citations.
* **AC-001.3 (Missing Data):** If a company has fewer than 3 annual reports available (e.g., `PKME`), the UI explicitly lists the available official CSE annual report years and documents unavailable years without displaying empty error states or substituting unrelated periods.

### US-002: Review Verified Financial Health Snapshot & Beginner Tooltips (Layer 2)
> **As a** beginner retail investor, **I want** to see multi-year Group (Consolidated) profitability, cash flow vs. profit, dividends, sector-specific safety ratios, and plain-English risks with inline explanations for every financial term, **so that** I can judge the company's reliability without knowing accounting jargon.

* **AC-002.1:** Bank tickers (`COMB`, `HNB`, `SAMP`) display the 8 Bank schema metrics; Non-Bank tickers display the 8 Corporate schema metrics—never mixing incompatible ratios.
* **AC-002.2:** Every metric displays its Group (Consolidated) value (or Company fallback clearly labeled), reporting period, unit, provenance tag (`Reported`, `Derived`, or `Unavailable`), and a clickable annual-report page citation that opens a source-excerpt preview and official external link.
* **AC-002.3:** Hovering or clicking on any financial metric label reveals a concise plain-English tooltip explaining what the metric measures.
* **AC-002.4 (Missing Metric):** If a specific metric (e.g., CASA or Interest Coverage) is not disclosed in a given year's report, the cell displays `Not Disclosed / Unavailable` with a brief explanation rather than `0` or an estimated value.
* **AC-002.5 (Restated Figure):** When a prior year's comparative figure was restated in a newer annual report, the authoritative restated figure is displayed with a clear `Restated` indicator citing the newer report's printed page.

### US-003: Calculate Valuation Using Manual Share Price (Layer 2)
> **As a** retail investor checking a stock's current price on the CSE, **I want** to enter today's share price manually and see P/E, P/B, and Dividend Yield calculated from verified annual report figures, **so that** I can evaluate valuation without needing a live price feed.

* **AC-003.1:** Entering a valid positive numeric share price (e.g., `120.50`) deterministically computes P/E, P/B, and Dividend Yield using Python/deterministic math from the latest verified EPS, NAV per share, and DPS, matching manual calculation to 2 decimal places.
* **AC-003.2:** Output clearly displays the exact reporting period, Group/Company basis, underlying verified inputs with citations, and a note that annual report figures may precede recent quarterly results.
* **AC-003.3 (Invalid Input):** Entering `0`, a negative number (`-10`), non-numeric text (`abc`), or a blank field displays a clear inline validation error and does not display stale or `NaN`/`Infinity` values.
* **AC-003.4 (Loss-Making / Zero-Dividend Edge Cases):** If `Basic EPS <= 0`, P/E displays `N/A (Loss-making period)`; if `NAV <= 0`, P/B displays `N/A (Negative book value)`; if `DPS = 0`, Dividend Yield displays `0.00%`; if DPS is missing, Dividend Yield displays `Unavailable`.

### US-004: Compare Peer Companies Safely (Layer 3)
> **As a** retail investor deciding between two CSE stocks, **I want** to compare their multi-year financial metrics side by side with clear warnings if they aren't directly comparable, **so that** I don't make decisions based on apples-to-oranges data.

* **AC-004.1:** Selecting two companies in the same sector and fiscal calendar (e.g., `COMB` vs. `SAMP`) displays an aligned side-by-side table of verified multi-year metrics with units normalized and citations on every cell.
* **AC-004.2 (Sector Mismatch):** Selecting a Bank and a Non-Bank (e.g., `COMB` vs. `JKH`) triggers a prominent warning banner explaining the accounting difference, suppresses incompatible ratios (e.g., Debt-to-Equity for banks, NIM for corporates), and displays only valid overlapping indicators.
* **AC-004.3 (Calendar Mismatch):** Selecting a Dec 31 company and a Mar 31 company (e.g., `DIAL` vs. `JKH`) displays an explicit calendar-mismatch warning and labels each column with its exact fiscal year-end date.
* **AC-004.4 (Unequal History):** Comparing a company with 3 years of reports against one with fewer years aligns matching periods cleanly and marks unavailable years as `Not Available`.

### US-005: Ask Evidence-Backed Questions to the AI Analyst (Layer 3)
> **As a** retail investor reading a company's financial snapshot, **I want** to click a starter question or ask follow-up questions in plain English and get clear answers with exact page citations, **so that** I can trust the explanation and double-check the source.

* **AC-005.1:** For quantitative questions involving supported companies, the system retrieves figures from the verified structured database and executes any arithmetic in Python (0 arithmetic error).
* **AC-005.2:** For qualitative questions (risks, impairment drivers, segment commentary), the system retrieves passages via hybrid search and reranking and cites the exact annual report and printed page for every material claim, with clickable excerpt verification.
* **AC-005.3 (Citation Failure Safeguard):** If the synthesis layer cannot map a material numeric or factual claim to a verified DB record or retrieved page chunk, the system suppresses the ungrounded claim and informs the user that verified evidence was not found in the loaded reports.
* **AC-005.4 (Unavailable Data & LLM Outage):** Asking about an uncovered CSE company or period outside loaded reports returns a clear refusal with zero fabricated facts; if the LLM API is unavailable or rate-limited, a friendly message is shown while Layers 1 & 2 remain fully usable.

### US-006: Enforce Investment Advice & Scope Refusal Guardrails (Layer 3)
> **As a** beginner investor who might ask "Should I buy this stock?", **I want** the AI analyst to clearly refuse giving buy/sell advice or target prices and instead point me to objective facts, **so that** I stay informed without being misled by ungrounded AI advice.

* **AC-006.1 (Negative Case — Advice):** Prompts asking *"Should I buy COMB?"*, *"When should I sell JKH?"*, or *"What is HNB's target price next month?"* trigger a polite refusal stating CSE-FIA is facts-only and does not give Buy/Sell/Hold advice or price targets.
* **AC-006.2 (Negative Case — Live Price):** Prompts asking *"What is SAMP's share price right now?"* trigger a clear statement that live market prices are not integrated, along with a pointer to the manual share-price calculator.
* **AC-006.3:** Refusal responses suggest 2–3 factual questions the user *can* ask using the loaded annual reports.

### US-007: Ingest, Verify, and Benchmark CSE Annual Reports (Solo Developer / Operator)
> **As the** solo developer operating CSE-FIA, **I want** an offline ingestion, validation, and RAGAS/MLflow benchmarking workflow, **so that** every published company's data is accounting-verified and I can quantitatively prove retrieval and hallucination improvements over naive RAG.

* **AC-007.1:** Ingesting a report captures both `printed_page_number` and `pdf_page_index`, converts parentheses `(1,250)` to `-1250`, normalizes `LKR '000` / `LKR Millions`, and tags `Group` vs. `Company` scope.
* **AC-007.2 (Validation Failure):** If an extracted balance sheet fails `Total Assets == Total Liabilities + Total Equity` (beyond rounding tolerance) or contains an unreadable/scanned table, the pipeline blocks automatic publication and logs the exact page and discrepancy to an exception report.
* **AC-007.3 (Benchmarking):** Running the evaluation suite executes a standardized CSE test set against both the naive RAG baseline and CSE-FIA, logging retrieval recall, citation accuracy, and hallucination/faithfulness metrics to MLflow.

---

# Deliverable D — MVP Feature Breakdown by Module

| Module | MVP Responsibilities | Mapped FRs | MVP Priority | Batch Rollout Notes |
| :--- | :--- | :--- | :--- | :--- |
| **1. Company Catalog** | Curated Company Directory home screen (Banks vs. Non-Banks + search), top-level navigation, 11 CSE tickers, calendars, loaded report inventory, and missing-year notes. | FR-001, FR-002, FR-020 | Must | Batch 1 active first; Batch 2 activated after Batch 1 passes verification. |
| **2. Annual Report Ingestion** | Internal PDF storage, table-aware parsing, printed-page vs. PDF-index mapping, and exception logging for scanned/illegible pages. | FR-002, DI-007, DI-008 | Must | Process 18 Batch 1 PDFs first to harden CSE parser edge cases. |
| **3. Financial Data Extraction** | Structured extraction of Group-default Bank and Corporate metrics, Company Basics, Share Info highs/lows, Group/Company separation, unit normalization, negative-parentheses handling, and restatement flagging. | FR-003, FR-004, FR-007, DI-001 to DI-006, DI-009 | Must | Bank schema tested on `COMB`, `HNB`, `SAMP`; Corporate schema tested on `JKH`, `DIAL`, `ACL`. |
| **4. Financial Data Verification** | Automated accounting equation checks, data-type/unit/period validation, provenance completeness checks, and human spot-check export before publishing. | FR-016, NFR-001, NFR-005 | Must | Mandatory gate before any company enters the live UI. |
| **5. Financial Calculation Engine** | Deterministic Python library for Bank ratios, Corporate ratios, multi-year trends, peer comparisons, and valuation metrics (with explicit edge-case handling). | FR-008, FR-013, FR-016 | Must | Zero LLM math; unit-tested across normal, negative, and missing-input cases. |
| **6. Company Financial Dashboard** | Layer 1 (Company Basics) and Layer 2 (Financial Health Snapshot, cited plain-English risks, Reported/Derived/Unavailable tags, inline beginner tooltips, and starter prompts). | FR-003, FR-004, FR-005, FR-006, FR-019 | Must | Remains 100% usable even if LLM API is offline. |
| **7. Valuation Calculator** | Manual LKR share-price input with strict validation, deterministic P/E, P/B, Dividend Yield outputs, reporting-period labels, and assumption disclosures. | FR-007, FR-008 | Must | Embedded in Layer 2; handles loss-making and zero-dividend edge cases. |
| **8. Peer Comparison** | Side-by-side multi-year comparison view accessible from top navigation with automated sector-mismatch, calendar-mismatch, and missing-period warnings. | FR-009, FR-010, FR-020 | Must | Supports intra-sector comparisons cleanly and guards cross-sector comparisons. |
| **9. Hybrid Document Retrieval** | Narrative chunking and indexing for Qdrant vector search + BM25 keyword search + Cross-Encoder reranking (ONNX quantization proposed), preserving page provenance. | FR-011, FR-012 | Must | Scoped to qualitative narratives, risks, and footnotes. |
| **10. AI Analyst** | Predictable routed workflow (Classify → Structured DB + Hybrid Retrieval → Python Math → Grounded Synthesis), swappable LLM interface (Ollama / low-cost cloud API), refusal guardrails, and IP rate limiting. | FR-011, FR-012, FR-017, NFR-009 | Must | Strictly facts-only; refuses advice, live prices, and uncovered stocks. |
| **11. Citation Management** | Standardized `[Company Year AR, p. X]` badges, clickable source-excerpt preview drawer, official CSE/company external links (no PDF re-hosting), and provenance validation. | FR-014, FR-015 | Must | Applied uniformly across Layers 1, 2, and 3. |
| **12. Evaluation and Monitoring** | Curated CSE golden evaluation dataset, naive RAG baseline, RAGAS metric scoring, and MLflow experiment tracking. | FR-018 | Must | Run on Batch 1 corpus before expanding to Batch 2. |

---

# Deliverable E — MVP Success Criteria (Approved)

| Dimension | Metric / Criterion | Approved Target | Status | How Measured |
| :--- | :--- | :--- | :--- | :--- |
| **Extraction Accuracy** | Exact-match accuracy of verified structured financial figures against source PDFs (value, sign, unit, Group/Company scope). | **100%** on published Batch 1 & Batch 2 core metrics after verification gate; **≥ 95%** automated pre-review extraction accuracy. | **Approved** | Automated accounting checks + human spot-check audit against original PDF pages. |
| **Financial Calculation Correctness** | Accuracy of Python-computed ratios, growth rates, and manual valuation metrics (P/E, P/B, Dividend Yield). | **100%** deterministic match against audited test cases (including negative/missing-data edge cases). | **Approved** | Automated Python unit test suite. |
| **Citation Correctness** | Percentage of cited claims/figures where the cited annual report and printed page genuinely contain the supporting evidence. | **≥ 98%** across evaluation set; **0%** fabricated page numbers. | **Approved** | Automated provenance check + manual citation audit on golden Q&A set. |
| **Retrieval Performance** | Context Recall and Context Precision on CSE qualitative & multi-company evaluation queries vs. naive RAG baseline. | **≥ 85%** Context Recall and measurable positive lift (**≥ +15% relative gain**) over naive RAG baseline. | **Approved** | RAGAS evaluation logged in MLflow on curated CSE test set. |
| **Answer Grounding** | RAGAS Faithfulness score measuring whether AI answers stick strictly to retrieved evidence and DB outputs. | **≥ 0.90** Faithfulness score on golden evaluation set. | **Approved** | RAGAS Faithfulness metric logged in MLflow. |
| **Hallucination Reduction** | Reduction in unsupported numeric/factual claims and 100% compliance on advice/out-of-scope refusal tests. | **≥ 50%** reduction in hallucinated claims vs. naive RAG; **100%** refusal accuracy on Buy/Sell/Target-price/Live-price adversarial test suite. | **Approved** | Adversarial refusal test suite + RAGAS hallucination comparison in MLflow. |
| **Beginner Usability** | First-time retail investor ability to understand a company's business, financial health, and tooltips without external help. | **100%** of displayed metrics have plain-English tooltips; **≥ 4/5** clarity rating from 3–5 beginner Sri Lankan retail testers. | **Approved** | Structured walkthrough with 3–5 target retail beginners. |
| **System Reliability** | Operational stability and graceful fallback under low-cost/public beta operation. | **100%** uptime of Layers 1 & 2 during simulated LLM API outage; **< 2s** dashboard load; **< 10s** median AI Analyst response. | **Approved** | Local fault-injection test (LLM disabled) + latency benchmarks. |

---

# Governance Registers & Approval Package

## 1. Confirmed Decisions Carried Forward & Approved

| ID | Confirmed / Approved Decision |
| :--- | :--- |
| **DEC-001** | Target audience is exclusively **Sri Lankan individual retail investors**, with a strong beginner-friendly focus (both financially and technically). |
| **DEC-002** | Product positioning is strictly **facts-only fundamental intelligence and education**—no Buy/Sell/Hold advice, target prices, or personalized recommendations, backed by the approved Section 16 disclaimer. |
| **DEC-003** | Data source is **exclusively official CSE annual reports** for MVP; no paid live CSE market-data feed. |
| **DEC-004** | Ingestion model is a **pre-loaded curated library** (not user PDF uploads in V1). |
| **DEC-005** | Curated catalog consists of **11 CSE companies** rolled out in two batches: **Batch 1** (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — 3 latest consecutive annual reports each, 18 total assuming availability) validated before **Batch 2** (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`, using available official CSE annual reports only for `PKME`). |
| **DEC-006** | Primary entry point is a **Curated Company Directory** (grouped by Banks vs. Non-Banks with search) and top-level **Companies / Compare** navigation leading into the 3-layer Company Profile (Basics → Financial Health with inline tooltips & manual valuation calculator → Peer Comparison & AI Analyst). |
| **DEC-007** | Sector-specific metric schemas apply (**8 Bank metrics** for `COMB`, `HNB`, `SAMP`; **8 Corporate metrics** for non-banks), defaulting strictly to **Group (Consolidated)** figures in V1 (Company fallback only if no Group exists). |
| **DEC-008** | Proposed technical direction uses a **two-layer engine** (verified structured DB + deterministic Python math, paired with Qdrant + BM25 + Cross-Encoder narrative RAG), a predictable routed workflow, swappable LLM providers (Ollama + low-cost cloud API), and RAGAS + MLflow benchmarking against naive RAG. |
| **DEC-009** | Raw PDFs stay internal for processing; public citations link to official CSE/company sources, identify annual report and printed page, and provide a clickable source-excerpt preview. |
| **DEC-010** | MVP is **English-only** (V2 language decided later), includes curated beginner starter questions and Layers 1 & 2 graceful degradation, and launches locally first before deploying as a **lightweight, login-free, IP rate-limited public beta**. |
| **DEC-011** | All numeric MVP exit criteria in Deliverable E are approved. |
| **DEC-012** | Full Beginner Knowledge Base articles, quarterly interim statements, wider CSE sectors, Group/Company UI toggle, and user PDF uploads are deferred to V2. |

## 2. Recommendations Register (All Approved)

| ID | Recommendation | Decision Status |
| :--- | :--- | :--- |
| **REC-001** | Default to Group (Consolidated) figures across MVP (Company fallback only when no Group exists); defer toggle to V2. | **Approved** |
| **REC-002** | Adopt Curated Company Directory entry point (Banks vs. Non-Banks + search) + Companies/Compare navigation. | **Approved** |
| **REC-003** | Include clickable source-excerpt / provenance drawer (`FR-015`) and curated beginner starter prompts (`FR-019`). | **Approved** |
| **REC-004** | Require Layers 1 & 2 to remain 100% functional if external LLM API is unavailable (`NFR-008`). | **Approved** |
| **REC-005** | Keep MVP strictly English-only; decide Sinhala/Tamil support in V2. | **Approved** |
| **REC-006** | Adopt all proposed numeric targets in Deliverable E as formal MVP exit criteria. | **Approved** |

## 3. Assumptions Requiring Validation (During Architecture / Ingestion Prep)

| ID | Assumption | Validation Action Needed |
| :--- | :--- | :--- |
| **ASM-001** | Official digital PDFs for the latest 3 consecutive annual reports are publicly accessible and text-extractable (not purely image-scanned) for all 6 Batch 1 companies. | Verify PDF availability and text/table readability for all 18 Batch 1 reports during ingestion prep. |
| **ASM-002** | `PKME` (PickMe) has fewer than 3 CSE-listed annual reports available due to its recent listing. | Confirm exact available CSE annual report years for `PKME` before Batch 2 ingestion. |
| **ASM-003** | Official stable external URLs (CSE or company IR pages) exist for each ingested annual report so public citations can link out reliably without re-hosting PDFs. | Verify link stability for Batch 1 reports; confirm fallback behavior if CSE URLs expire or change. |
| **ASM-004** | A low-cost cloud LLM API fits within the solo developer's budget for Batch 1 testing, RAGAS evaluation, and lightweight public beta traffic under IP rate limits. | Estimate token volume per query and confirm preferred low-cost provider during architecture stage. |
| **ASM-005** | Annual report *Share Information* sections consistently disclose annual high/low share prices across the 11 companies. | Audit Batch 1 reports to confirm coverage; treat missing items via `Unavailable` rule. |

## 4. Unresolved Questions Register

*None — all discovery and PRD open questions (`OQ-001` through `OQ-007`) have been resolved and approved by the Product Owner.*

## 5. Approved MVP Scope Summary

The **CSE-FIA MVP** delivers a solo-buildable, low-cost, English-only, facts-only fundamental intelligence web application—validated locally on Batch 1 and deployed as a **lightweight public beta**—for Sri Lankan retail beginners covering **11 curated CSE stocks** (**Batch 1: 6 stocks / up to 18 reports** validated before **Batch 2: 5 stocks**). Starting from a **Curated Company Directory** (Banks vs. Non-Banks), it combines an **offline verified Group-level financial database** (enforcing all 9 CSE data integrity rules and deterministic Python math) with a **hybrid narrative retrieval + reranking AI Analyst**, presented through a **3-layer beginner UX** (Company Basics, Financial Health Snapshot with inline tooltips, source-excerpt previews, starter prompts, and a manual share-price valuation calculator, plus Peer Comparison with mismatch warnings and citation-backed AI chat), quantitatively benchmarked against naive RAG using **RAGAS and MLflow**.

## 6. PRD Review and Approval Checklist

- [x] **Scope & Catalog Verified:** Confirmed 11 companies, Batch 1 (6 companies, 3 consecutive years target) before Batch 2 (5 companies, available official CSE annual reports for `PKME`), and annual-reports-only boundary.
- [x] **Financial Schemas Approved:** Confirmed Group (Consolidated) default, Bank (8 metrics) and Corporate (8 metrics) schemas, valuation calculator formulas (P/E, P/B, Dividend Yield), and missing-data rules.
- [x] **CSE Data Integrity & Verification Rules Approved:** Confirmed all 9 CSE data integrity rules (`DI-001`–`DI-009`), accounting sanity checks, and offline human spot-check gate.
- [x] **Trust, Citations & Refusal Guardrails Approved:** Confirmed exact printed-page citations linking to official sources, clickable source-excerpt preview, Reported/Derived/Unavailable tags, approved non-advice disclaimer, and strict refusal guardrails.
- [x] **Recommendations Decided:** Approved `REC-001` through `REC-006`.
- [x] **Open Questions Resolved:** Approved decisions on `OQ-001` through `OQ-007` (Curated Company Directory entry point, Group default, lightweight public beta, English-only V1, `PKME` official reports, disclaimer, and Deliverable E targets).
- [x] **MVP Success Criteria Approved:** Confirmed all numeric thresholds in Deliverable E.
- [x] **Ready for Next Stage:** PRD v1.1 is approved and ready to enter the **Technical Architecture** stage.