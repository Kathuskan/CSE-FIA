# API Conventions

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (`PENDING PRODUCT OWNER APPROVAL`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 13) |

## Standards

* **Base Path:** `/api/v1`
* **Content Type:** `application/json; charset=utf-8`
* **Monetary & Decimal Serialization:** Numeric financial values are serialized as exact decimal strings (e.g., `"4.1200"`) or validated JSON numbers alongside explicit `unit`, `value_status` (`REPORTED | DERIVED | UNAVAILABLE`), and `reporting_scope` (`GROUP | COMPANY`) to avoid floating-point ambiguity.
* **Dates:** ISO-8601 (`YYYY-MM-DD`).
* **Tickers:** Uppercase CSE ticker symbols (`COMB`, `HNB`, `SAMP`, `DIAL`, `JKH`, `ACL`, `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`).
* **Citation Object:** Every financial figure and AI response includes standardized `citations[]` containing `citation_id`, `badge` (`"[COMB 2024 AR, p. 114]"`), `printed_page_label`, `official_source_url`, and `evidence_type`.
* **Disclaimer Metadata:** Financial snapshot, valuation, and AI Analyst responses include a `disclaimer` field carrying the approved educational non-advice text.
