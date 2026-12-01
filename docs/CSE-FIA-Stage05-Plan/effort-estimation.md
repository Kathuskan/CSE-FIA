# 5. Time and Effort Estimation

| Metadata | Value |
| :--- | :--- |
| **Status** | `PROPOSED` — `PENDING PRODUCT OWNER APPROVAL` |
| **Profile** | Solo developer assisted by AI coding agents (`Antigravity` + `Gemini`) on **macOS MacBook Air M3** |
| **Calendar Note** | Effort ranges are stated in **hours and 8-hour working-day equivalents**; no arbitrary calendar deadline is assumed. |

## Effort Breakdown by Phase & Task Group

| Phase / Work Area | Tasks | Effort Range (Hours) | Effort Range (Days) | Complexity | Key Uncertainties & Estimate Drivers |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Phase 0: Prep & Batch 1 PDF Audit** | `T-001`, `T-002` | 12–20h | 1.5–2.5d | Low | Finding clean official PDFs & stable CSE/IR URLs for all 18 Batch 1 reports. |
| **Phase 1: Schema & Offline Ingestion CLI** | `T-003`–`T-009` | 32–52h | 4.0–6.5d | High | **Highest variance:** CSE table layout quirks (multi-level Group/Company headers, rotated spreads, scanned pages). |
| **Phase 1B: Batch 1 Human Verification** | `T-010` | 12–20h | 1.5–2.5d | Medium | ~30–60 min per report across 18 PDFs depending on exception volume & restated comparatives. |
| **Phase 2: Calc Engine & Zero-LLM Core API** | `T-011`–`T-014` | 24–40h | 3.0–5.0d | Medium | Edge-case unit testing across Bank vs. Corporate definitions (`DI-009`). |
| **Phase 3: Two-Phase Qdrant, LangGraph & AI Analyst** | `T-015`–`T-020` | 36–60h | 4.5–7.5d | High | Tuning citation-verifier regeneration prompts and exact page-label matching. |
| **Phase 4: Golden Set, RAGAS/MLflow & ONNX Reranker** | `T-021`–`T-023` | 20–36h | 2.5–4.5d | Medium–High | Manually verifying 50–60 golden Q&A pairs + iterating prompts/chunking if Faithfulness starts below `0.90`. |
| **Phase 5: React Beginner UI & Batch 1 E2E** | `T-024`–`T-028` | 36–56h | 4.5–7.0d | Medium | Polishing beginner-friendly tooltips, citation preview drawers, and mismatch warning UX. |
| **Subtotal — Batch 1 Local End-to-End MVP (`M0`–`M5`)** | **`T-001`–`T-028`** | **172–284h** | **21.5–35.5d** | — | Delivers complete working MVP on 6 flagship stocks. |
| **Phase 6: Batch 2 Rollout (5 Companies)** | `T-029` | 20–36h | 2.5–4.5d | Medium | Conglomerate report density (`HAYL`, `HHL` 350–450 pages) + `PKME` shorter history. |
| **Phase 7: Usability Walkthrough & Public Beta** | `T-030`–`T-032` | 16–28h | 2.0–3.5d | Low–Medium | Scheduling 3–5 beginner testers and verifying cloud hosting/rate-limit config. |
| **Total Full MVP + Batch 2 + Public Beta (`M0`–`M7`)** | **`T-001`–`T-032`** | **208–348h** | **26.0–43.5d** | — | Excludes `P2` (`T-033`: 3–5h) and deferred `P3` V2 items. |

## Estimation Assumptions
1. AI coding assistance (`Antigravity`) accelerates boilerplate, Pydantic/SQLAlchemy schemas, `pytest` suites, and React components by ~35–50%, while **human verification (`T-010`, `T-021`, `T-029`) remains human-bound**.
2. Batch 1 PDFs are predominantly machine-readable digital PDFs (`ASM-001`); heavy OCR cleanup would push Phase 1 toward the upper bound.
3. Cloud LLM API latency and grounding quality meet targets without requiring custom fine-tuning (`ASM-004`).
