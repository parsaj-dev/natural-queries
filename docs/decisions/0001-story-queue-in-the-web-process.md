# 1. The lesson queue runs inside the web process in production

Date: 2026-12-11. Status: accepted.

## Context

Writing a lesson takes about a minute: several model calls and a repair loop.
As one HTTP request it dies with the connection, and the free web service is
stopped when idle and on every deploy. The queue (Redis Streams, a consumer
group, retries through a delayed set, a dead-letter stream) was already built
and tested as an API plus a separate worker. The hard limit is a running cost
of $0: one free web service, no worker service, and a free Redis that allows
500,000 commands a month.

## Decision

- Keep one code path for the worker and run it in two forms: its own process
  (`python -m app.queue.worker`, used by Compose and the Helm chart) or a task
  inside the API process (`STORY_WORKER_EMBEDDED=true`, used on Render).
- The embedded loop blocks on the stream for 30 seconds when idle, wakes early
  only when a retry is due, and skips the gauge refresh unless it did work.
- The browser sends an `Idempotency-Key` per click and polls the job. A
  bring-your-own-key lesson never enters the queue.

## Why not the alternatives

- **A second service for the worker.** Not free on this host.
- **Polling Redis every second, as the separate worker does.** About six
  commands a second is over 15 million a month, thirty times the free limit.
  At a 30 second block an always-on idle loop is about 350,000 a month, and
  the service is asleep most of the time.
- **RabbitMQ or Kafka.** Neither has a free hosted tier that fits, and one
  small Redis already gives at-least-once delivery, a pending list for crash
  recovery, and a place for the job record.
- **Server-sent events for the whole lesson.** A dropped connection or a
  restart loses the work. With a job the result waits in Redis.

## Consequences

- The API and the worker share a process, so they scale and fail together in
  production. The split form stays tested and is one setting away.
- Retries are not delayed by the long block: the loop checks the delayed set
  before it blocks and wakes when the next retry is due.
- Recovery after a stop depends on the next request waking the service.
