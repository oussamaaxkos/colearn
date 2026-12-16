import json
import socket
import zipfile
from io import BytesIO
from urllib.error import URLError
from urllib.request import Request

import mineru
import pytest


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.content


class FakeUploadResponse:
    def raise_for_status(self):
        return None


def _result_archive():
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(
            "result.json",
            json.dumps({"pdf_info": [{"preproc_blocks": []}]}),
        )
        archive.writestr("images/page-1.png", b"image")
    return output.getvalue()


def test_parse_pdf_uploads_polls_and_returns_legacy_json_and_images(monkeypatch):
    archive = _result_archive()
    api_requests = []
    data_id = []
    upload = {}

    def fake_urlopen(request, timeout):
        api_requests.append((request, timeout))
        if request.full_url.endswith("/file-urls/batch"):
            data_id.append(json.loads(request.data)["files"][0]["data_id"])
            return FakeResponse(
                b'{"code":0,"data":{"batch_id":"batch-1","file_urls":["https://upload.test/pdf"]}}'
            )
        if request.full_url.endswith("/extract-results/batch/batch-1"):
            return FakeResponse(
                json.dumps(
                    {
                        "code": 0,
                        "data": {
                            "extract_result": [
                                {
                                    "data_id": data_id[0],
                                    "state": "done",
                                    "full_zip_url": "https://download.test/result.zip",
                                }
                            ]
                        },
                    }
                ).encode()
            )
        if request.full_url == "https://download.test/result.zip":
            return FakeResponse(archive)
        pytest.fail(f"Unexpected MinerU request: {request.full_url}")

    def fake_put(url, data, timeout):
        upload.update({"url": url, "content": data.read(), "timeout": timeout})
        return FakeUploadResponse()

    monkeypatch.setenv("MINERU_API", "test-token")
    monkeypatch.setattr(mineru, "urlopen", fake_urlopen)
    monkeypatch.setattr(mineru.requests, "put", fake_put)
    monkeypatch.setattr(mineru, "POLL_INTERVAL_SECONDS", 0)

    result, images = mineru.parse_pdf(BytesIO(b"%PDF-1.7"), r"C:\uploads\course.pdf")

    assert result == {"pdf_info": [{"preproc_blocks": []}]}
    assert images == {"images/page-1.png": b"image"}
    assert api_requests[0][0].get_header("Authorization") == "Bearer test-token"
    assert upload == {
        "url": "https://upload.test/pdf",
        "content": b"%PDF-1.7",
        "timeout": 180,
    }


def test_pdf_upload_reports_network_error_without_signed_url(monkeypatch, caplog):
    def fail_upload(*args, **kwargs):
        raise mineru.requests.ConnectionError(
            "Broken pipe for https://upload.test/file?signature=do-not-log"
        )

    monkeypatch.setattr(mineru.requests, "put", fail_upload)

    with pytest.raises(mineru.MineruError, match="during PDF upload") as error:
        mineru._upload_pdf(
            "https://upload.test/file?signature=do-not-log",
            BytesIO(b"%PDF-1.7"),
        )

    assert "do-not-log" not in str(error.value)
    assert "do-not-log" not in caplog.text


def test_parse_pdf_requires_api_token(monkeypatch):
    monkeypatch.delenv("MINERU_API", raising=False)

    with pytest.raises(mineru.MineruError, match="MINERU_API"):
        mineru.parse_pdf(BytesIO(b"%PDF-1.7"), "course.pdf")


def test_network_error_identifies_stage_without_exposing_signed_url(monkeypatch, caplog):
    signed_url = "https://upload.test/file?signature=do-not-log"

    def fail_request(*args, **kwargs):
        raise URLError(socket.timeout("timed out"))

    monkeypatch.setattr(mineru, "urlopen", fail_request)

    with pytest.raises(mineru.MineruError, match="PDF upload \\(TimeoutError\\)") as error:
        mineru._read_url(
            Request(signed_url),
            timeout=1,
            operation="PDF upload",
        )

    assert "do-not-log" not in str(error.value)
    assert "do-not-log" not in caplog.text


def test_archive_rejects_missing_legacy_pdf_info():
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("result.json", '{"pages":[]}')

    with pytest.raises(mineru.MineruError, match="pdf_info/preproc_blocks"):
        mineru._archive_contents(output.getvalue())
