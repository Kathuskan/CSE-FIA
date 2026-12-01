# Backup and Recovery

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Sections 9.2, 16, 17) |

## Backup Strategy

1. **Pre-Publish Snapshots:** Before every Phase 2 publication commit, export a timestamped SQLite/PostgreSQL snapshot plus versioned JSON exports of verified `FINANCIAL_FACT` tables.
2. **Public Beta Daily Backups:** Automated daily off-host snapshot of the verified relational database volume.
3. **Reproducible Vector Rebuild:** Because Qdrant narrative vectors are deterministically generated from cached parsed chunks + verified SQL `NARRATIVE_CHUNK` records, `cse_narrative_prod` can be rebuilt cleanly from scratch if needed.
4. **Instant Release Rollback:** A flawed publication release is reverted in seconds by flipping `PUBLICATION_RELEASE.is_active_prod` back to the prior `release_id` inside one SQL transaction (see [publication-and-rollback.md](../04-ingestion/publication-and-rollback.md)).
