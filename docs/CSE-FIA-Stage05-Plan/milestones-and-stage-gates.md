# 4. Milestones and Stage Gates

| Metadata | Value |
| :--- | :--- |
| **Status** | `APPROVED` (Stage 06 Milestone Evidence Reconciliation Active) |
| **Version** | v1.1 (Updated 2026-12-08 — `T-006` Closure & `M0`/`M1` Evidence Reconciliation) |
| **Governance Rule** | No milestone is complete merely because code is written; objective test evidence and (where required) Product Owner sign-off are mandatory. |

## Milestone Summary & Gate Criteria

| Milestone ID | Milestone Name | Included Tasks | Expected Deliverables | Completion Conditions & Required Evidence | PO Approval Required? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **M0** | **Environment Ready & Batch 1 PDF Audit** | `T-001`, `T-002` | Clean monorepo, lockfiles, Batch 1 PDF manifest (SHA-256, scan audit, official URLs). | Lint/test harness runs on M3 Air; all available Batch 1 PDFs (up to 18) cataloged; any missing years documented. | **Yes** — Confirm Batch 1 PDF coverage & any missing-year exceptions. |
| **M1** | **Verified Batch 1 Financial Database** | `T-003`–`T-010` | Relational DB schema, 9-stage CLI (Stages 1–7), signed-off Batch 1 verification sheets. | Accounting equation checks pass (`<=0.1%` tol); **100%** of core Batch 1 metrics human-verified against PDFs; `0` unresolved `OPEN` exceptions. | **Yes** — Human spot-check sign-off on Batch 1 data. |
| **M2** | **Zero-LLM Deterministic Core & APIs** | `T-011`–`T-014` | Pure Python 19-metric engine, Peer Compare service, Citation Manager, FastAPI core endpoints. | **100%** `pytest` pass (incl. edge cases); zero LLM imports in `calculations/`; `< 2s` local API latency verified. | No (verified via automated test report). |
| **M3** | **Grounded AI Analyst Operational (Local)** | `T-015`–`T-020` | Published Batch 1 release (`REL_001`), Qdrant hybrid search, Thin LangGraph DAG, guardrails, citation verifier. | Staging-vs-Prod isolation & rollback test pass; **100%** refusal pass on initial adversarial checks; `0` fabricated page numbers. | No (verified via integration test report). |
| **M4** | **RAGAS + MLflow Benchmark & Reranker Gate** | `T-021`–`T-023` | Golden dataset, Naive RAG baseline, MLflow comparison (Naive vs. Config A vs. Config C ONNX). | Meets approved Deliverable E targets (`>=85%` recall, `>=+15%` lift, `>=0.90` faithfulness, `>=98%` citation, `>=50%` hallucination drop, `100%` refusal). | **Yes** — Approve MLflow benchmark results & Config C ONNX reranker activation. |
| **M5** | **Batch 1 End-to-End Local MVP** | `T-024`–`T-028` | Complete React beginner UI + verified E2E Batch 1 product. | All 9 MVP user journeys pass; 100% tooltip coverage; Layers 1–2 `100%` operational during simulated LLM outage. | **Yes** — Approve Batch 1 MVP before Batch 2 expansion. |
| **M6** | **Full 11-Company Catalog (Batch 2 Published)** | `T-029` | Human-verified Batch 2 (`HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`) published via two-phase release. | **100%** human-verified core metrics on Batch 2; `PKME` shorter history cleanly labeled; regression tests pass. | **Yes** — Human spot-check sign-off on Batch 2 data. |
| **M7** | **Public Beta Release Readiness** | `T-030`–`T-032` | Beginner usability report, rate-limited container, backups, live lightweight public beta. | `>= 4/5` clarity from 3–5 beginner testers; `429` rate limit & spend cap verified; rollback drill passed; zero PII. | **Yes** — Final Go-Live authorization. |

---

## Stage 06 Milestone Evidence Reconciliation (As of `main` `32c3be3dba6cc255fa5bb7d8eb21d59962680ecc`)

### 1. Milestone `M0` — Environment Ready & Batch 1 PDF Audit (`T-001`, `T-002`)
* **Current Gate Status:** **`COMPLETE / VERIFIED`**
* **Verified Evidence:**
  * **`T-001` (PR [#1](https://github.com/Kathuskan/CSE-FIA/pull/1), merge `cea3c2690f6aaf7dc4cd1964f0b09270e606f986`):** Monorepo (`backend/`, `ingestion/`, `eval/`, `frontend/`), locked Python 3.12 (`uv.lock`) and Node 20 (`frontend/package-lock.json`) toolchains, `.env.example`, `scripts/check_repo_safety.py`, Ruff, strict MyPy, Pytest, ESLint/Prettier/TypeScript, and GitHub Actions Ubuntu CI passing cleanly on MacBook Air M3 and Linux.
  * **`T-002` (PR [#2](https://github.com/Kathuskan/CSE-FIA/pull/2), merge `1640a8dc80d3a6a758b406aa4a44b36d5f2f12df`):** `18 / 18` target Batch 1 annual reports (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL` — 3 consecutive years each, `7,692` pages, `0` missing years, `0` duplicate SHA-256 hashes, `0.85%` low-density pages) cataloged with `100%` SHA-256 hashes and official CSE/IR URLs in [docs/acquisition/T-002-batch1/validation-report.md](../acquisition/T-002-batch1/validation-report.md), and re-verified byte-for-byte (`18 / 18`) in the active workspace during `T-006`.

---

### 2. Milestone `M1` — Verified Batch 1 Financial Database (`T-003`–`T-010`)
* **Current Gate Status:** **`IN PROGRESS — NOT COMPLETE` (`4 / 8` Tasks Merged; `4` Tasks & Mandatory PO Sign-Off Remaining)**
* **Governance Determination:** Per the `M1` gate rule above, **`M1` MUST NOT be marked complete** until Stages 5–7 (`T-007`–`T-009`) are implemented, all `18` Batch 1 reports are executed end-to-end through Stage 7 (`T-010`) with `0` unresolved `OPEN` exceptions, and **100%** of published Batch 1 core metrics receive human spot-check sign-off by the Product Owner.

#### Phase 1 / `M1` Deliverable & Acceptance Condition Matrix

| M1 Requirement / Task | Current Status | Merged Baseline Evidence (`T-003`–`T-006`) | Remaining Unverified Condition / Evidence Gap |
| :--- | :--- | :--- | :--- |
| **`T-003` — Relational DB Schema & Exact `Decimal` Models** | **VERIFIED (`COMPLETE / MERGED`)** | PR [#3](https://github.com/Kathuskan/CSE-FIA/pull/3) (`4c47a678f37e207b92c170dac6e68498186cdc74`): 10 SQLAlchemy models, `ExactDecimal`/`ConfidenceDecimal` (`0` `FLOAT` columns), single-authoritative partial index, read-only session factory tested. | None for `T-003`. |
| **`T-004` — Seed Catalog, 19 Metrics & Beginner Glossary** | **VERIFIED (`COMPLETE / MERGED`)** | PR [#4](https://github.com/Kathuskan/CSE-FIA/pull/4) (`04a5f9a5e39baccadb66ad86cddd56b14a9907b9`): 11 companies (Batch 1 active, Batch 2 inactive), 19 metric definitions with `formula_version`, `100%` tooltip mapping, starter prompts tested. | None for `T-004`. |
| **`T-005` — Stage 1–2 CLI: Ingestion, Integrity & Scan Detection** | **VERIFIED (`COMPLETE / MERGED`)** | PR [#5](https://github.com/Kathuskan/CSE-FIA/pull/5) (`d558a663338c76f759f334b37faa336129bde0ed`): `ingest`, `ingest-manifest`, `status`; SHA-256 deduplication; magic-header/page-tree/encryption validation; `<50` chars/page `SCANNED_PAGE` exception logging; `STAGED → PROCESSING \| REJECTED`. | None for `T-005`. |
| **`T-006` — Stage 3–4 CLI: Docling + `pdfplumber` & Page Mapper** | **VERIFIED (`COMPLETE / MERGED / ACCEPTED`)** | PR [#6](https://github.com/Kathuskan/CSE-FIA/pull/6) (`32c3be3dba6cc255fa5bb7d8eb21d59962680ecc`): `extract` & `extract-pending`; sequential Docling (`900s` timeout); versioned `data/cache/parsed/<file_sha256>/`; targeted `ocrmac` Vision → `RapidOCR`/ONNX OCR; 1-based ↔ printed Arabic/Roman page mapper; `Decimal` table scorer & `pdfplumber` fallback; `35/35` tests + CI + GitGuardian + live `ACL_AR_2024_25` M3 verification (`151.0s`, `3.69 GiB` max RSS, `0` swaps). | Live Stage 3–4 parsing verified on `ACL_AR_2024_25` (`1 / 18` Batch 1 reports); remaining `17` Batch 1 reports execute in `T-010`. Review findings `M-01` and `L-01`–`L-03` logged in [risk-and-contingency-register.md](risk-and-contingency-register.md). |
| **`T-007` — Stage 5 CLI: CSE Normalization & Restatement Resolver** | **`NOT STARTED` (Blocker)** | Not yet implemented. | Must implement `DI-001`–`DI-009` (`GROUP`/`COMPANY` header flattening, per-table `LKR '000`/`LKR Mn` scaling, `(x) → -x`, append-only `ORIGINAL`/`RESTATED` comparative resolution, `PROCESSING → EXTRACTED`) **and enforce Finding `M-01`** (flag multi-number collapsed cells to `INGESTION_EXCEPTION`; never silently extract the first number). |
| **`T-008` — Stage 6 CLI: Automated Accounting & Provenance Gate** | **`NOT STARTED` (Blocker)** | Not yet implemented. | Must implement and verify `Assets == Liabilities + Equity` (`<= 0.1%` tol), `PBT - Tax ≈ PAT`, domain/ratio bounds (`Total CAR >= Tier 1 CAR`), FYE continuity, and `100%` provenance completeness gate (`EXTRACTED → VERIFICATION_REQUIRED`). |
| **`T-009` — Stage 7 CLI: Human Verification Sheet & Sign-Off CLI** | **`NOT STARTED` (Blocker)** | Not yet implemented. | Must implement per-report verification sheet export and `VERIFICATION_REQUIRED → VERIFIED` sign-off command blocking transition whenever any `OPEN` `INGESTION_EXCEPTION` remains. |
| **`T-010` — Full Batch 1 Execution (18 PDFs) & PO Human Spot-Check** | **`NOT STARTED` (Blocker)** | Only `1` sample PDF (`ACL_AR_2024_25`) verified through Stages 1–4 in temporary test storage; persistent Batch 1 SQLite DB not yet populated. | Must run Stages 1–7 across all `18` Batch 1 reports (`COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, `ACL`), populate Layer 1 Basics/Segments/Risks/Share Info, resolve all `OPEN` exceptions (`0` unresolved), log pre-review extraction accuracy, and obtain **Product Owner human spot-check sign-off on 100% of published Batch 1 core metrics**. |
