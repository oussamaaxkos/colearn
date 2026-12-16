import io
import json
import logging
import os
import time
import zipfile
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import requests


API_BASE_URL = "https://mineru.net/api/v4"
POLL_INTERVAL_SECONDS = 2
POLL_TIMEOUT_SECONDS = 900
IMAGE_EXTENSIONS = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".svg", ".webp"}
logger = logging.getLogger(__name__)


class MineruError(RuntimeError):
    pass


def _read_url(request, timeout, operation):
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as error:
        raise MineruError(
            f"MinerU {operation} failed with HTTP {error.code}"
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        reason = error.reason if isinstance(error, URLError) else error
        reason_type = type(reason).__name__
        logger.warning(
            "MinerU %s failed (%s): %s",
            operation,
            reason_type,
            str(reason)[:200],
        )
        raise MineruError(
            f"Could not communicate with MinerU during {operation} ({reason_type})"
        ) from error


def _api_json(method, url, token, body=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    response = _read_url(request, timeout=60, operation="API request")
    try:
        payload = json.loads(response)
    except json.JSONDecodeError as error:
        raise MineruError("MinerU returned an invalid JSON response") from error
    if not isinstance(payload, dict) or payload.get("code") != 0:
        message = payload.get("msg", "Unknown MinerU error") if isinstance(payload, dict) else ""
        raise MineruError(f"MinerU rejected the parsing request: {message}")
    return payload.get("data")


def _upload_pdf(upload_url, file):
    file.seek(0)
    try:
        response = requests.put(upload_url, data=file, timeout=180)
        response.raise_for_status()
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else "unknown"
        raise MineruError(f"MinerU PDF upload failed with HTTP {status}") from error
    except (requests.RequestException, OSError, TimeoutError) as error:
        logger.warning(
            "MinerU PDF upload failed (%s)",
            type(error).__name__,
        )
        raise MineruError(
            f"Could not communicate with MinerU during PDF upload ({type(error).__name__})"
        ) from error


def _safe_filename(filename):
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or "/" in name or name in {".", ".."}:
        raise MineruError("A valid PDF filename is required for MinerU")
    return name


def _poll_result(batch_id, data_id, filename, token):
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        data = _api_json(
            "GET",
            f"{API_BASE_URL}/extract-results/batch/{batch_id}",
            token,
        )
        results = data.get("extract_result") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise MineruError("MinerU returned no batch results")
        result = next(
            (
                item
                for item in results
                if isinstance(item, dict)
                and (item.get("data_id") == data_id or item.get("file_name") == filename)
            ),
            None,
        )
        if result is None:
            raise MineruError("MinerU did not return a result for the uploaded PDF")
        state = result.get("state")
        if state == "done":
            archive_url = result.get("full_zip_url")
            if not isinstance(archive_url, str) or not archive_url:
                raise MineruError("MinerU completed without providing a result archive")
            return archive_url
        if state == "failed":
            detail = result.get("err_msg") or "MinerU could not parse the PDF"
            raise MineruError(detail)
        if state not in {"waiting-file", "pending", "running", "converting"}:
            raise MineruError(f"MinerU returned an unexpected task state: {state}")
        time.sleep(POLL_INTERVAL_SECONDS)
    raise MineruError("MinerU parsing timed out")


def _archive_contents(archive_bytes):
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as error:
        raise MineruError("MinerU returned an invalid result archive") from error

    parsed_json = []
    images = {}
    with archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            path = PurePosixPath(member.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts:
                raise MineruError("MinerU returned an unsafe archive path")
            if path.suffix.casefold() in IMAGE_EXTENSIONS:
                images[path.as_posix()] = archive.read(member)
            if path.suffix.casefold() == ".json":
                try:
                    value = json.loads(archive.read(member))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if (
                    isinstance(value, dict)
                    and isinstance(value.get("pdf_info"), list)
                    and value["pdf_info"]
                    and all(
                        isinstance(page, dict)
                        and isinstance(page.get("preproc_blocks"), list)
                        for page in value["pdf_info"]
                    )
                ):
                    blocks = sum(
                        len(page.get("preproc_blocks") or [])
                        for page in value["pdf_info"]
                        if isinstance(page, dict)
                    )
                    parsed_json.append((blocks, value))
    if not parsed_json:
        raise MineruError(
            "MinerU archive did not contain a JSON document with pdf_info/preproc_blocks"
        )
    parsed_json.sort(key=lambda item: item[0], reverse=True)
    return parsed_json[0][1], images


def parse_pdf(file, filename):
    token = os.getenv("MINERU_API", "").strip()
    if not token:
        raise MineruError("MINERU_API is not configured")
    filename = _safe_filename(filename)
    file.seek(0, 2)
    file_size = file.tell()
    if file_size <= 0:
        raise MineruError("The uploaded PDF is empty")

    data_id = uuid4().hex
    submission = _api_json(
        "POST",
        f"{API_BASE_URL}/file-urls/batch",
        token,
        {
            "files": [
                {
                    "name": filename,
                    "data_id": data_id,
                    "is_ocr": True,
                }
            ],
            "model_version": "vlm",
            "enable_formula": True,
            "enable_table": True,
            "language": os.getenv("MINERU_LANGUAGE", "en").strip() or "en",
        },
    )
    if not isinstance(submission, dict):
        raise MineruError("MinerU returned an invalid upload response")
    batch_id = submission.get("batch_id")
    upload_urls = submission.get("file_urls")
    if (
        not isinstance(batch_id, str)
        or not isinstance(upload_urls, list)
        or not upload_urls
        or not isinstance(upload_urls[0], str)
    ):
        raise MineruError("MinerU did not provide an upload URL")

    _upload_pdf(upload_urls[0], file)
    archive_url = _poll_result(batch_id, data_id, filename, token)
    archive_request = Request(archive_url, method="GET")
    archive_bytes = _read_url(
        archive_request,
        timeout=180,
        operation="result archive download",
    )
    return _archive_contents(archive_bytes)
