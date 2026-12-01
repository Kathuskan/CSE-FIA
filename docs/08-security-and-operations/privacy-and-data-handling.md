# Privacy and Data Handling

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 16), Approved Technical Architecture v1.1 (Section 16–17) |

## Zero-PII MVP Posture

* **No User Accounts or Credentials:** The MVP and lightweight public beta require no login, email addresses, passwords, CDS account numbers, brokerage credentials, or personal portfolio holdings.
* **Public Corporate Data Only:** All ingested financial records come from publicly published CSE annual reports.
* **Copyright & Redistribution Compliance:** Full annual report PDFs are never redistributed or publicly re-hosted; public citations link to official CSE/company URLs and display only factual data and short fair-use excerpts (`<= 300 chars`).
* **Privacy-Safe Operational Logs:** Client IP addresses used for rate limiting are hashed or truncated in persistent logs; user chat queries are logged solely for anonymized quality/error monitoring with no user identity attached.
