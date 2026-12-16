import argparse
import copy
import json
import re
import sys
from pathlib import Path


class TreeValidationError(ValueError):
    pass


def _index_sort_key(block, position):
    index = block.get("index")
    if isinstance(index, (int, float)) and not isinstance(index, bool):
        return 0, index, position
    if isinstance(index, str):
        try:
            return 0, float(index), position
        except ValueError:
            return 1, index.casefold(), position
    return 2, position, position


def _ordered_blocks(blocks):
    if not isinstance(blocks, list) or any(not isinstance(block, dict) for block in blocks):
        raise ValueError("MinerU blocks must be a list of block objects")
    return sorted(
        enumerate(blocks),
        key=lambda item: _index_sort_key(item[1], item[0]),
    )


def _block_id(page_index, block, position, used_ids):
    index = block.get("index")
    if isinstance(index, (str, int, float)) and not isinstance(index, bool):
        suffix = str(index)
    else:
        suffix = str(position)
    base = f"p{page_index}_b{suffix}"
    identifier = base
    if identifier in used_ids:
        identifier = f"{base}_o{position}"
        duplicate = 1
        while identifier in used_ids:
            identifier = f"{base}_o{position}_{duplicate}"
            duplicate += 1
    used_ids.add(identifier)
    return identifier


def _span_text(block):
    parts = []
    lines = block.get("lines") or []
    if not isinstance(lines, list):
        raise ValueError("MinerU block lines must be a list")
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError("MinerU block lines must contain objects")
        spans = line.get("spans") or []
        if not isinstance(spans, list):
            raise ValueError("MinerU line spans must be a list")
        for span in spans:
            if not isinstance(span, dict):
                raise ValueError("MinerU line spans must contain objects")
            content = span.get("content")
            if isinstance(content, str) and content:
                parts.append(content)
    return " ".join(parts)


def _block_text(block):
    children = block.get("blocks")
    if children is not None and not isinstance(children, list):
        raise ValueError("MinerU child blocks must be a list")
    if isinstance(children, list) and children:
        return " ".join(
            text
            for _, child in _ordered_blocks(children)
            if (text := _block_text(child))
        )
    return _span_text(block)


def _text_level(block):
    value = block.get("text_level", block.get("level", 1))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    return 1


def _make_block_node(block, identifier):
    children = []
    source_children = block.get("blocks")
    if isinstance(source_children, list):
        for child_position, (_, child) in enumerate(_ordered_blocks(source_children)):
            children.append(
                _make_block_node(
                    child,
                    f"{identifier}_c{child_position}",
                )
            )

    text = _block_text(block)
    return {
        "id": identifier,
        "type": block.get("type", "unknown"),
        "text": text,
        "prev_text": "",
        "next_text": "",
        "embed_text": text,
        "metadata": copy.deepcopy(block),
        "children": children,
    }


def build_tree(input_data):
    pages = input_data.get("pdf_info")
    if not isinstance(pages, list) or not pages:
        raise ValueError("MinerU input must contain a non-empty pdf_info page list")

    tree = {
        "id": "document",
        "type": "document",
        "text": "",
        "prev_text": "",
        "next_text": "",
        "embed_text": "",
        "metadata": {
            key: copy.deepcopy(value)
            for key, value in input_data.items()
            if key != "pdf_info"
        },
        "children": [],
    }
    page_level_nodes = []

    for page_index, source_page in enumerate(pages):
        if not isinstance(source_page, dict):
            raise ValueError("MinerU pages must be objects")
        page = {
            "id": f"p{page_index}",
            "type": "page",
            "text": "",
            "prev_text": "",
            "next_text": "",
            "embed_text": "",
            "metadata": copy.deepcopy(source_page),
            "children": [],
        }
        tree["children"].append(page)
        used_ids = set()
        sections = []
        current_page_blocks = []
        source_blocks = source_page.get("preproc_blocks")
        if not isinstance(source_blocks, list):
            raise ValueError("MinerU pages must contain a preproc_blocks list")

        for position, block in _ordered_blocks(source_blocks):
            identifier = _block_id(page_index, block, position, used_ids)
            node = _make_block_node(block, identifier)
            current_page_blocks.append(node)
            if node["type"] == "title":
                level = _text_level(block)
                while sections and sections[-1][0] >= level:
                    sections.pop()
                parent = sections[-1][1] if sections else page
                parent["children"].append(node)
                sections.append((level, node))
            else:
                parent = sections[-1][1] if sections else page
                parent["children"].append(node)
        page_level_nodes.extend(current_page_blocks)

    text_blocks = [node for node in page_level_nodes if node["text"].strip()]
    for index, node in enumerate(text_blocks):
        node["prev_text"] = text_blocks[index - 1]["text"] if index else ""
        node["next_text"] = (
            text_blocks[index + 1]["text"]
            if index + 1 < len(text_blocks)
            else ""
        )

    for node in page_level_nodes:
        if not node["text"].strip():
            node["prev_text"] = ""
            node["next_text"] = ""
            node["embed_text"] = ""
        else:
            node["embed_text"] = "\n".join(
                part
                for part in (node["prev_text"], node["text"], node["next_text"])
                if part
            )

    return tree


def _source_records(input_data):
    records = {}
    page_level_ids = []
    for page_index, page in enumerate(input_data["pdf_info"]):
        used_ids = set()
        for position, block in _ordered_blocks(page.get("preproc_blocks") or []):
            identifier = _block_id(page_index, block, position, used_ids)
            page_level_ids.append(identifier)
            records[identifier] = (block, True)
            _collect_child_records(block, identifier, records)
    return records, page_level_ids


def _collect_child_records(block, parent_id, records):
    children = block.get("blocks")
    if not isinstance(children, list):
        return
    for position, (_, child) in enumerate(_ordered_blocks(children)):
        identifier = f"{parent_id}_c{position}"
        records[identifier] = (child, False)
        _collect_child_records(child, identifier, records)


def _tree_block_nodes(tree):
    nodes = {}

    def visit(node):
        if node["type"] not in {"document", "page"}:
            if node["id"] in nodes:
                raise TreeValidationError(f"Duplicate block node: {node['id']}")
            nodes[node["id"]] = node
        for child in node.get("children", []):
            visit(child)

    visit(tree)
    return nodes


def validate_tree(input_data, tree):
    if len(tree.get("children", [])) != len(input_data.get("pdf_info", [])):
        raise TreeValidationError("Page count does not match the MinerU input")

    expected, page_level_ids = _source_records(input_data)
    actual = _tree_block_nodes(tree)
    if set(expected) != set(actual):
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise TreeValidationError(f"Block mismatch; missing={missing}, extra={extra}")

    for identifier, (source_block, is_page_level) in expected.items():
        node = actual[identifier]
        if node.get("metadata") != source_block:
            raise TreeValidationError(f"Metadata changed for block {identifier}")
        expected_text = _block_text(source_block)
        if node.get("text") != expected_text:
            raise TreeValidationError(f"Text mismatch for block {identifier}")
        if is_page_level:
            continue
        if node.get("prev_text") or node.get("next_text"):
            raise TreeValidationError(f"Child block has neighbor text: {identifier}")
        if node.get("embed_text") != expected_text:
            raise TreeValidationError(f"Embedding text mismatch for child {identifier}")

    page_nodes = {
        node["id"]: node
        for node in actual.values()
        if node["id"] in set(page_level_ids)
    }
    text_ids = [
        identifier
        for identifier in page_level_ids
        if actual[identifier]["text"].strip()
    ]
    for index, identifier in enumerate(text_ids):
        node = page_nodes[identifier]
        previous = actual[text_ids[index - 1]]["text"] if index else ""
        following = (
            actual[text_ids[index + 1]]["text"]
            if index + 1 < len(text_ids)
            else ""
        )
        if node.get("prev_text") != previous or node.get("next_text") != following:
            raise TreeValidationError(f"Neighbor mismatch for block {identifier}")
        expected_embed = "\n".join(
            part for part in (previous, node["text"], following) if part
        )
        if node.get("embed_text") != expected_embed:
            raise TreeValidationError(f"Embedding text mismatch for block {identifier}")

    for identifier in page_level_ids:
        node = actual[identifier]
        if not node["text"].strip() and (
            node.get("prev_text") or node.get("next_text") or node.get("embed_text")
        ):
            raise TreeValidationError(f"Textless block has neighbor text: {identifier}")


def print_outline(tree, stream=sys.stdout):
    def visit(node, depth):
        text = re.sub(r"\s+", " ", node.get("text", "")).strip()
        label = f"{node['type']} {node['id']}"
        if text:
            label = f"{label}: {text}"
        print(f"{'  ' * depth}{label}", file=stream)
        for child in node.get("children", []):
            visit(child, depth + 1)

    visit(tree, 0)


def main():
    parser = argparse.ArgumentParser(description="Build and validate a tree from MinerU JSON.")
    parser.add_argument("input", nargs="?", default="input.json")
    parser.add_argument("-o", "--output", default="tree.json")
    args = parser.parse_args()

    try:
        input_data = json.loads(Path(args.input).read_text(encoding="utf-8"))
        tree = build_tree(input_data)
        validate_tree(input_data, tree)
        Path(args.output).write_text(
            json.dumps(tree, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"Could not build MinerU tree: {error}", file=sys.stderr)
        return 1

    print_outline(tree)
    print(f"Validated {len(_tree_block_nodes(tree))} blocks; wrote {args.output}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
