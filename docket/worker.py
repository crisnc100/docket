import asyncio
import ctypes
import sys
from pathlib import Path

from temporalio.client import Client
from temporalio.worker import Worker

from docket.activities import Activities
from docket.beta import refuse_unsafe_start
from docket.invoices.activities import InvoiceActivities
from docket.invoices.workflow import InvoiceWorkflow
from docket.runtime import Runtime
from docket.workflows import FileDocumentWorkflow

PR_SET_DUMPABLE = 4


def undumpable() -> None:
    """The parser's child runs as the worker's user, which could otherwise read the worker's
    variables, keys included, from /proc. This is hygiene against leaks, not a sandbox."""
    if sys.platform != "linux":
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(PR_SET_DUMPABLE) failed")


async def run_worker(runtime: Runtime | None = None) -> None:
    runtime = runtime or Runtime()
    refuse_unsafe_start(runtime.settings)
    undumpable()
    runtime.ensure_bucket()
    client = await Client.connect(runtime.settings.temporal_address)
    activities = Activities(runtime)
    try:
        async with Worker(
            client,
            task_queue=runtime.settings.docket_task_queue,
            workflows=[FileDocumentWorkflow, InvoiceWorkflow],
            activities=activities.registered() + InvoiceActivities(runtime).registered(),
        ):
            Path("/tmp/docket-worker-ready").touch()
            print("Docket worker ready", flush=True)
            await asyncio.Event().wait()
    finally:
        Path("/tmp/docket-worker-ready").unlink(missing_ok=True)
        runtime.close()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
