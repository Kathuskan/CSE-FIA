# Endpoint Specification

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (Detailed Schemas — `PENDING PRODUCT OWNER APPROVAL`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 13) |

*Note: These are proposed interface specifications only; no endpoints have been implemented.*

## 1. `POST /api/v1/companies/{ticker}/valuation`
Computes deterministic P/E, P/B, and Dividend Yield from a user-entered LKR share price.

**Request Example:**
```json
{
  "share_price_lkr": "125.50"
}
```

**Response Example (`200 OK`):**
```json
{
  "ticker": "COMB",
  "share_price_lkr": "125.50",
  "reporting_scope": "GROUP",
  "period_end_date": "2024-12-31",
  "metrics": {
    "pe_ratio": { "value": "9.84", "unit": "x", "status": "DERIVED", "formula_version": "val_pe_v1.0" },
    "pb_ratio": { "value": "0.92", "unit": "x", "status": "DERIVED", "formula_version": "val_pb_v1.0" },
    "dividend_yield": { "value": "5.18", "unit": "%", "status": "DERIVED", "formula_version": "val_dy_v1.0" }
  },
  "assumptions_note": "Calculated using FY ended 2024-12-31 Group annual report figures; may lag recent quarterly performance.",
  "citations": [
    { "citation_id": "CIT_COMB_2024_EPS", "badge": "[COMB 2024 AR, p. 114]", "official_source_url": "https://www.cse.lk/..." }
  ]
}
```
*(Values above are purely illustrative schema examples.)*

## 2. `POST /api/v1/compare`
Compares 2+ curated companies side by side with automated comparability guardrails.

**Request Example:**
```json
{
  "tickers": ["COMB", "JKH"],
  "years": [2024, 2023]
}
```

**Response Highlights (`200 OK`):**
* Returns `warnings[]` (e.g., `SECTOR_MISMATCH: Bank vs. Corporate`, `CALENDAR_MISMATCH: Dec 31 vs. Mar 31`).
* Suppresses incompatible ratios and aligns only valid overlapping metrics with per-cell `citations[]`.

## 3. `POST /api/v1/analyst/query`
Executes the Thin LangGraph DAG (`classify → retrieve → calculate → verify → synthesize`).

**Request Example:**
```json
{
  "question": "Compare COMB and SAMP ROE over the last 3 years and explain key drivers.",
  "context_tickers": ["COMB", "SAMP"]
}
```

**Response Highlights (`200 OK`):**
* `route_used`: `STRUCTURED_ONLY | NARRATIVE_ONLY | HYBRID | REFUSED`
* `answer_markdown`: Plain-English grounded explanation with inline `[Company Year AR, p. X]` badges.
* `citations[]`: Verified evidence list matching 100% of inline badges.
* `refusal_flag`: `boolean` + `suggested_questions[]` when refused.
* `disclaimer`: Approved educational non-advice text.

## 4. `GET /api/v1/health`
Reports `structured_core` and `ai_analyst` independently so the frontend degrades gracefully if the LLM provider is unavailable.
