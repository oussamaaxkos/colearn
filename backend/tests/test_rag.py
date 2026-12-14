import pytest

import rag


class FakeVector:
    def tolist(self):
        return [0.0] * 384


class FakeEmbeddingModel:
    def embed(self, chunks):
        return (FakeVector() for _ in chunks)


class FakeDriver:
    def __init__(self, records=None):
        self.queries = []
        self.records = records or []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute_query(self, query, **parameters):
        self.queries.append((query, parameters))
        return self.records, None, None


def test_index_chunks_replaces_existing_chunks_in_one_query(monkeypatch):
    driver = FakeDriver()
    monkeypatch.setenv("NEO4J_PASSWORD", "test")
    monkeypatch.setattr(rag, "TextEmbedding", lambda *args, **kwargs: FakeEmbeddingModel())
    monkeypatch.setattr(rag.GraphDatabase, "driver", lambda *args, **kwargs: driver)

    rag.index_chunks(7, ["replacement chunk"], "courses/7/new.pdf")

    replacement_query, parameters = driver.queries[1]
    assert "course.pdfObjectKey = coalesce($pdf_object_key, course.pdfObjectKey)" in replacement_query
    assert "DETACH DELETE old" in replacement_query
    assert "CREATE (course)-[:HAS_CHUNK]->(:Chunk" in replacement_query
    assert parameters["course_id"] == 7
    assert parameters["pdf_object_key"] == "courses/7/new.pdf"
    assert parameters["rows"][0]["text"] == "replacement chunk"


def test_index_chunks_rejects_empty_input_before_connecting(monkeypatch):
    def fail_if_connected(*args, **kwargs):
        pytest.fail("Neo4j should not be contacted for empty input")

    monkeypatch.setattr(rag.GraphDatabase, "driver", fail_if_connected)

    with pytest.raises(ValueError, match="empty list"):
        rag.index_chunks(7, [])


def test_index_chunks_rejects_incomplete_embeddings_before_replacing(monkeypatch):
    class IncompleteEmbeddingModel:
        def embed(self, chunks):
            return iter(())

    def fail_if_connected(*args, **kwargs):
        pytest.fail("Neo4j should not be contacted for incomplete embeddings")

    monkeypatch.setattr(
        rag,
        "TextEmbedding",
        lambda *args, **kwargs: IncompleteEmbeddingModel(),
    )
    monkeypatch.setattr(rag.GraphDatabase, "driver", fail_if_connected)

    with pytest.raises(RuntimeError, match="unexpected number"):
        rag.index_chunks(7, ["chunk"])


def test_get_course_pdf_object_key_reads_the_course_property(monkeypatch):
    driver = FakeDriver([{"object_key": "courses/7/course.pdf"}])
    monkeypatch.setenv("NEO4J_PASSWORD", "test")
    monkeypatch.setattr(rag.GraphDatabase, "driver", lambda *args, **kwargs: driver)

    assert rag.get_course_pdf_object_key(7) == "courses/7/course.pdf"
    assert driver.queries[0][1] == {"course_id": 7}
