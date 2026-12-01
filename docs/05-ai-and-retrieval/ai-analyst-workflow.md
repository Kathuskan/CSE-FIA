# AI Analyst Workflow (Thin LangGraph DAG)

| Document Metadata | Value |
| :--- | :--- |
| **Document Status** | `APPROVED` (`ADR-006`) |
| **Version** | v1.0 |
| **Authoritative Source** | Approved Technical Architecture Proposal v1.1 (Section 11.2, ADR-006) |

## Thin LangGraph DAG Design

The AI Analyst uses **LangGraph** as a thin, predictable, deterministic directed workflow wrapping pure Python services (never an unconstrained autonomous multi-agent loop).

```mermaid
flowchart TD
    Start(["User Query + Optional Context"]) --> Guard["Node 1: Pre-Guardrail &
Intent Classifier"]
    Guard -->|"Advice / Live Price /
Uncovered Ticker"| Refuse["Deterministic Refusal +
Suggested Factual Questions"]
    Guard -->|"STRUCTURED_ONLY"| SQLNode["Node 2A: Verified SQL
Fact Retrieval"]
    Guard -->|"NARRATIVE_ONLY"| RAGNode["Node 2B: Qdrant Hybrid
Search + Optional Rerank"]
    Guard -->|"HYBRID"| Both["Node 2A + 2B Parallel:
SQL Facts + Hybrid RAG"]

    SQLNode --> CalcNode["Node 3: Pure Python
Calculation Engine"]
    Both --> CalcNode
    CalcNode --> Synth["Node 4: Grounded LLM
Synthesis (EvidenceBundle Only)"]
    RAGNode --> Synth

    Synth --> Verify["Node 5: Post-Generation
Citation & Numeric Verifier"]
    Verify -->|"Pass"| Out(["Final Answer + Citations +
Non-Advice Disclaimer"])
    Verify -->|"Fail (1st time)"| Synth
    Verify -->|"Fail (2nd time)"| Fallback["Safe Evidence-Only
Fallback Summary"]
    Refuse --> Out
    Fallback --> Out
```

## Key Workflow Guarantees

* **Zero LLM Math:** Node 3 runs exclusively in `cse_fia.calculations`.
* **Bounded Execution:** Maximum 1 regeneration retry on citation verification failure; deterministic fallback guarantees no infinite loops.
* **Full Observability:** Every node emits structured state traces compatible with MLflow evaluation tracking.
