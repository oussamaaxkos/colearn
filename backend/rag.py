import os
from fastembed import TextEmbedding
from neo4j import GraphDatabase
from pypdf import PdfReader

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

def read_pdf_chunks(file, size=400, overlap=50):
    text = "\n".join(p.extract_text() or "" for p in PdfReader(file).pages).strip()
    return [text[i:i + size] for i in range(0, len(text), size - overlap)]

def index_chunks(course_id, chunks):
    model = TextEmbedding(MODEL, cache_dir="/models")  # downloads the first time
    rows = [{"text": t, "embedding": v.tolist()}
            for t, v in zip(chunks, model.embed(chunks))]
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
            WITH course
            OPTIONAL MATCH (course)-[:HAS_CHUNK]->(old:Chunk)
            DETACH DELETE old
            WITH DISTINCT course
            UNWIND $rows AS row
            CREATE (course)-[:HAS_CHUNK]->(:Chunk {
                courseId: $course_id, text: row.text, embedding: row.embedding})
        """, course_id=course_id, rows=rows)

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