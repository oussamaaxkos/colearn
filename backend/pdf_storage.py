import os
from typing import BinaryIO
from uuid import uuid4

from minio import Minio
from minio.error import MinioException, S3Error
from urllib3.exceptions import HTTPError


class PdfStorageError(RuntimeError):
    pass


class PdfObjectNotFound(PdfStorageError):
    pass


def _client_and_bucket():
    endpoint = os.getenv("MINIO_ENDPOINT", "").strip()
    access_key = os.getenv("MINIO_ACCESS_KEY", "").strip()
    secret_key = os.getenv("MINIO_SECRET_KEY", "")
    bucket = os.getenv("MINIO_BUCKET", "colearn-pdfs").strip()
    if not endpoint or not access_key or not secret_key or not bucket:
        raise PdfStorageError("PDF storage is not configured")
    client = Minio(
        endpoint,
        access_key=access_key,
        secret_key=secret_key,
        secure=os.getenv("MINIO_SECURE", "false").strip().lower() == "true",
    )
    return client, bucket


def store_course_pdf(course_id: int, file: BinaryIO, length: int) -> str:
    client, bucket = _client_and_bucket()
    object_key = f"courses/{course_id}/{uuid4().hex}.pdf"
    try:
        if not client.bucket_exists(bucket):
            try:
                client.make_bucket(bucket)
            except S3Error as error:
                if error.code not in {"BucketAlreadyExists", "BucketAlreadyOwnedByYou"}:
                    raise
        file.seek(0)
        client.put_object(
            bucket,
            object_key,
            file,
            length,
            content_type="application/pdf",
        )
    except (MinioException, HTTPError, OSError) as error:
        raise PdfStorageError("Could not save the PDF to MinIO") from error
    return object_key


def get_course_pdf(object_key: str):
    client, bucket = _client_and_bucket()
    try:
        return client.get_object(bucket, object_key)
    except S3Error as error:
        if error.code in {"NoSuchKey", "NoSuchObject"}:
            raise PdfObjectNotFound("The stored PDF object was not found") from error
        raise PdfStorageError("Could not retrieve the PDF from MinIO") from error
    except (MinioException, HTTPError, OSError) as error:
        raise PdfStorageError("Could not retrieve the PDF from MinIO") from error


def delete_course_pdf(object_key: str):
    client, bucket = _client_and_bucket()
    try:
        client.remove_object(bucket, object_key)
    except S3Error as error:
        if error.code in {"NoSuchKey", "NoSuchObject"}:
            return
        raise PdfStorageError("Could not remove the PDF from MinIO") from error
    except (MinioException, HTTPError, OSError) as error:
        raise PdfStorageError("Could not remove the PDF from MinIO") from error
