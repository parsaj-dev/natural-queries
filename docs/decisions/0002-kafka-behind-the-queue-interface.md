# 2. Kafka is a second backend behind the lesson queue, tested in CI only

Date: 2026-12-22. Status: accepted.

## Context

The lesson queue ran only on Redis Streams, and the worker called Redis stream
commands directly. Supporting Kafka means finding out which of the queue's guarantees
came from the design and which came from Redis.

## Decision

- The worker keeps the job rules (attempts, backoff, locks, dead-letter reasons).
  Moving messages is behind `app/queue/broker.py`, with a Redis and a Kafka version.
- Redis stays the default and the only one deployed. Its commands and their order
  did not change, and `tests/test_story_queue.py` passes unedited.
- Job records, dedupe keys and locks stay in Redis for both.
- `aiokafka` is an optional extra. The worker is asyncio and so is the client.
- CI runs the shared tests on Redpanda and on Apache Kafka.

## Why not the alternatives

- **Offset tracking per message, to run several jobs per partition at once.** More
  throughput, but a crash replays more and the bookkeeping is the hard part of Kafka
  consumers. One job at a time per worker is what the Redis version does as well.
- **Sending a blocked job to a retry topic instead of pausing its partition.** It frees
  the partition, but the job's place in line and its count of attempts both blur.
- **Keeping retry times in the Redis sorted set for both.** Simpler, but then Kafka
  would carry only the easy half of the queue.
- **Redpanda 26.3 or later.** Its source is closed from 26.3.1. The tests pin 26.1.

## Consequences

The differences that cannot be hidden are in the backend README, under "Kafka as the
other backend". The main one: on Kafka a slow job holds up the jobs behind it in its
partition, and the number of partitions caps the number of busy workers. For
minute-long, independent jobs like these, Redis Streams is the better fit.
