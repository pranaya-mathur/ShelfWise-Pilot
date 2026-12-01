#!/usr/bin/env bash
# Runs once when LocalStack is ready (mounted into /etc/localstack/init/ready.d/).
set -euo pipefail

echo "Initializing LocalStack S3 bucket + SQS queues for ShelfWise..."

awslocal s3 mb "s3://${S3_BUCKET_NAME:-catalog-intelligence-storage}" 2>/dev/null || true

# Dead-letter queue first so the import queue can attach a redrive policy (SW-012)
DLQ_URL=$(awslocal sqs create-queue --queue-name catalog-dead-letter-queue --query 'QueueUrl' --output text)
DLQ_ARN=$(awslocal sqs get-queue-attributes --queue-url "$DLQ_URL" --attribute-names QueueArn --query 'Attributes.QueueArn' --output text)

IMPORT_URL=$(awslocal sqs create-queue --queue-name catalog-import-queue --query 'QueueUrl' --output text)

awslocal sqs set-queue-attributes --queue-url "$IMPORT_URL" --attributes "{
  \"VisibilityTimeout\": \"300\",
  \"RedrivePolicy\": \"{\\\"deadLetterTargetArn\\\":\\\"${DLQ_ARN}\\\",\\\"maxReceiveCount\\\":\\\"3\\\"}\"
}"

echo "LocalStack init complete (import queue redrive → DLQ maxReceiveCount=3)."
awslocal s3 ls
awslocal sqs list-queues
