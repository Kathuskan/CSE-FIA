# Citation Model

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 12) |

## Standardized Citation Format

* **UI & AI Analyst Badge:** `[<TICKER> <YEAR> AR, p. <PRINTED_PAGE_LABEL>]` (e.g., `[COMB 2024 AR, p. 114]` or `[JKH 2025 AR, p. xii]`).
* **PDF Page Index Convention:** Strictly **1-based integer** (`1` = first physical page of the PDF file).
* **Public Linking Policy:** Raw PDFs remain strictly internal. Public citation links point to the official CSE filing page or company Investor Relations annual report URL.

## `CitationRecord` Structure

```json
{
  "citation_id": "CIT_COMB_2024_P114_REV",
  "ticker": "COMB",
  "report_title": "Commercial Bank of Ceylon PLC Annual Report 2024",
  "fiscal_year": 2024,
  "official_source_url": "https://www.cse.lk/...",
  "printed_page_label": "114",
  "pdf_page_index": 118,
  "evidence_type": "STRUCTURED_FACT",
  "table_cell_ref": "Consolidated Income Statement | Net Interest Income | Group 2024",
  "lineage_refs": [],
  "source_excerpt": "Net interest income (Group) — 2024: Rs. '000 ..."
}
```

## Derived Calculation Lineage

When citing a `DERIVED` metric (e.g., Operating Margin or manual P/E), `lineage_refs` lists every underlying verified `input_fact_id` along with its own report, printed page, and `formula_version`, allowing users to inspect the exact math and source inputs.

See [Citation Verification](../05-ai-and-retrieval/citation-verification.md) for the pre-response AI verification gate.
