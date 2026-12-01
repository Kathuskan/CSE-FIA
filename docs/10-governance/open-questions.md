# Open Questions Register

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PENDING PRODUCT OWNER APPROVAL` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1, Approved Technical Architecture Proposal v1.1 (Section 20 & 24.B) |

## Remaining Decisions Requiring Product Owner Approval

*Note: PRD questions `OQ-001`, `OQ-002`, `OQ-003`, `OQ-004`, `OQ-005`, `OQ-006`, and `OQ-007` were resolved during PRD v1.1 and Stage 03 sign-off. The following granular technical/formula details remain open for Product Owner confirmation prior to Stage 05 coding:*

| ID | Open Decision | Proposed Default | Why It Matters | Status |
| :--- | :--- | :--- | :--- | :--- |
| **OQ-008** | **Metric Formula Tie-Breakers (`AR-03`):** (a) Basic vs. Diluted EPS for P/E; (b) Declared vs. Paid DPS for Dividend Yield; (c) Attributable vs. Total PAT for Net Margin; (d) Closing-Equity fallback badge if earliest loaded year lacks opening equity. | Basic EPS; Declared Total Annual DPS; Attributable PAT; labeled Closing-Equity fallback. | Locks exact formula constants in `cse_fia.calculations` and `pytest` ground truth. | `PENDING PRODUCT OWNER APPROVAL` |
| **OQ-009** | **Cloud LLM Vendor & Monthly Spend Cap (`ADR-007`):** Specific low-cost cloud LLM provider (e.g., Gemini Flash / GPT-4o-mini / Claude Haiku) and hard monthly budget ceiling for public beta. | Low-cost tier API with `$10–$20/month` hard billing cap. | Required to configure production `LLMProvider` adapter and billing alerts. | `PENDING PRODUCT OWNER APPROVAL` |
| **OQ-010** | **Granular REST API Schemas (`docs/06-api/`):** Approval of proposed JSON payloads, decimal string formatting, and HTTP error code contracts. | Approve `docs/06-api/` specifications as v1 API baseline. | Aligns frontend TypeScript models with FastAPI endpoints before Stage 05. | `PENDING PRODUCT OWNER APPROVAL` |
| **OQ-011** | **Public Beta Hosting Vendors (`ADR-009`):** Selection of specific free/low-cost providers (e.g., Cloudflare Pages/Vercel + Railway/Render/Fly.io + Qdrant Cloud Free Tier). | Defer final vendor selection until Phase 5/6 (local-first Phases 1–4 proceed independently). | Does not block local Batch 1 build; needed only prior to public beta deployment. | `DEFERRED` (Until Phase 5) |
