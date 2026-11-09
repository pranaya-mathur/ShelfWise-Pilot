#!/usr/bin/env bash
# Runs once when LocalStack is ready (mounted into /etc/localstack/init/ready.d/).
set -euo pipefail

echo "Initializing LocalStack S3 bucket + SQS queues for ShelfWise..."

awslocal s3 mb "s3://${S3_BUCKET_NAME:-catalog-intelligence-storage}" 2>/dev/null || true

awslocal sqs create-queue --queue-name catalog-import-queue >/dev/null
awslocal sqs create-queue --queue-name catalog-dead-letter-queue >/dev/null

echo "LocalStack init complete."
awslocal s3 ls
awslocal sqs list-queues
