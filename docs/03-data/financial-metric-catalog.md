# Financial Metric Catalog

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (19 Metrics & Core Rules) / `PENDING PRODUCT OWNER APPROVAL` (`OQ-008` Convention Tie-Breakers) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 11), Approved Technical Architecture v1.1 (Section 10) |

## Global Calculation Rules

* **Zero LLM Arithmetic:** All calculations execute in pure Python (`decimal.Decimal`, `ROUND_HALF_UP`).
* **Default Scope:** `GROUP` (Consolidated) default, falling back to `COMPANY` only if no Group statement exists, always labeled explicitly.
* **Growth Calculations:** `YoY Growth = (Current_FY - Prior_FY) / abs(Prior_FY) × 100%`, computed strictly across consecutive fiscal years. Zero or missing prior-period denominator returns `UNAVAILABLE`.
* **Formula Versioning:** Every derived metric records `formula_version` (e.g., `val_pe_v1.0`).
* **Pending PO Convention Confirmations (`OQ-008`):** Basic vs. Diluted EPS for P/E (recommend **Basic EPS**); Declared vs. Paid DPS for Dividend Yield (recommend **Declared Total Annual DPS**); Attributable vs. Total PAT for Net Margin (recommend **Attributable PAT**); Closing-Equity fallback badge if earliest loaded year lacks opening equity.

## 1. Valuation Metrics (Manual User Share Price)

| Metric | Formula & Version | Inputs | Period & Scope | Unit | Missing / Negative / Edge Handling | Origin & Citations |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **P/E Ratio** *(OQ-008)* | `User_Share_Price / Basic_EPS` (`val_pe_v1.0`) | `share_price > 0`, `BASIC_EPS` | Latest FY; Group | `x` | Reject `share_price <= 0`; `EPS <= 0` → `N/A (Loss-making period)`; missing → `UNAVAILABLE`. | `DERIVED`; cite EPS report/page + FYE date. |
| **P/B Ratio** | `User_Share_Price / NAV_Per_Share` (`val_pb_v1.0`) | `share_price > 0`, `NAV_PER_SHARE` | Latest `period_end_date`; Group | `x` | `NAV <= 0` → `N/A (Negative book value)`; missing → `UNAVAILABLE`. | `DERIVED`; cite NAV report/page + balance-sheet date. |
| **Dividend Yield** *(OQ-008)* | `(Annual_DPS / User_Share_Price) × 100` (`val_dy_v1.0`) | `share_price > 0`, `COMMON_DPS` | Latest FY; Ordinary voting | `%` | `DPS == 0` → `0.00%`; missing → `UNAVAILABLE`; label cash/scrip basis. | `DERIVED`; cite DPS note/page + FY alignment. |

## 2. Banking Metrics (`COMB`, `HNB`, `SAMP` — Dec 31 FYE)

| Metric | Description | Formula / Source | Unit | Origin | Validation & Edge Handling | Citation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Net Interest Margin (NIM)** | Core lending spread over interest-earning assets. | Prefer CBSL-basis disclosed NIM; fallback `NII / Avg_IEA × 100` (`bank_nim_v1.0`). | `%` | `REPORTED` / `DERIVED` | Bounds `0%–25%`; flag negative; `UNAVAILABLE` if absent. | Exact AR & printed page. |
| **Cost-to-Income Ratio** | Operating efficiency (lower = leaner). | Prefer disclosed; fallback `OpEx / Total_Op_Income × 100` (`bank_cti_v1.0`). | `%` | `REPORTED` / `DERIVED` | Bounds `0%–150%`; store `definition_variance_note` for VAT/SSCL. | Exact AR page + definition note. |
| **Stage 3 Impaired Loans** | Credit-impaired loans under SLFRS 9. | CBSL/SLFRS 9 disclosed Stage 3 ratio. | `%` | `REPORTED` | Never substitute legacy NPL; label Gross vs. Net allowance. | SLFRS 9 / Risk note page. |
| **Tier 1 CAR** | Core Basel III regulatory capital buffer. | Disclosed `Tier_1_Capital / RWA × 100`. | `%` | `REPORTED` | Bounds `0%–50%`; never estimate. | Capital Adequacy note page. |
| **Total CAR** | Total Basel III regulatory capital buffer. | Disclosed `Total_Capital / RWA × 100`. | `%` | `REPORTED` | Must satisfy `Total_CAR >= Tier1_CAR`. | Capital Adequacy note page. |
| **CASA Ratio** | Share of low-cost Current & Savings deposits. | Prefer disclosed; fallback `(Current + Savings) / Total_Deposits × 100` (`bank_casa_v1.0`). | `%` | `REPORTED` / `DERIVED` | Bounds `0%–100%`; zero deposits → `UNAVAILABLE`. | Deposits note / highlights page. |
| **ROE** | Return on shareholders' equity. | Prefer disclosed; fallback `PAT_Attr / Avg_Equity_Attr × 100` (`bank_roe_v1.0`). | `%` | `REPORTED` / `DERIVED` | `Avg_Equity <= 0` → `N/A (Negative equity)`. | Highlights / FS pages. |
| **DPS** | Annual dividend per ordinary voting share. | Disclosed total annual DPS. | `LKR/sh` | `REPORTED` | Separate Voting vs. Non-Voting; `0.00` only if declared zero. | Dividend / Share Info page. |

## 3. Corporate Metrics (`DIAL`, `JKH`, `ACL`, `HHL`, `HAYL`, `SINS`, `LIOC`, `PKME`)

| Metric | Description | Formula / Source | Unit | Origin | Validation & Edge Handling | Citation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Revenue** | Consolidated turnover from continuing operations. | Reported Revenue. | `LKR_MN` | `REPORTED` | Must be `>= 0`; flag discontinued operations if restated. | Income Statement page. |
| **Operating Margin** | Core operating profit % of sales. | `EBIT / Revenue × 100` (`corp_opm_v1.0`). | `%` | `DERIVED` | `Revenue == 0` → `UNAVAILABLE`; show negative clearly. | Income Statement + lineage. |
| **Net Profit Margin** *(OQ-008)* | Bottom-line profit % of sales. | `PAT / Revenue × 100` (`corp_npm_v1.0`). | `%` | `DERIVED` | `Revenue == 0` → `UNAVAILABLE`; label Total vs. Attributable PAT. | Income Statement + lineage. |
| **Debt-to-Equity** | Financial leverage ratio. | `Total_Interest_Bearing_Debt / Total_Equity` (`corp_dte_v1.0`). | `x` | `DERIVED` | `Total_Equity <= 0` → `N/A (Negative equity)`; note SLFRS 16 leases. | Balance Sheet + Borrowings note. |
| **Interest Coverage** | Ability to cover interest from EBIT. | `EBIT / Finance_Costs` (`corp_ic_v1.0`). | `x` | `DERIVED` | `Finance_Costs <= 0` → `N/A (No finance cost)`. | Income Statement + Finance note. |
| **Operating Cash Flow** | Cash generated from core operations. | Reported `OCF` + derived `FCF = OCF - CapEx` & `OCF/PAT` (`corp_cf_v1.0`). | `LKR_MN` | `REPORTED` & `DERIVED` | Preserve negative `(parentheses)`; omit `OCF/PAT` if `PAT <= 0`. | Cash Flow Statement page. |
| **ROE** | Return on owners' equity. | `PAT_Attr / Avg_Equity_Attr × 100` (`corp_roe_v1.0`). | `%` | `DERIVED` | `Avg_Equity <= 0` → `N/A (Negative equity)`. | Income Statement + Balance Sheet. |
| **DPS** | Annual dividend per ordinary share. | Disclosed total annual DPS. | `LKR/sh` | `REPORTED` | `0.00` only if declared zero; otherwise `UNAVAILABLE`. | Dividend / Share Info page. |
