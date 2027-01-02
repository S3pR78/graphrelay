from copy import deepcopy

import pytest
from graphrelay_core import inspect_result


def table(names, *rows):
    return {"head": {"vars": names}, "results": {"bindings": list(rows)}}


def literal(value):
    return {"type": "literal", "value": value}


def test_result_contract_preserves_input_and_projection_order():
    result = table(["count", "label", "author"], {"count": literal("0")})
    original = deepcopy(result)
    report = inspect_result(result)
    assert report == {
        "stage": "result",
        "status": "warning",
        "issues": [
            {
                "code": "unbound_columns",
                "severity": "warning",
                "variables": ["label", "author"],
                "message": "No row binds the listed variables.",
            }
        ],
    }
    assert result == original
    assert inspect_result(result) == report


def test_virtuoso_aggregate_label_must_match_the_header():
    row = {".1": literal("93.3125")}
    assert inspect_result(table([".1"], row))["status"] == "ok"
    assert inspect_result(table(["total"], row))["status"] == "error"


def test_empty_table_is_not_an_empty_binding():
    report = inspect_result(table(["x"]))
    assert report["status"] == "info"
    assert report["issues"][0]["code"] == "empty_result"
    assert inspect_result(table(["x"], {}))["issues"][0]["variables"] == ["x"]


def test_optional_bindings_and_rdf_values():
    result = table(
        ["x", "y", "z"],
        {"x": literal("false"), "y": {**literal(""), "xml:lang": "de"}},
        {
            "x": {"type": "bnode", "value": "node1"},
            "z": {"type": "uri", "value": "urn:paper:1"},
        },
        {"z": {**literal("0"), "datatype": "http://www.w3.org/2001/XMLSchema#integer"}},
    )
    assert inspect_result(result) == {"stage": "result", "status": "ok", "issues": []}


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"head": {}, "boolean": False},
        {"head": {"vars": ["x"]}, "results": {"bindings": {}}},
        table(["?x"]),
        table(["x", "x"]),
        table([1]),
        table(["x"], None),
        table(["x"], {"y": literal("0")}),
        table(["x"], {"x": literal("ok")}, {"x": None}),
        table(["x"], {"x": literal(0)}),
        table(["x"], {"x": {"type": "uri", "value": "not an IRI"}}),
        table(["x"], {"x": {**literal("x"), "datatype": None}}),
        table(["x"], {"x": {"type": "unknown", "value": "0"}}),
    ],
)
def test_malformed_result_is_an_error(result):
    report = inspect_result(result)
    assert report["status"] == "error"
    assert report["issues"][0]["code"] == "invalid_result"


def test_invalid_api_argument():
    with pytest.raises(TypeError):
        inspect_result([])
