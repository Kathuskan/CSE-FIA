# Product Scope

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 7, Deliverable B) |

## Curated Company Catalog (11 CSE Companies)

CSE-FIA uses a **pre-loaded curated library** rolled out in two batches. **Batch 1** must be ingested, verified, and benchmarked end-to-end before **Batch 2** is enabled.

| Batch | Ticker | Legal Name | Sector Schema | Financial Year-End | Target Coverage |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Batch 1** | `COMB` | Commercial Bank of Ceylon PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `HNB` | Hatton National Bank PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `SAMP` | Sampath Bank PLC | Bank | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `DIAL` | Dialog Axiata PLC | Corporate | December 31 | 3 latest consecutive annual reports |
| **Batch 1** | `JKH` | John Keells Holdings PLC | Corporate | March 31 | 3 latest consecutive annual reports |
| **Batch 1** | `ACL` | ACL Cables PLC | Corporate | March 31 | 3 latest consecutive annual reports |
| **Batch 2** | `HHL` | Hemas Holdings PLC | Corporate | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `HAYL` | Hayleys PLC | Corporate | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `SINS` | Singer (Sri Lanka) PLC | Corporate | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `LIOC` | Lanka IOC PLC | Corporate | March 31 | Latest consecutive reports (post-Batch 1) |
| **Batch 2** | `PKME` | Digital Mobility Solutions Lanka PLC (PickMe) | Corporate | March 31 | Available official CSE annual reports only (pre-IPO prospectus excluded; shorter history labeled explicitly) |

*Batch 1 targets 18 annual reports assuming availability. Missing or unavailable years are explicitly documented—never silently substituted.*

## V1 MVP vs. V2 Deferred vs. Explicitly Excluded

| Scope Bucket | Included Items |
| :--- | :--- |
| **V1 MVP (In Scope)** | 11 curated companies (Batch 1 → Batch 2); Curated Company Directory home + Companies/Compare nav; Layers 1, 2, 3; Group (Consolidated) default; 8 Bank + 8 Corporate + 3 Valuation metrics; inline beginner tooltips; clickable source-excerpt preview; starter prompts; offline verification gate; exact printed-page citations linking to official CSE/IR URLs; strict refusal guardrails; English-only UI; RAGAS + MLflow benchmarking; graceful degradation; local-first validation → lightweight public beta (no login, IP rate-limited). |
| **V2 (Deferred)** | Full standalone Beginner Financial Knowledge Base articles; quarterly interim financial statements & CSE corporate announcements; wider CSE sector expansion (Plantations, Insurance, Real Estate); optional user PDF uploads; Group vs. Company UI toggle; potential Sinhala/Tamil support. |
| **Explicitly Excluded** | Buy/Sell/Hold recommendations; target prices; personalized portfolio advice or brokerage integration; paid live CSE market-data feeds or price scraping; public re-hosting of full annual report PDFs. |

## Related Documents

* [MVP Specification](../01-requirements/mvp-specification.md)
* [Roadmap](roadmap.md)
* [Financial Metric Catalog](../03-data/financial-metric-catalog.md)
