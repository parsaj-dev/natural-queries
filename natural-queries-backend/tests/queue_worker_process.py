"""A real worker process with the lesson writing stubbed, for the kill test.

``HANG=1`` makes it take a job and never finish, so the test can SIGKILL it mid-job.
"""

import asyncio
import os

from app.queue import worker
from tests.test_story_endpoint import _fake_story


async def generate(*args, **kwargs):
    if os.environ.get("HANG"):
        await asyncio.sleep(600)
    return _fake_story()


if __name__ == "__main__":
    worker.generate_story = generate
    asyncio.run(worker.main())
