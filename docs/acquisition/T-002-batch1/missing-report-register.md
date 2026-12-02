# CSE-FIA — T-002 Batch 1 Missing & Invalid Report Register

| Metadata | Value |
| :--- | :--- |
| **Task ID** | `T-002` — Batch 1 Official PDF Acquisition & Audit |
| **Milestone** | `M0` — Environment Ready & Batch 1 PDF Audit |
| **Audit Date** | 2026-12-02 |
| **Target Reports** | 18 (6 Batch 1 companies × 3 latest consecutive financial years) |
| **Valid Complete Annual Reports** | **18 / 18 (100%)** |
| **Missing Reports** | **0** |
| **Invalid / Corrupted / Duplicate Reports** | **0** |

---

## 1. Missing Report Summary

**Zero missing reports.** All 6 Batch 1 companies have 3 consecutive, complete, audited annual reports covering their three latest completed financial years:

| Ticker | Company Name | Fiscal Year-End | Expected Consecutive Years | Acquired & Validated Years | Missing Years | Gap Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `COMB` | Commercial Bank of Ceylon PLC | Dec 31 | `2023`, `2024`, `2025` | `2023`, `2024`, `2025` | None | `0` gaps |
| `HNB` | Hatton National Bank PLC | Dec 31 | `2023`, `2024`, `2025` | `2023`, `2024`, `2025` | None | `0` gaps |
| `SAMP` | Sampath Bank PLC | Dec 31 | `2023`, `2024`, `2025` | `2023`, `2024`, `2025` | None | `0` gaps |
| `JKH` | John Keells Holdings PLC | Mar 31 | `2023/24`, `2024/25`, `2025/26` | `2023/24`, `2024/25`, `2025/26` | None | `0` gaps |
| `DIAL` | Dialog Axiata PLC | Dec 31 | `2023`, `2024`, `2025` | `2023`, `2024`, `2025` | None | `0` gaps |
| `ACL` | ACL Cables PLC | Mar 31 | `2023/24`, `2024/25`, `2025/26` | `2023/24`, `2024/25`, `2025/26` | None | `0` gaps |

---

## 2. Invalid, Corrupted, Substituted, or Duplicate File Register

| Category | Count | Finding |
| :--- | :---: | :--- |
| Unreadable / corrupted PDFs | `0` | All 18 files open cleanly via `pypdfium2` (`4.30.0` / `libpdfium 6462`). |
| HTML error pages saved as `.pdf` | `0` | All 18 files start with valid `%PDF-1.x` magic headers (`%PDF-1.4` to `%PDF-1.7`). |
| Password-locked / encrypted PDFs | `0` | Zero encrypted documents. |
| Interim / standalone-only / non-annual substitutions | `0` | All 18 documents are full Annual Reports (188–620 pages) containing Independent Auditor's Reports, Primary Financial Statements, Notes, and Narrative sections, with both Consolidated (`GROUP`) and Standalone (`BANK` / `COMPANY`) columns. |
| Duplicate binaries (by `SHA-256`) | `0` | 18 distinct SHA-256 digests across 18 files. |

---

## 3. Non-Blocking Operational Observations (Preserved as Downloaded)

In accordance with T-002 strict boundaries (*"Do NOT download or replace reports"*), local files were inspected in place without renaming or modifying binaries. Two minor filename quirks exist on disk and are recorded in `manifest.json` / `manifest.csv` so `T-005` ingestion CLI handles paths cleanly:

1. **`SAMP_AR_2023` (`data/raw/annual_reports/batch1/SAMP/ sam_2023.pdf`):** Filename begins with a single leading ASCII space (`' sam_2023.pdf'`). File content is 100% valid (`SHA-256: dc7788af476a...`, 464 pages).
2. **`ACL_AR_2023_24` (`data/raw/annual_reports/batch1/ACL/ACL_Cables_AR_2023_24.pdf.pdf`):** Filename carries a double `.pdf.pdf` suffix. File content is 100% valid (`SHA-256: 36e8a29e7983...`, 204 pages).
3. **Fiscal Year-End Alignment (`DI-005` / `FR-010` — Expected Domain Property, Not a Gap):**
   - `COMB`, `HNB`, `SAMP`, and `DIAL` report on a **31 December** year-end (`2023`, `2024`, `2025`).
   - `JKH` and `ACL` report on a **31 March** year-end (`2023/24`, `2024/25`, `2025/26`).
   - This matches the approved architecture (`DI-005`) and will be surfaced automatically by the Peer Comparison Mismatch Guardrail Service (`T-012`).
