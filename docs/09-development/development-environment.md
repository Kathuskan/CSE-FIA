# Development Environment (macOS MacBook Air M3)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (Hardware Context & Core Stack) / `PROPOSED` (Specific Tool Versions) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 18, ADRs) |

## Target Hardware & Compatibility

* **Developer Machine:** macOS MacBook Air M3 (Apple Silicon ARM64, fanless unified memory).
* **Core Software Stack (All Native ARM64):**
  * **Python:** `3.11+` managed via `uv` or `venv` + pinned lockfile.
  * **Backend & Orchestration:** `FastAPI`, `SQLAlchemy`, `Pydantic`, `LangGraph`, `Qdrant` client, `ONNX Runtime` (benchmark-gated).
  * **Offline Ingestion:** `Docling`, `pdfplumber`, local OCR engine.
  * **Frontend:** `Node.js 20+` LTS, `React`, `Vite`, `TypeScript`, `Tailwind CSS`.
  * **Local Services:** `Docker Desktop` / `Colima` (for local Qdrant container if not using embedded mode), `Ollama` (Metal-accelerated local LLM for offline dev), local `MLflow` tracking server.

## M3 Resource Discipline

* **Never run heavy Docling PDF parsing and local Ollama inference concurrently** to avoid unified-memory swap pressure.
* Ingest Batch 1 PDFs sequentially (1 report at a time) with intermediate disk checkpoints to avoid fanless thermal throttling.
