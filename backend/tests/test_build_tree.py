import copy

from build_tree import build_tree, validate_tree


def _block(index, block_type, text, **metadata):
    return {
        "index": index,
        "type": block_type,
        **metadata,
        "lines": [{"spans": [{"content": text}]}] if text else [],
    }


def test_build_tree_orders_sections_chart_children_and_cross_page_context():
    chart = {
        "index": 3,
        "type": "chart",
        "bbox": [1, 2, 3, 4],
        "blocks": [
            _block(1, "chart_body", "Revenue by quarter"),
            _block(2, "chart_footnote", "Values are estimates"),
        ],
    }
    original_chart = copy.deepcopy(chart)
    input_data = {
        "version": "legacy",
        "pdf_info": [
            {
                "preproc_blocks": [
                    _block(4, "text", ""),
                    _block(0, "text", "Before title"),
                    _block(1, "title", "Main", text_level=1),
                    _block(2, "title", "Details", text_level=2),
                    chart,
                ]
            },
            {"preproc_blocks": [_block(0, "text", "Next page")]},
        ],
    }

    tree = build_tree(input_data)
    validate_tree(input_data, tree)

    first_page = tree["children"][0]
    assert [node["type"] for node in first_page["children"]] == ["text", "title"]
    assert first_page["children"][0]["text"] == "Before title"
    main_section = first_page["children"][1]
    details_section = main_section["children"][0]
    chart_node = details_section["children"][0]
    assert details_section["prev_text"] == "Main"
    assert details_section["next_text"] == "Revenue by quarter Values are estimates"
    assert chart_node["children"][0]["id"] == "p0_b3_c0"
    assert chart_node["children"][0]["prev_text"] == ""
    assert chart_node["text"] == "Revenue by quarter Values are estimates"
    assert details_section["children"][1]["text"] == ""
    assert chart_node["metadata"] == original_chart
    assert tree["metadata"] == {"version": "legacy"}


def test_build_tree_validation_detects_changed_metadata():
    input_data = {
        "pdf_info": [{"preproc_blocks": [_block(0, "text", "Text", score=0.9)]}]
    }
    tree = build_tree(input_data)
    tree["children"][0]["children"][0]["metadata"]["score"] = 1

    try:
        validate_tree(input_data, tree)
    except ValueError as error:
        assert "Metadata changed" in str(error)
    else:
        raise AssertionError("Expected validation to reject changed metadata")
