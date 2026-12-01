# Contribution & Solo-Developer AI Workflow

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | VCOS Workflow & Approved Technical Architecture v1.1 (Section 18) |

## Solo Developer + AI Coding Agent Discipline

* **Documentation-First Truth:** Every implementation task references its `FR-*`, `DI-*`, `ADR-*`, and specification doc before generating code.
* **Branching & Small Commits:** Work on small feature branches per phase (`phase-1-ingestion`, `phase-2-calc-engine`, etc.) with clean commit messages and `pytest` passing before merging to `main`.
* **Human Verification Gate:** AI coding agents may assist with parser scripts and test scaffolding, but the human Product Owner / developer **must** personally execute and sign off on the Stage 7 financial spot-check gate before publishing any company report.
* **No Silent Scope Creep:** Any deviation from approved ADRs or PRD requirements must go through [change-management.md](../10-governance/change-management.md).
