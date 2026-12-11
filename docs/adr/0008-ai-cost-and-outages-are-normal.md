# 0008. AI cost and outages are normal operating conditions

Status: accepted · Date: 2026-12-10 · Code: `llm/gateway.py`, `services/screening.py`

## Context
LLM providers rate-limit, slow down and go down, and spend grows with every resume. A
screening tool that stops working or runs up a surprise bill fails its customers.

## Decision
Every AI call goes through one gateway: a concurrency cap, a content-hash cache, a circuit
breaker per model, a fallback model, cost tracking, and a spending cap for each batch. On top of it,
each organisation has a monthly budget (`llm_monthly_budget_usd`); when it's used up,
batches score rules-only and are flagged, and the audit log records why.

## Consequences
- Outages and budget exhaustion degrade the score's depth, not availability.
- Spend is visible per batch, per model (metrics) and per organisation.
- The cache is per worker today, so two workers can pay for the same resume once each.

## Alternatives considered
- **Fail the batch when the AI is unavailable:** simple, and leaves recruiters stuck.
