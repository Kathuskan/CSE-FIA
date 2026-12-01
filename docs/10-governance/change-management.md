# Change Management & Documentation Versioning

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | VCOS Governance Standards |

## Change Control Rules

1. **Product Scope / PRD Changes:** Require explicit Product Owner approval and an update to `decision-log.md` and `requirements-traceability-matrix.md`.
2. **Architecture & ADR Changes:** Never silently modify an approved ADR. Create a superseding ADR entry in [ADR-INDEX.md](../02-architecture/architecture-decisions/ADR-INDEX.md), document trade-offs, and obtain Product Owner sign-off.
3. **Metric Formula Changes:** Increment `formula_version` (e.g., `corp_opm_v1.0` → `v1.1`), update [financial-metric-catalog.md](../03-data/financial-metric-catalog.md), and re-run deterministic `pytest` vectors.
4. **Documentation Versioning:** Use semantic versions (`v1.0` baseline, `v1.1` minor clarifications, `v2.0` major scope/V2 updates) and update each document's metadata header status (`DRAFT`, `PROPOSED`, `PENDING PRODUCT OWNER APPROVAL`, `APPROVED`, `REFERENCE`, `DEFERRED`).
