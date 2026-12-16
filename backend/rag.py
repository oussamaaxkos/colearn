import os
import re
from collections import Counter, defaultdict
from math import log

from fastembed import TextEmbedding
from neo4j import GraphDatabase
from pypdf import PdfReader

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

def read_pdf_chunks(file, size=400, overlap=50):
    text = "\n".join(p.extract_text() or "" for p in PdfReader(file).pages).strip()
    return [text[i:i + size] for i in range(0, len(text), size - overlap)]

def index_chunks(course_id, chunks, pdf_object_key=None):
    if not chunks:
        raise ValueError("Cannot index an empty list of PDF chunks")

    model = TextEmbedding(MODEL, cache_dir="/models")  # downloads the first time
    embeddings = list(model.embed(chunks))
    if len(embeddings) != len(chunks):
        raise RuntimeError("Embedding model returned an unexpected number of vectors")
    rows = [{"text": text, "embedding": vector.tolist()}
            for text, vector in zip(chunks, embeddings)]
    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        driver.execute_query("""
            CREATE VECTOR INDEX chunk_embedding IF NOT EXISTS
            FOR (c:Chunk) ON (c.embedding)
            OPTIONS {indexConfig: {`vector.dimensions`: 384,
                                   `vector.similarity_function`: 'cosine'}}
        """)
        driver.execute_query("""
            MERGE (course:Course {id: $course_id})
            SET course.pdfObjectKey = coalesce($pdf_object_key, course.pdfObjectKey)
            WITH course
            OPTIONAL MATCH (old:Chunk {courseId: $course_id})
            DETACH DELETE old
            WITH DISTINCT course
            UNWIND $rows AS row
            CREATE (course)-[:HAS_CHUNK]->(:Chunk {
                courseId: $course_id, text: row.text, embedding: row.embedding})
        """, course_id=course_id, rows=rows, pdf_object_key=pdf_object_key)


def get_course_pdf_object_key(course_id):
    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        records, _, _ = driver.execute_query(
            "MATCH (course:Course {id: $course_id}) "
            "RETURN course.pdfObjectKey AS object_key",
            course_id=course_id,
        )
    return records[0]["object_key"] if records else None


def delete_course_index(course_id):
    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        driver.execute_query("""
            OPTIONAL MATCH (old:Chunk {courseId: $course_id})
            DETACH DELETE old
            WITH DISTINCT $course_id AS course_id
            OPTIONAL MATCH (course:Course {id: course_id})
            DETACH DELETE course
        """, course_id=course_id)


def search_chunks(course_id, question, k=4):
    model = TextEmbedding(MODEL, cache_dir="/models")
    vector = next(iter(model.embed([question]))).tolist()
    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        records, _, _ = driver.execute_query("""
            MATCH (:Course {id: $course_id})-[:HAS_CHUNK]->(c:Chunk)
            RETURN c.text AS text
            ORDER BY vector.similarity.cosine(c.embedding, $vector) DESC
            LIMIT $k
        """, course_id=course_id, vector=vector, k=k)
    return [r["text"] for r in records]


def _tokens(text):
    return re.findall(r"\w+", text.casefold(), flags=re.UNICODE)


def _rank_course_candidates(query, documents, limit=None):
    query_terms = set(_tokens(query))
    course_texts = defaultdict(list)
    course_chunks = defaultdict(list)
    for course_id, text in documents:
        if text:
            course_texts[course_id].append(text)
            course_chunks[course_id].append(text)
    tokenized_documents = []
    for course_id, texts in course_texts.items():
        tokens = _tokens(" ".join(texts))
        if tokens:
            tokenized_documents.append((course_id, tokens))
    if not query_terms or not tokenized_documents:
        return []

    document_count = len(tokenized_documents)
    average_length = sum(len(tokens) for _, tokens in tokenized_documents) / document_count
    document_frequencies = Counter(
        term
        for _, tokens in tokenized_documents
        for term in set(tokens)
    )
    course_scores = {}
    course_evidence = {}
    k1 = 1.5
    b = 0.75

    for course_id, tokens in tokenized_documents:
        frequencies = Counter(tokens)
        score = 0.0
        for term in query_terms:
            frequency = frequencies[term]
            if not frequency:
                continue
            frequency_in_documents = document_frequencies[term]
            inverse_document_frequency = log(
                1 + (document_count - frequency_in_documents + 0.5)
                / (frequency_in_documents + 0.5)
            )
            length_normalization = 1 - b + b * len(tokens) / average_length
            score += (
                inverse_document_frequency
                * frequency
                * (k1 + 1)
                / (frequency + k1 * length_normalization)
            )
        if score > course_scores.get(course_id, 0.0):
            course_scores[course_id] = score
        best_evidence_score = 0.0
        for chunk in course_chunks[course_id]:
            chunk_tokens = _tokens(chunk)
            chunk_frequencies = Counter(chunk_tokens)
            evidence_score = 0.0
            for term in query_terms:
                frequency = chunk_frequencies[term]
                if not frequency:
                    continue
                frequency_in_documents = document_frequencies[term]
                inverse_document_frequency = log(
                    1 + (document_count - frequency_in_documents + 0.5)
                    / (frequency_in_documents + 0.5)
                )
                length_normalization = 1 - b + b * len(chunk_tokens) / average_length
                evidence_score += (
                    inverse_document_frequency
                    * frequency
                    * (k1 + 1)
                    / (frequency + k1 * length_normalization)
                )
            if evidence_score > best_evidence_score:
                best_evidence_score = evidence_score
                course_evidence[course_id] = chunk[:1200]

    ranked = [
        {
            "course_id": course_id,
            "bm25_score": score,
            "evidence": course_evidence[course_id],
        }
        for course_id, score in course_scores.items()
        if score > 0 and course_id in course_evidence
    ]
    ranked.sort(key=lambda candidate: (-candidate["bm25_score"], candidate["course_id"]))
    return ranked[:limit] if limit is not None else ranked


def _rank_course_documents(query, documents):
    ranked = _rank_course_candidates(query, documents, limit=1)
    return ranked[0]["course_id"] if ranked else None


def rank_course_candidates(course_ids, query, limit=5):
    eligible_course_ids = sorted(set(course_ids))
    if not eligible_course_ids or not _tokens(query):
        return []

    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        records, _, _ = driver.execute_query(
            "MATCH (chunk:Chunk) "
            "WHERE chunk.courseId IN $course_ids "
            "RETURN chunk.courseId AS course_id, chunk.text AS text",
            course_ids=eligible_course_ids,
        )
    documents = [(record["course_id"], record["text"]) for record in records]
    return _rank_course_candidates(query, documents, limit=limit)


def select_course_bm25(course_ids, query):
    ranked = rank_course_candidates(course_ids, query, limit=1)
    return ranked[0]["course_id"] if ranked else None