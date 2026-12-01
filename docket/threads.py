import asyncio
from collections.abc import Callable


async def run_to_end[T](func: Callable[..., T], /, *args) -> T:
    """asyncio.to_thread, except that a cancellation waits for the thread to finish before
    it propagates. A cancelled to_thread leaves its thread running, so cleanup that reads
    what the thread did could run first and see nothing."""
    task = asyncio.ensure_future(asyncio.to_thread(func, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                pass
        raise
