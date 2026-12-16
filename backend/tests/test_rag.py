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


def test_bm25_selects_the_course_with_the_best_matching_chunk():
    documents = [
        (7, "Python print sep controls the separator between printed values"),
        (7, "Python functions and basic output"),
        (8, "Database tables store rows and columns"),
        (8, "SQL queries select rows from database tables"),
    ]

    assert rag._rank_course_documents("print sep separator", documents) == 7


def test_bm25_returns_no_course_when_query_terms_do_not_match():
    documents = [
        (7, "Python print sep controls output"),
        (8, "SQL database tables store data"),
    ]

    assert rag._rank_course_documents("quantum astrophysics", documents) is None


def test_bm25_returns_ranked_candidates_with_matching_evidence(monkeypatch):
    driver = FakeDriver([
        {"course_id": 7, "text": "Python print sep controls printed output"},
        {"course_id": 7, "text": "The separator joins printed values"},
        {"course_id": 8, "text": "Database tables store rows and columns"},
    ])
    monkeypatch.setenv("NEO4J_PASSWORD", "test")
    monkeypatch.setattr(rag.GraphDatabase, "driver", lambda *args, **kwargs: driver)

    candidates = rag.rank_course_candidates([7, 8, 7], "print sep separator", limit=2)

    assert [candidate["course_id"] for candidate in candidates] == [7]
    assert candidates[0]["bm25_score"] > 0
    assert "print" in candidates[0]["evidence"].lower()
    assert driver.queries[0][1] == {"course_ids": [7, 8]}


def test_select_course_bm25_limits_neo4j_search_to_eligible_courses(monkeypatch):
    driver = FakeDriver([
        {"course_id": 7, "text": "Python print sep output"},
        {"course_id": 8, "text": "SQL database table"},
    ])
    monkeypatch.setenv("NEO4J_PASSWORD", "test")
    monkeypatch.setattr(rag.GraphDatabase, "driver", lambda *args, **kwargs: driver)

    selected = rag.select_course_bm25([7, 8, 7], "print sep")

    assert selected == 7
    query, parameters = driver.queries[0]
    assert "WHERE chunk.courseId IN $course_ids" in query
    assert parameters == {"course_ids": [7, 8]}
