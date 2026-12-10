# Runbook

Local stack: `cd natural-queries-backend/observability && docker compose up -d --build`
(Grafana http://localhost:13000, Prometheus http://localhost:19090, Tempo API http://localhost:13200,
API http://localhost:18000). Dashboard: **Natural Queries overview**.

Traces: Grafana > Explore > Tempo > Search, service `natural-queries-api`. A `/generate` trace shows
`pipeline.retrieval`, then per attempt `pipeline.generate` (with the outbound HTTP call under it),
`pipeline.validate`, and `pipeline.repair` when the SQL had to be fixed. Every JSON log line inside a
request carries the same `trace_id`, so a log line leads straight to its trace.

## HighErrorRate
More than 5% of requests returned 5xx for 5 minutes. 422 (bad input) and 429 (rate limit) do not count.

- **Check:** panel *Error rate (5xx share)*, then *LLM calls by provider and outcome*. Search Tempo for
  `{ status = error }` or open a recent failing `/generate` trace.
- **Likely causes:** every LLM provider failing or out of quota (the API returns 502 when all fallbacks
  fail); a bad deploy raising unhandled exceptions (500).
- **Fix:** if `outcome="error"` dominates, check provider status and API keys, switch `DEFAULT_MODEL` /
  `FALLBACK_MODELS` to a healthy provider and redeploy. If 500s: read the `request failed` log lines
  (they have a traceback and `trace_id`) and roll back the last release.

## HighLatencyP95
p95 of `/generate` above 15 seconds for 10 minutes.

- **Check:** panels *Latency p95 by route* and *LLM latency p95 by provider*; if the LLM panel is flat but
  the route is slow, look at *Mean repair rounds per /generate*. In a slow trace the longest span
  tells you which stage is to blame.
- **Likely causes:** a slow provider (the `pipeline.generate` spans are long); repair loops (several
  generate/validate/repair rounds per request, up to 3 attempts); a provider timing out (60s) and falling back.
- **Fix:** slow provider: reorder `FALLBACK_MODELS` or choose a faster default. Many repair rounds:
  inspect the `nq_sql_validation_failures_total` kinds and the validation errors in the logs;
  a prompt or schema change usually caused it, so revert it. Sustained load: raise instance count.
