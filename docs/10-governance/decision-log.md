# Decision Log

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Consolidated Audit Trail) |
| **Version** | v1.1 (Updated 2026-12-09 — `T-007` Normalization & Restatement Decisions Recorded) |
| **Authoritative Source** | Approved PRD v1.1, Approved Technical Architecture Proposal v1.1 |

## Confirmed Product & Architecture Decisions

| ID | Category | Decision | Status |
| :--- | :--- | :--- | :--- |
| **DEC-001** | Audience | Focus exclusively on Sri Lankan individual retail investors (beginner-friendly financially & technically). | `APPROVED` |
| **DEC-002** | Boundaries | Facts-only fundamental intelligence & education; zero Buy/Sell/Hold advice, target prices, or live market feeds. | `APPROVED` |
| **DEC-003** | Data Source | Official CSE annual reports exclusively in MVP; raw PDFs internal only; public citations link to official CSE/IR URLs. | `APPROVED` |
| **DEC-004** | Catalog | 11 curated CSE companies in 2 batches: Batch 1 (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — 3 latest consecutive years, 18 target) validated before Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME` official CSE annual reports only). | `APPROVED` |
| **DEC-005** | UX & Nav | Curated Company Directory home (Banks vs. Non-Banks + search) + Companies/Compare nav → 3-layer Company Profile with inline tooltips, source-excerpt drawer, starter prompts, and manual share-price calculator. | `APPROVED` |
| **DEC-006** | Reporting Scope | Default strictly to `GROUP` (Consolidated) in V1 (fallback to `COMPANY` only if no Group exists); defer toggle to V2. | `APPROVED` |
| **DEC-007** | Language & Beta | English-only V1 (V2 language decided later); validate locally on Batch 1 then deploy as lightweight, login-free, IP rate-limited public beta. | `APPROVED` |
| **DEC-008** | Quality Targets | All Deliverable E / Section 15.1 numeric exit thresholds approved (including 100% human-verified published core metrics). | `APPROVED` |
| **ADR-001–010** | Architecture | Approved v1.1 stack: FastAPI monolith, SQLite/SQLAlchemy exact Decimal, Docling+pdfplumber, Qdrant staging/prod hybrid search, benchmark-gated ONNX Cross-Encoder, Thin LangGraph DAG, Swappable Ollama/Cloud LLM, React+Vite+TS+Tailwind, Local-First → Public Beta, RAGAS+MLflow. | `APPROVED` *(Cloud LLM vendor & `OQ-008` pending)* |
| **DEC-009** (`T-007` `G.1`) | Restatement Authority | Two-mode restatement authority promotion (`DI-004`): promote `is_authoritative = true` immediately during Stage 5 when the superseded report is not yet `PUBLISHED`; if the superseded report is already `PUBLISHED`, insert the `RESTATED` fact with `supersedes_fact_id` set and `is_authoritative = false`, deferring authority promotion until the Stage 9 atomic release commit. | `APPROVED` (2026-12-09) |
| **DEC-010** (`T-007` `G.2`) | Sign Preservation | Preserve numeric signs verbatim as printed (`DI-003`): accounting parentheses `(x)` persist as negative `Decimal` (`NEGATIVE_PARENTHESES`) and positive figures persist as positive (`POSITIVE`), retaining `sign_representation` for downstream Stage 6 validation and `T-011` calculation interpretation. | `APPROVED` (2026-12-09) |
| **DEC-011** (`T-007` `G.3`) | Multi-Line Totals | Populate multi-line component metrics (e.g., `CORP_TOTAL_DEBT`, `BANK_CASA_DEPOSITS`, `CORP_CAPEX`) as `REPORTED` in `T-007` strictly when a single disclosed total row exists in the report; never silently sum component rows during Stage 5 normalization. | `APPROVED` (2026-12-09) |
| **DEC-012** (`T-007` `G.4`) | Comparative Rounding | Apply a `0.5 LKR_MN` (i.e., `<= 0.5` unit of least precision of the coarser printed scale) comparative display-rounding tolerance when comparing an earlier `LKR_000`/`LKR` figure against a newer `LKR_MN` comparative column so unit-presentation changes do not trigger false `RESTATED` badges; this `0.5 LKR_MN` tolerance is disabled whenever figures are explicitly labelled `Restated`, `Reclassified`, or `Adjusted`. | `APPROVED` (2026-12-09) |

## Task-Specific Product Owner Decision Records

* **T-008 — Stage 6 Accounting Equation & Automated Validation (`PO-DEC-01`–`PO-DEC-12`):** [t008-po-decisions.md](t008-po-decisions.md) (`APPROVED`)
* **T-007 / T-008 Correction (`PO-DEC-13`–`PO-DEC-16`):** [t007-t008-correction-po-decisions.md](t007-t008-correction-po-decisions.md) (`APPROVED`)
