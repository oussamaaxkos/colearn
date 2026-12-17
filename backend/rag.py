import json
import os
import re
from collections import Counter, defaultdict
from math import log
from pathlib import PurePosixPath

from fastembed import TextEmbedding
from neo4j import GraphDatabase

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def _image_paths(value):
    paths = []

    def visit(item):
        if isinstance(item, dict):
            image_path = item.get("image_path")
            candidates = image_path if isinstance(image_path, list) else [image_path]
            for candidate in candidates:
                if not isinstance(candidate, str):
                    continue
                path = PurePosixPath(candidate.replace("\\", "/"))
                if path.parts and not path.is_absolute() and ".." not in path.parts:
                    paths.append(path.as_posix())
            for key, child in item.items():
                if key != "image_path":
                    visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    return list(dict.fromkeys(paths))


def _image_captions(value):
    captions = {}

    def caption_text(block):
        fragments = []
        for line in block.get("lines", []):
            if not isinstance(line, dict):
                continue
            for span in line.get("spans", []):
                if isinstance(span, dict) and isinstance(span.get("content"), str):
                    fragments.append(span["content"])
        return " ".join(" ".join(fragments).split())

    def visit(item, inherited_caption=""):
        if isinstance(item, dict):
            caption = inherited_caption
            blocks = item.get("blocks")
            if isinstance(blocks, list):
                for block in blocks:
                    if isinstance(block, dict) and block.get("type") == "image_caption":
                        caption = caption_text(block) or caption
                        if caption:
                            break

            image_path = item.get("image_path")
            candidates = image_path if isinstance(image_path, list) else [image_path]
            for candidate in candidates:
                if not isinstance(candidate, str):
                    continue
                path = PurePosixPath(candidate.replace("\\", "/"))
                if path.parts and not path.is_absolute() and ".." not in path.parts and caption:
                    captions.setdefault(path.as_posix(), caption)

            for key, child in item.items():
                if key != "image_path":
                    visit(child, caption)
        elif isinstance(item, list):
            for child in item:
                visit(child, inherited_caption)

    visit(value)
    return captions


def _document_nodes(tree):
    rows = []

    def add_node(node, parent_id, relation, page_id, page_number):
        node_type = node["type"]
        metadata = node.get("metadata", {})
        row = {
            "id": node["id"],
            "parent_id": parent_id,
            "relation": relation,
            "properties": {
                "nodeType": node_type,
                "text": node.get("text", ""),
                "embedText": node.get("embed_text", ""),
                "prevText": node.get("prev_text", ""),
                "nextText": node.get("next_text", ""),
                "metadataJson": json.dumps(metadata, ensure_ascii=False),
                "pageId": page_id,
                "pageNumber": page_number,
                "imagePaths": _image_paths(metadata),
            },
            "embedding_text": node.get("embed_text", "").strip(),
        }
        rows.append(row)
        for child in node.get("children", []):
            child_relation = "HAS_CHILD" if node_type == "chart" else "CONTAINS"
            add_node(child, node["id"], child_relation, page_id, page_number)

    for page_number, page in enumerate(tree.get("children", []), start=1):
        add_node(page, "document", "HAS_PAGE", page["id"], page_number)
    return rows


def index_document_tree(course_id, tree, pdf_object_key, source_name):
    nodes = _document_nodes(tree)
    searchable_nodes = [node for node in nodes if node["embedding_text"]]
    if searchable_nodes:
        model = TextEmbedding(MODEL, cache_dir="/models")
        embeddings = list(model.embed([node["embedding_text"] for node in searchable_nodes]))
    else:
        embeddings = []
    if len(embeddings) != len(searchable_nodes):
        raise RuntimeError("Embedding model returned an unexpected number of vectors")
    for node, vector in zip(searchable_nodes, embeddings):
        node["properties"]["embedding"] = vector.tolist()

    auth = ("neo4j", os.environ["NEO4J_PASSWORD"])
    with GraphDatabase.driver("bolt://neo4j:7687", auth=auth) as driver:
        driver.execute_query("""
            CREATE VECTOR INDEX document_block_embedding IF NOT EXISTS
            FOR (b:DocumentBlock) ON (b.embedding)
            OPTIONS {indexConfig: {`vector.dimensions`: 384,
                                   `vector.similarity_function`: 'cosine'}}
        """)
        driver.execute_query("""
            MERGE (course:Course {id: $course_id})
            SET course.pdfObjectKey = $pdf_object_key
            WITH course
            OPTIONAL MATCH (old_document:Document {courseId: $course_id})
            DETACH DELETE old_document
            WITH DISTINCT course
            OPTIONAL MATCH (old_node:DocumentNode {courseId: $course_id})
            DETACH DELETE old_node
            WITH DISTINCT course
            OPTIONAL MATCH (old_chunk:Chunk {courseId: $course_id})
            DETACH DELETE old_chunk
            WITH DISTINCT course
            CREATE (document:Document {
                courseId: $course_id,
                sourceName: $source_name,
                treeJson: $tree_json
            })
            CREATE (course)-[:HAS_DOCUMENT]->(document)
            WITH document
            UNWIND $nodes AS row
            CREATE (node:DocumentNode {courseId: $course_id, nodeId: row.id})
            SET node += row.properties
            FOREACH (_ IN CASE
                WHEN row.properties.embedding IS NULL THEN [] ELSE [1] END |
                SET node:DocumentBlock)
            WITH document, row, node
            OPTIONAL MATCH (parent:DocumentNode {
                courseId: $course_id, nodeId: row.parent_id
            })
            FOREACH (_ IN CASE
                WHEN parent IS NOT NULL AND row.relation = 'HAS_CHILD' THEN [1]
                ELSE [] END |
                CREATE (parent)-[:HAS_CHILD]->(node))
            FOREACH (_ IN CASE
                WHEN parent IS NOT NULL AND row.relation = 'CONTAINS' THEN [1]
                ELSE [] END |
                CREATE (parent)-[:CONTAINS]->(node))
            FOREACH (_ IN CASE
                WHEN row.relation = 'HAS_PAGE' THEN [1]
                ELSE [] END |
                CREATE (document)-[:HAS_PAGE]->(node))
            RETURN count(node) AS node_count
        """,
            course_id=course_id,
            pdf_object_key=pdf_object_key,
            source_name=source_name,
            tree_json=json.dumps(tree, ensure_ascii=False),
            nodes=nodes,
        )
    return len(searchable_nodes)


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
            OPTIONAL MATCH (old_document:Document {courseId: $course_id})
            DETACH DELETE old_document
            WITH DISTINCT $course_id AS course_id
            OPTIONAL MATCH (old_node:DocumentNode {courseId: course_id})
            DETACH DELETE old_node
            WITH DISTINCT course_id
            OPTIONAL MATCH (old_chunk:Chunk {courseId: course_id})
            DETACH DELETE old_chunk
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
            MATCH (c:DocumentBlock {courseId: $course_id})
            WITH c, vector.similarity.cosine(c.embedding, $vector) AS score
            ORDER BY score DESC
            LIMIT $k
            OPTIONAL MATCH (page:DocumentNode {courseId: $course_id})
            WHERE page.nodeId = coalesce(c.pageId, split(c.nodeId, '_')[0])
            RETURN c.nodeId AS node_id, c.text AS source_text,
                   c.embedText AS text, c.pageNumber AS page_number,
                   c.imagePaths AS chunk_images,
                   c.metadataJson AS chunk_metadata,
                   page.nodeId AS page_id, page.imagePaths AS page_images,
                   page.metadataJson AS page_metadata,
                   score
            ORDER BY score DESC
        """, course_id=course_id, vector=vector, k=k)

    chunks = []
    for record in records:
        page_number = record.get("page_number")
        page_id = record.get("page_id") or record.get("node_id", "")
        if type(page_number) is not int:
            match = re.match(r"^p(\d+)(?:_|$)", str(page_id))
            page_number = int(match.group(1)) + 1 if match else None
        image_paths = list(record.get("chunk_images") or [])
        if not image_paths and record.get("chunk_metadata"):
            image_paths.extend(_image_paths(json.loads(record["chunk_metadata"])))
        page_images = list(record.get("page_images") or [])
        chunk_metadata = record.get("chunk_metadata")
        page_metadata = record.get("page_metadata")
        image_captions = {}
        if chunk_metadata:
            image_captions.update(_image_captions(json.loads(chunk_metadata)))
        if page_metadata:
            image_captions.update(_image_captions(json.loads(page_metadata)))
        if not page_images and page_metadata:
            page_images.extend(_image_paths(json.loads(page_metadata)))
        images = list(dict.fromkeys(image_paths + page_images))[:4]
        chunks.append({
            "text": record["text"],
            "source_text": record["source_text"],
            "page_number": page_number,
            "images": images,
            "image_captions": {
                path: image_captions[path]
                for path in images
                if path in image_captions
            },
        })
    return chunks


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
            "MATCH (block:DocumentBlock) "
            "WHERE block.courseId IN $course_ids "
            "RETURN block.courseId AS course_id, block.embedText AS text",
            course_ids=eligible_course_ids,
        )
    documents = [(record["course_id"], record["text"]) for record in records]
    return _rank_course_candidates(query, documents, limit=limit)


def select_course_bm25(course_ids, query):
    ranked = rank_course_candidates(course_ids, query, limit=1)
    return ranked[0]["course_id"] if ranked else None