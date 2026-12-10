"""Queue metrics defined on the API side (the worker's live in worker_metrics.py).

Kept separate so the API's /metrics does not export worker-only gauges stuck at 0.
"""

from prometheus_client import Counter

JOBS_ENQUEUED = Counter("nq_story_jobs_enqueued_total", "Story jobs accepted onto the queue.")
