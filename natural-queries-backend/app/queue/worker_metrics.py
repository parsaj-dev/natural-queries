"""Worker-side queue metrics. Labels are small fixed sets only."""

from prometheus_client import Counter, Gauge, Histogram

JOBS = Counter(
    "nq_story_jobs_total", "Finished job attempts by outcome.", ["outcome"]
)  # succeeded | retried | dead
RETRIES = Counter("nq_story_job_retries_total", "Jobs scheduled for another attempt.")
DEAD_LETTERED = Counter(
    "nq_story_jobs_dead_lettered_total", "Jobs moved to the DLQ.", ["reason"]
)  # max_attempts | malformed
CLAIMED = Counter(
    "nq_story_jobs_claimed_total", "Messages recovered from a dead or stalled consumer."
)

# Seconds to minutes: a Story is several LLM calls plus a repair loop.
JOB_DURATION = Histogram(
    "nq_story_job_duration_seconds",
    "Processing time of one attempt.",
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300),
)
JOB_LATENCY = Histogram(
    "nq_story_job_latency_seconds",
    "Enqueue to success: what the user waits.",
    buckets=(0.5, 1, 5, 10, 30, 60, 120, 300, 600, 1800),
)

QUEUE_DEPTH = Gauge("nq_story_queue_depth", "Messages not yet delivered plus delivered, unacked.")
QUEUE_DELAYED = Gauge("nq_story_queue_delayed", "Jobs waiting out a retry backoff.")
DLQ_SIZE = Gauge("nq_story_dlq_size", "Entries in the dead-letter stream.")

# Create every labelled series at 0 up front. A series that first appears with
# value 3 has no earlier sample, so increase() reads it as no change and the
# DLQ alert would never fire on the first dead letters after a worker start.
for _outcome in ("succeeded", "retried", "dead"):
    JOBS.labels(_outcome)
for _reason in ("max_attempts", "malformed"):
    DEAD_LETTERED.labels(_reason)
