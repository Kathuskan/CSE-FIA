# Coordinated Publication and Rollback

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 9.2) |

## Solving Cross-Store Consistency (SQL + Qdrant)

Because SQLite/PostgreSQL and Qdrant do not share a single distributed transaction, CSE-FIA uses a **Two-Phase Release-Pointer Publication Strategy**:

### Phase 1 — Prepare (Qdrant First, Invisible to Production)
1. Mint a new immutable `release_id` (e.g., `REL_20261201_001`).
2. Copy verified narrative chunks from isolated `cse_narrative_staging` into `cse_narrative_prod`, tagging every point with `{release_id, report_id, ticker, fiscal_year, is_active: true}`.
3. Verify exact point-count parity in `cse_narrative_prod` against SQL `NARRATIVE_CHUNK` count for that `release_id`.
4. *Isolation Guarantee:* Production queries filter exclusively on `release_id IN (active published releases from SQL)`—newly uploaded vectors remain completely invisible until Phase 2 commits.

### Phase 2 — Atomic SQL Commit
Inside one ACID SQL transaction:
1. Update `ANNUAL_REPORT.lifecycle_state = 'PUBLISHED'` and `release_id = 'REL_20261201_001'`.
2. Update `is_authoritative` pointers on any superseded comparative `FINANCIAL_FACT` rows (preserving original rows intact).
3. Insert/activate `PUBLICATION_RELEASE(is_active_prod = true)` and mark `NARRATIVE_CHUNK.index_state = 'PUBLISHED'`.

## Failure Handling, Reprocessing & Instant Rollback

* **Phase 1 Failure:** Delete partial points matching `release_id` from `cse_narrative_prod`; SQL remains untouched.
* **Phase 2 Failure:** SQL rolls back automatically; cleanup command deletes orphaned `release_id` points from Qdrant.
* **Post-Publish Rollback:** Flip `PUBLICATION_RELEASE.is_active_prod` back to the prior `release_id` and revert `ANNUAL_REPORT.lifecycle_state` in a single SQL transaction—instantly hiding both structured facts and narrative chunks from production users.
* **Reprocessing:** Re-ingesting a corrected report increments `report_version` (`V1` → `V2`), runs the full verification pipeline, and marks `V1` chunks `RETIRED` upon Phase 2 commit.
