# Project Overview

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Sections 1–6), Approved Technical Architecture v1.1 (Sections 2–3) |

## Product Vision

Empower everyday Sri Lankan retail investors—regardless of financial or technical background—to understand, evaluate, and compare Colombo Stock Exchange (CSE) listed businesses directly from official annual reports with complete transparency, zero jargon barriers, and verifiable page-level evidence.

## Problem Statement

Sri Lankan individual retail investors face three structural barriers when researching CSE companies:
1. **Document Overload:** Official CSE annual reports commonly span 250–450 pages of dense SLFRS/LKAS financial disclosures, footnotes, and multi-column tables.
2. **Terminology & Comparability Traps:** Beginners struggle to interpret ratios, separate Bank vs. Corporate accounting structures, distinguish Group vs. Company columns, normalize units (`LKR '000` vs. `LKR Millions`), and reconcile December 31 vs. March 31 financial year-ends.
3. **Trust & Reliability Gap:** Social media stock tips lack factual grounding, while generic AI PDF tools frequently misread financial tables, drop negative parentheses `(1,250)`, ignore restated prior-year figures, or hallucinate numbers without page citations.

## Target Users

* **Primary Audience:** Sri Lankan individual retail investors who are beginners in financial analysis and want factual fundamentals without reading full annual reports.
* **Illustrative Personas:**
  * *First-Time Retail Investor:* Salaried professional exploring CSE stocks for long-term savings and dividends; needs plain-English business summaries and inline tooltips.
  * *Developing Self-Directed Investor:* Active retail investor comparing 2–3 familiar blue-chip or bank stocks; needs clean multi-year trends, peer comparability warnings, and citation-backed "why" explanations.

## Product Boundaries & Non-Goals

CSE-FIA is strictly a **facts-only fundamental financial intelligence and educational platform**. It must **never**:
* Provide Buy, Sell, or Hold recommendations or stock ratings.
* Generate target-price predictions or market-timing guidance.
* Provide personalized investment or portfolio advice.
* Claim live CSE market prices or integrate paid live market feeds in MVP.
* Fabricate financial figures or re-host full copyrighted annual report PDFs publicly.

## Core Capabilities

1. **Layer 1 — Company Basics:** Plain-English business summary, revenue segments, sector, financial year-end, and available report years.
2. **Layer 2 — Financial Health Snapshot:** Verified multi-year Group (Consolidated) metrics (Bank vs. Corporate schemas), cash flow vs. profit, dividends, plain-English cited risks, inline beginner tooltips, and a manual share-price valuation calculator (P/E, P/B, Dividend Yield).
3. **Layer 3 — Peer Comparison & AI Analyst:** Side-by-side peer comparison with automatic sector/calendar mismatch warnings, plus a citation-backed AI Analyst powered by hybrid retrieval and deterministic Python calculations.

## Related Documents

* [Product Scope](product-scope.md)
* [Project Glossary](project-glossary.md)
* [Roadmap](roadmap.md)
* [PRD Reference](../01-requirements/prd-reference.md)
