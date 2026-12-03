from dataclasses import dataclass
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, is_cancelled_exception


@dataclass
class InvoiceInput:
    document_id: str
    sandbox_id: str
    case_type: str
    filename: str


@workflow.defn
class InvoiceWorkflow:
    @workflow.run
    async def run(self, request: InvoiceInput) -> str:
        try:
            return await workflow.execute_activity(
                "invoice_check",
                request,
                result_type=str,
                start_to_close_timeout=timedelta(seconds=45),
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
        except ActivityError as exc:
            if is_cancelled_exception(exc):
                raise
            return await workflow.execute_activity(
                "invoice_fail",
                request,
                result_type=str,
                start_to_close_timeout=timedelta(seconds=20),
                retry_policy=RetryPolicy(maximum_attempts=5),
            )
