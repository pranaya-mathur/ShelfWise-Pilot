import json
import logging
import queue
from typing import Any, Dict, List, Optional
import boto3
from botocore.exceptions import ClientError
from app.core.config import settings

logger = logging.getLogger("queue")


class QueueService:
    """
    Production-grade Amazon SQS client abstraction supporting AWS SQS,
    LocalStack, and in-memory queue fallback for offline test suites.
    """
    def __init__(self):
        self.import_queue_url = settings.SQS_IMPORT_QUEUE_URL
        self.dlq_url = settings.SQS_DLQ_URL
        self.use_mock = not bool(settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY)
        self._local_import_queue = queue.Queue()
        self._local_dlq = queue.Queue()

        if not self.use_mock:
            self.sqs_client = boto3.client(
                "sqs",
                region_name=settings.AWS_REGION,
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                endpoint_url=settings.AWS_ENDPOINT_URL,
            )
        else:
            self.sqs_client = None
            logger.info("QueueService running in Local Queue mode")

    def enqueue_import_job(self, envelope: Dict[str, Any]) -> str:
        """
        Enqueue standard worker job envelope to catalog-import-queue.
        """
        payload = json.dumps(envelope)

        if self.use_mock or not self.sqs_client:
            msg_id = f"local_msg_{envelope.get('correlation_id', '0')}"
            self._local_import_queue.put({"ReceiptHandle": msg_id, "Body": payload})
            logger.info(f"Enqueued local import job: {envelope.get('import_id')}")
            return msg_id

        try:
            res = self.sqs_client.send_message(
                QueueUrl=self.import_queue_url,
                MessageBody=payload,
                MessageAttributes={
                    "JobType": {"StringValue": "CATALOG_IMPORT", "DataType": "String"},
                    "CorrelationId": {"StringValue": envelope.get("correlation_id", ""), "DataType": "String"},
                },
            )
            return res.get("MessageId", "")
        except Exception as e:
            logger.warning(f"SQS send_message failed or unreachable ({e}). Falling back to local queue.")
            self.use_mock = True
            msg_id = f"local_msg_{envelope.get('correlation_id', '0')}"
            self._local_import_queue.put({"ReceiptHandle": msg_id, "Body": payload})
            return msg_id

    def poll_import_messages(self, max_messages: int = 1, wait_time_seconds: int = 20) -> List[Dict[str, Any]]:
        """
        Long-poll messages from SQS import queue (Blueprint Section 12).
        """
        if self.use_mock or not self.sqs_client:
            messages = []
            try:
                # Non-blocking get for local queue
                msg = self._local_import_queue.get_nowait()
                messages.append(msg)
            except queue.Empty:
                pass
            return messages

        try:
            res = self.sqs_client.receive_message(
                QueueUrl=self.import_queue_url,
                MaxNumberOfMessages=max_messages,
                WaitTimeSeconds=wait_time_seconds,
                VisibilityTimeout=300,  # 5 minutes
            )
            return res.get("Messages", [])
        except ClientError as e:
            logger.error(f"Failed to poll SQS messages: {e}")
            return []

    def delete_message(self, receipt_handle: str):
        """
        Delete processed message from SQS queue.
        """
        if self.use_mock or not self.sqs_client:
            return

        try:
            self.sqs_client.delete_message(
                QueueUrl=self.import_queue_url,
                ReceiptHandle=receipt_handle,
            )
        except ClientError as e:
            logger.error(f"Failed to delete SQS message: {e}")

    def send_to_dlq(self, envelope: Dict[str, Any], error_reason: str):
        """
        Route poisoned or max-retried message to Dead-Letter Queue.
        """
        payload = json.dumps({"envelope": envelope, "error_reason": error_reason})

        if self.use_mock or not self.sqs_client:
            self._local_dlq.put(payload)
            logger.warning(f"Routed message to local DLQ: {envelope.get('import_id')}")
            return

        try:
            self.sqs_client.send_message(
                QueueUrl=self.dlq_url,
                MessageBody=payload,
            )
        except ClientError as e:
            logger.error(f"Failed to send message to DLQ: {e}")


queue_service = QueueService()

