import io
import logging
import os
import shutil
from pathlib import Path
from typing import BinaryIO, Optional
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from app.core.config import settings

logger = logging.getLogger("storage")

LOCAL_STORAGE_DIR = Path("/tmp/shelfwise_storage")
LOCAL_STORAGE_DIR.mkdir(parents=True, exist_ok=True)


class StorageService:
    """
    Production-grade S3 storage abstraction supporting AWS S3, LocalStack,
    and local filesystem fallback for offline development.
    """
    def __init__(self):
        self.bucket_name = settings.S3_BUCKET_NAME
        self.region = settings.AWS_REGION
        self.use_mock = not bool(settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY)

        if not self.use_mock:
            self.s3_client = boto3.client(
                "s3",
                region_name=self.region,
                aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
                aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                endpoint_url=settings.AWS_ENDPOINT_URL,
                config=Config(signature_version="s3v4"),
            )
        else:
            self.s3_client = None
            logger.info("StorageService running in Local Filesystem mode (/tmp/shelfwise_storage)")

    def generate_presigned_upload_url(
        self,
        object_key: str,
        content_type: str,
        expires_in: int = 900,
    ) -> str:
        """
        Generate a presigned S3 PUT URL (15 minutes expiration per Blueprint Section 10).
        """
        if self.use_mock or not self.s3_client:
            # Return local ingestion endpoint URL for offline development
            return f"http://127.0.0.1:8000{settings.API_V1_STR}/catalogs/imports/local-upload?key={object_key}"

        try:
            url = self.s3_client.generate_presigned_url(
                ClientMethod="put_object",
                Params={
                    "Bucket": self.bucket_name,
                    "Key": object_key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
            return url
        except ClientError as e:
            logger.error(f"Failed to generate presigned upload URL: {e}")
            raise

    def upload_fileobj(
        self,
        file_obj: BinaryIO,
        object_key: str,
        content_type: str = "text/csv",
    ) -> str:
        """
        Pipes a streaming file object directly to S3 or local storage.
        """
        # Buffer content bytes safely to support multi-try and local fallback
        if hasattr(file_obj, "read"):
            try:
                content_bytes = file_obj.read()
            except Exception:
                content_bytes = b""
        elif isinstance(file_obj, bytes):
            content_bytes = file_obj
        else:
            content_bytes = b""

        if not self.use_mock and self.s3_client:
            try:
                import io
                self.s3_client.upload_fileobj(
                    io.BytesIO(content_bytes),
                    self.bucket_name,
                    object_key,
                    ExtraArgs={"ContentType": content_type},
                )
                return f"s3://{self.bucket_name}/{object_key}"
            except Exception as e:
                logger.warning(f"S3 upload failed ({e}). Gracefully falling back to local storage.")
                self.use_mock = True

        # Local storage fallback
        dest_path = LOCAL_STORAGE_DIR / object_key
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(content_bytes)
        return str(dest_path)

    def get_object_stream(self, object_key: str) -> BinaryIO:
        """
        Returns a streaming readable binary file object from S3 or local storage.
        Memory-bounded streaming: caller reads iteratively without loading entire file into RAM.
        """
        if self.use_mock or not self.s3_client:
            local_path = LOCAL_STORAGE_DIR / object_key
            if not local_path.exists():
                raise FileNotFoundError(f"Storage object '{object_key}' not found locally")
            return open(local_path, "rb")

        try:
            response = self.s3_client.get_object(Bucket=self.bucket_name, Key=object_key)
            return response["Body"]
        except ClientError as e:
            logger.error(f"Failed to fetch S3 object stream for '{object_key}': {e}")
            raise


storage_service = StorageService()

