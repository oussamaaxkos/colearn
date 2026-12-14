from io import BytesIO

import pdf_storage


class FakeMinio:
    def __init__(self):
        self.buckets = []
        self.objects = {}

    def bucket_exists(self, bucket):
        return bucket in self.buckets

    def make_bucket(self, bucket):
        self.buckets.append(bucket)

    def put_object(self, bucket, object_name, data, length, content_type):
        self.objects[(bucket, object_name)] = {
            "data": data.read(length),
            "content_type": content_type,
        }

    def get_object(self, bucket, object_name):
        return BytesIO(self.objects[(bucket, object_name)]["data"])

    def remove_object(self, bucket, object_name):
        self.objects.pop((bucket, object_name), None)


def configure_storage(monkeypatch, client):
    monkeypatch.setenv("MINIO_ENDPOINT", "minio:9000")
    monkeypatch.setenv("MINIO_ACCESS_KEY", "local-test-user")
    monkeypatch.setenv("MINIO_SECRET_KEY", "local-test-password")
    monkeypatch.setenv("MINIO_BUCKET", "test-pdfs")
    monkeypatch.setattr(pdf_storage, "Minio", lambda *args, **kwargs: client)


def test_store_course_pdf_creates_private_bucket_and_saves_pdf(monkeypatch):
    client = FakeMinio()
    configure_storage(monkeypatch, client)
    source = BytesIO(b"%PDF-1.7 test")

    object_key = pdf_storage.store_course_pdf(23, source, len(source.getvalue()))

    assert object_key.startswith("courses/23/")
    assert object_key.endswith(".pdf")
    assert client.buckets == ["test-pdfs"]
    assert client.objects[("test-pdfs", object_key)] == {
        "data": b"%PDF-1.7 test",
        "content_type": "application/pdf",
    }


def test_get_and_delete_course_pdf_use_the_configured_bucket(monkeypatch):
    client = FakeMinio()
    configure_storage(monkeypatch, client)
    object_key = "courses/23/existing.pdf"
    client.objects[("test-pdfs", object_key)] = {"data": b"pdf", "content_type": "application/pdf"}

    assert pdf_storage.get_course_pdf(object_key).read() == b"pdf"
    pdf_storage.delete_course_pdf(object_key)

    assert ("test-pdfs", object_key) not in client.objects
