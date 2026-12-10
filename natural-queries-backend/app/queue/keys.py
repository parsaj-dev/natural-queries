"""Redis key names, in one place so the API and the worker cannot drift apart."""

STREAM = "nq:story:jobs"
GROUP = "nq-story-workers"
DELAYED = "nq:story:delayed"  # ZSET: job id scored by the epoch second it is due
DLQ = "nq:story:dlq"

# Approximate cap so acked entries do not pile up forever. Far above any real backlog.
STREAM_MAXLEN = 100_000


def job_key(job_id: str) -> str:
    return f"nq:story:job:{job_id}"


JOB_PREFIX = "nq:story:job:"


def idem_key(digest: str) -> str:
    return f"nq:story:idem:{digest}"


def lock_key(job_id: str) -> str:
    return f"nq:story:lock:{job_id}"
