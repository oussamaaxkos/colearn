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

    def list_objects(self, bucket, prefix, recursive):
        assert recursive
        return [
            type("StoredObject", (), {"object_name": object_name})
            for stored_bucket, object_name in self.objects
            if stored_bucket == bucket and object_name.startswith(prefix)
        ]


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


def test_store_and_delete_course_pdf_assets_under_one_prefix(monkeypatch):
    client = FakeMinio()
    configure_storage(monkeypatch, client)
    pdf_key = pdf_storage.store_course_pdf(23, BytesIO(b"pdf"), 3)

    assets = pdf_storage.store_course_assets(
        pdf_key,
        {"images/page-1.png": b"image"},
    )
    image_key = assets["images/page-1.png"]
    assert image_key == pdf_key.rsplit("/", 1)[0] + "/images/page-1.png"
    assert client.objects[("test-pdfs", image_key)] == {
        "data": b"image",
        "content_type": "image/png",
    }

    pdf_storage.delete_course_pdf(pdf_key)

    assert not any(key.startswith(pdf_key.rsplit("/", 1)[0] + "/") for _, key in client.objects)


def test_get_course_pdf_asset_resolves_mineru_image_basename(monkeypatch):
    image = BytesIO(b"image")
    requested_keys = []

    def get_object(key):
        requested_keys.append(key)
        if key.endswith("/images/figure.jpg"):
            return image
        raise pdf_storage.PdfObjectNotFound("missing")

    monkeypatch.setattr(pdf_storage, "get_course_pdf", get_object)

    result = pdf_storage.get_course_pdf_asset(
        "courses/23/document/source.pdf",
        "figure.jpg",
    )

    assert result is image
    assert requested_keys == [
        "courses/23/document/figure.jpg",
        "courses/23/document/images/figure.jpg",
    ]
