# 9. MVP Release Plan (Batch 1 End-to-End & Batch 2 Rollout)

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Release Scope** | **Release 1A (Batch 1 Local End-to-End MVP — `M5`)** → **Release 1B (Full 11-Stock Catalog + Lightweight Public Beta — `M7`)** |

## Batch 1 End-to-End User Capability Verification (All 9 Required Journeys)

Before Batch 1 MVP (`M5`) is declared complete, a beginner retail investor must be able to execute all 9 journeys end-to-end across `COMB`, `HNB`, `SAMP`, `JKH`, `DIAL`, and `ACL`:

| # | User Capability | Supporting Tasks | Verification Criterion |
| :--- | :--- | :--- | :--- |
| **1** | **Select a supported company** from the Curated Company Directory (Banks vs. Non-Banks + search). | `T-004`, `T-014`, `T-024` | All 6 Batch 1 companies selectable; search filters by ticker or legal name. |
| **2** | **View available annual report years** and documented gaps. | `T-002`, `T-010`, `T-025` | Displays exact loaded years, fiscal year-end (`Dec 31` / `Mar 31`), and official CSE/IR links; gaps explicitly noted. |
| **3** | **Explore financial health information** (Layer 1 Basics + Layer 2 Snapshot + inline beginner tooltips). | `T-010`, `T-011`, `T-025` | Group-default Bank (8 metrics) or Corporate (8 metrics) schema displayed with `Reported/Derived/Unavailable` tags, cited risks, and 100% tooltip coverage. |
| **4** | **Compare financial metrics across years** (multi-year trends & YoY growth). | `T-007`, `T-011`, `T-025` | 3-year consecutive trends display authoritative figures (with `Restated` badge where applicable) and exact YoY growth. |
| **5** | **Enter a share price manually** for P/E, P/B, and Dividend Yield. | `T-011`, `T-014`, `T-026` | Valid positive LKR price computes deterministic ratios with period/basis citations; invalid or loss-making edge cases handled cleanly. |
| **6** | **Ask grounded questions** about loaded company reports via the AI Analyst. | `T-017`–`T-020`, `T-027` | Starter prompts and free-text queries route cleanly through Thin LangGraph DAG using verified SQL + Python math + hybrid RAG. |
| **7** | **Receive answers with verifiable citations** (exact annual report & printed page + excerpt preview). | `T-013`, `T-019`, `T-025`, `T-027` | Every material claim carries clickable `[TICKER YEAR AR, p. X]` opening verified excerpt and official CSE/IR URL (`0%` fabricated pages). |
| **8** | **Compare supported companies** side by side. | `T-012`, `T-014`, `T-026` | Same-sector peers align cleanly; Bank-vs-Corporate or Dec-vs-Mar selections display prominent mismatch warnings and suppress incompatible ratios. |
| **9** | **See appropriate warnings or refusals** when evidence is missing or out of scope. | `T-019`, `T-020`, `T-027` | Buy/Sell/Hold, target-price, live-price, and uncovered-ticker queries trigger polite factual refusals with suggested questions; persistent non-advice disclaimer visible. |

## Batch 2 Expansion & Public Beta Rollout (`M6` → `M7`)
1. Only after `M5` passes Product Owner sign-off, run `HHL`, `HAYL`, `SINS`, `LIOC`, and `PKME` (official CSE annual reports only) through the proven Stages 1–9 pipeline (`T-029`).
2. Complete 3–5 beginner usability walkthroughs (`T-030`, target `>= 4/5` clarity) and beta security/rate-limiting hardening (`T-031`).
3. Deploy lightweight login-free, IP rate-limited public beta (`T-032`) upon Product Owner Go-Live approval (`M7`).
