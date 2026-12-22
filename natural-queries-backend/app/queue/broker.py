"""What the worker needs from a message broker, and nothing about how it does it.

Two implementations: ``redis_broker`` (Redis Streams, the default and what the live
app runs) and ``kafka_broker`` (any Kafka-compatible broker, tested in CI).

The contract both keep, checked by tests/test_queue_contract.py:

- Delivery is at-least-once. A message that is not acked is delivered again.
- ``retry`` and ``dead_letter`` return only once the broker has stored the copy, so
  the caller can ack the original afterwards and a crash in between duplicates a
  message but never loses one.
- A retry is never delivered before it is due. It may be delivered later.

A job's status, its dedupe key and its lock are not the broker's business. They live
in Redis with either backend: Kafka is a log and cannot look a job up by id.
"""

from dataclasses import dataclass
from typing import Protocol


class QueueUnavailable(Exception):
    """The broker could not be reached or did not confirm in time."""


@dataclass(frozen=True)
class Message:
    id: str  # opaque to the worker: a stream entry id, or topic:partition:offset
    fields: dict[str, str]


@dataclass(frozen=True)
class Stats:
    depth: int  # not yet delivered, plus delivered and unacked
    delayed: int  # waiting out a retry backoff
    dead: int  # entries in the dead-letter queue


class Broker(Protocol):
    async def setup(self) -> None:
        """Create the group or topics if missing. Safe to call again after a failure."""

    async def recover(self) -> list[Message]:
        """Work that needs a nudge to come back: due retries and dead workers' messages."""

    async def receive(self, block_ms: int) -> list[Message]:
        """New work, waiting up to ``block_ms`` for it."""

    async def ack(self, msg_id: str) -> None: ...

    async def touch(self, msg_id: str) -> None:
        """Called during a long job so the broker does not take this worker for dead."""

    async def retry(
        self, job_id: str, fields: dict[str, str], attempt: int, delay: float
    ) -> None: ...

    async def dead_letter(self, entry: dict[str, str]) -> None: ...

    async def idle_block_ms(self) -> int:
        """How long ``receive`` may block without making a due retry late."""

    async def stats(self) -> Stats: ...

    async def close(self) -> None: ...
