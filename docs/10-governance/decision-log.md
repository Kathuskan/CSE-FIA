# Decision Log

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Consolidated Audit Trail) |
| **Version** | v1.0 |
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
