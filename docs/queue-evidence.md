# Evidence: Story job queue on the local stack (captured 2026-12-10)

Stack: `natural-queries-backend/observability/docker-compose.yml` (API, worker,
Redis 7.4, mock LLM, Prometheus, Grafana, Tempo). The mock LLM's `/mode` switch
makes the provider slow (to kill the worker mid-job) or fail (to drive retries).
Demo settings: max 4 attempts, backoff base 1s, visibility timeout 15s.
The transcript below is the output of `observability/queue-demo.sh`.

## Transcript

```
## 1. Happy path: 12 distinct jobs
{"mode": "ok"}
5f041f528833483193de28a800c2c6b7 succeeded attempts=0 
f5195e13687f44e4a1a21224fd8f3f7c succeeded attempts=0 
4daa4aeadda94e2d8b7396960bcfdeeb succeeded attempts=0 
4de02c2cb2934117af2446bb8887c2fc succeeded attempts=0 
c23890e8984049489b9f391f2e2b81ac succeeded attempts=0 
7c51319d7ae74fabbf9888b7cbe3028b succeeded attempts=0 
e97bff009fbb4ba9ae62d2a23468391f succeeded attempts=0 
70947f33c442402596bef0ba7cc22e3e succeeded attempts=0 
d8b9a4bababe4e61b4c4c4ac8eefeebf succeeded attempts=0 
a93b7c0898004cd7a5a38148e630446e succeeded attempts=0 
dc4404c8b270454d934a061893d044f7 succeeded attempts=0 
3e70addceb704e2ab2cdda5b169a003e succeeded attempts=0 

## 2. Idempotency: same body twice, then with Idempotency-Key
{"job_id":"173eb73098ae46479cbe9028fc00b350","status":"queued"}
{"job_id":"173eb73098ae46479cbe9028fc00b350","status":"running"}
BYOK on the queue:
{"detail":"bring-your-own-key models use the synchronous /story endpoint; keys are never stored in the queue"} HTTP 422

## 3. Kill the worker mid-job (SIGKILL), restart, watch recovery
{"mode": "slow"}
10:13:33 job 2f2a135855c5456e9a20f18da7db4d96: running attempts=0 
10:13:33 PEL before kill:
1
1796897612840-0
1796897612840-0
dfd739f816e6-1
1
10:13:34 worker SIGKILLed
{"mode": "ok"}
10:13:38 worker restarted (new consumer name)
10:13:51 job 2f2a135855c5456e9a20f18da7db4d96: succeeded attempts=1 
PEL after:
0



nq_story_jobs_claimed_total 1.0
nq_story_jobs_claimed_created 1.7968976187467463e+09

## 4. Provider down: retries with backoff, then DLQ
{"mode": "fail"}
10:14:03 6836323f43c3432bb411621611595193 dead attempts=4 AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failur
10:14:03 19e44bd953894a5b89a9dbc0acd38e7a dead attempts=4 AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failur
10:14:03 b79610282db54a66860790e262d37f51 dead attempts=4 AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failur
{"mode": "ok"}

## 5. Poison message straight onto the stream (unknown job id)
DLQ length: 4
job_id	6836323f43c3432bb411621611595193
reason	max_attempts
error	AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failure
job_id	19e44bd953894a5b89a9dbc0acd38e7a
reason	max_attempts
error	AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failure
job_id	b79610282db54a66860790e262d37f51
reason	max_attempts
error	AllProvidersFailedError: all providers failed: groq: HTTP 500: mock story failure
job_id	does-not-exist
reason	malformed
error	missing or unknown job id

## 6. Worker log lines for retries
worker-1  | 2026-12-10 10:13:52,288 INFO job will retry
worker-1  | 2026-12-10 10:13:52,593 INFO job will retry
worker-1  | 2026-12-10 10:13:52,898 INFO job will retry
worker-1  | 2026-12-10 10:13:54,226 INFO job will retry
worker-1  | 2026-12-10 10:13:54,531 INFO job will retry
worker-1  | 2026-12-10 10:13:54,838 INFO job will retry
worker-1  | 2026-12-10 10:13:57,254 INFO job will retry
worker-1  | 2026-12-10 10:13:57,563 INFO job will retry
worker-1  | 2026-12-10 10:13:57,869 INFO job will retry
worker-1  | 2026-12-10 10:14:02,290 WARNING job dead-lettered
worker-1  | 2026-12-10 10:14:02,597 WARNING job dead-lettered
worker-1  | 2026-12-10 10:14:02,905 WARNING job dead-lettered
worker-1  | 2026-12-10 10:14:03,588 WARNING job dead-lettered
```

What it shows:

1. **Happy path.** 12 distinct jobs go from 202 to `succeeded`.
2. **Idempotency.** A repeat of the same body returns the same job id (already `running`), not a second paid generation. Bring-your-own-key requests are refused on the queue (422) so a user's key is never written to Redis.
3. **Crash recovery.** The job is `running` and its message sits in the pending entries list (PEL) of consumer `dfd739f816e6-1`. `docker kill -s KILL` takes the worker down without any chance to clean up. The restarted worker (a new consumer name) claims the message with `XAUTOCLAIM` once it has been idle past the 15s visibility timeout, and the job finishes. `attempts=1` records the crashed attempt, the PEL is empty afterwards, and `nq_story_jobs_claimed_total` is 1.
4. **Retries, then DLQ.** With the provider returning 500s, each job is retried after about 1s, 2s and 4s (the log timestamps: 10:13:52, :54, :57, then 10:14:02). After the 4th failed attempt the job is `dead` and its id, reason and last error are in the `nq:story:dlq` stream.
5. **Poison message.** A message with an unknown job id can never succeed, so it goes straight to the DLQ (`reason malformed`) with no retries.

## Metrics, alert and trace

![Story queue row of the Grafana dashboard](img/grafana-story-queue.png)

A second run with steady traffic plus 5 more failing jobs:

```
$ curl -s localhost:19090/api/v1/query --data-urlencode 'query=sum(nq_story_jobs_total) by (outcome)'
succeeded 125   retried 9   dead 4        (before the second failure burst)

$ curl -s localhost:19090/api/v1/alerts
alertname: StoryJobsDeadLettered   state: firing   activeAt: 2026-12-10T10:19:09Z
```

A bug this run caught: the DLQ alert first stayed `inactive` even with 4 dead
letters. The labelled counters (`reason="max_attempts"`) only came into being at
their first increment, so Prometheus's first sample was already 3, and
`increase()` saw no change. The worker now creates every labelled series at 0 at
startup (`app/queue/worker_metrics.py`), and a test checks that. After that change
the alert fired on the next dead letters.

Trace context goes from the API into the worker: the `traceparent` is stored on
the stream message, and the worker's consumer span is a child of the API's request
span. One trace for a job that was dead-lettered, read from Tempo:

```
natural-queries-api     POST /story/jobs     SERVER
natural-queries-worker  story.job.process    CONSUMER  (parent: the API span)   attempt 1
natural-queries-worker  POST                 CLIENT    (the LLM call)
natural-queries-worker  story.job.process    CONSUMER  (parent: the API span)   attempt 2
...                                                                             attempts 3 and 4
```

## Tests

`uv run --group etl pytest -q`: 119 passed. `tests/test_story_queue.py` (fakeredis,
generation mocked) covers enqueue, idempotent enqueue, BYOK refusal, success,
retry then success, DLQ after max attempts, malformed messages, duplicate
delivery, crash recovery by a second consumer, and a job that keeps killing
workers.
