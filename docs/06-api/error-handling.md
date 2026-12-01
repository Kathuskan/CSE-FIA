# API Error Handling

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `PROPOSED` (`PENDING PRODUCT OWNER APPROVAL`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved PRD v1.1 (Section 15), Approved Technical Architecture v1.1 (Section 13 & 16) |

## Standard Error Envelope

```json
{
  "error": {
    "code": "INVALID_SHARE_PRICE",
    "message": "Share price must be a positive numeric value in LKR.",
    "details": { "field": "share_price_lkr" }
  }
}
```

## HTTP Status & Error Code Mapping

| HTTP Status | Error Code | Trigger Condition |
| :--- | :--- | :--- |
| `400 Bad Request` | `INVALID_SHARE_PRICE` | Manual share price is `<= 0`, non-numeric, blank, or malformed. |
| `400 Bad Request` | `INVALID_COMPARISON_REQUEST` | Fewer than 2 tickers or duplicate tickers submitted to `/compare`. |
| `404 Not Found` | `COMPANY_NOT_SUPPORTED` | Ticker is outside the curated 11-company catalog or not yet published. |
| `404 Not Found` | `CITATION_NOT_FOUND` | Requested `citation_id` does not exist in active published release. |
| `429 Too Many Requests` | `RATE_LIMIT_EXCEEDED` | Client IP exceeded public beta rate limit on `/analyst/query`. |
| `503 Service Unavailable` | `AI_ANALYST_UNAVAILABLE` | Cloud LLM provider timeout, circuit breaker open, or spend cap reached (Layers 1 & 2 remain `200 OK`). |
