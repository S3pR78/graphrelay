import io
import json
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

import cli
import executor

QUERY = 'SELECT ?x WHERE { VALUES ?x { "Köln & Bonn"@de } }'
RESULT = {
    "head": {"vars": ["x"]},
    "results": {
        "bindings": [
            {"x": {"type": "literal", "value": "Köln & Bonn", "xml:lang": "de"}}
        ]
    },
}


@pytest.fixture
def connection(monkeypatch):
    class Stub:
        status = 200
        body = json.dumps(RESULT).encode()
        calls = []

        def __init__(self, host, port, timeout):
            self.host = host
            self.timeout = timeout

        def request(self, method, target, headers):
            self.calls.append((self.host, self.timeout, method, target, headers))

        def getresponse(self):
            if self.body is None:
                raise TimeoutError
            response = io.BytesIO(self.body)
            response.status = self.status
            return response

        def close(self):
            pass

    monkeypatch.setattr(executor, "HTTPSConnection", Stub)
    monkeypatch.setattr(executor, "HTTPConnection", Stub)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(
        cli, "ask_openrouter", lambda *_: pytest.fail("Unexpected model call")
    )
    return Stub


@pytest.mark.parametrize(
    "graph, host", [("dbpedia", "dbpedia.org"), ("wikidata", "query.wikidata.org")]
)
def test_query_cli(connection, monkeypatch, capsys, graph, host):
    monkeypatch.setattr(sys, "argv", ["cli.py", "query", "--graph", graph, QUERY])
    cli.main()
    assert json.loads(capsys.readouterr().out) == RESULT
    (request,) = connection.calls
    assert request[:3] == (host, 60, "GET")
    url = urlsplit(request[3])
    assert url.path == "/sparql"
    assert parse_qs(url.query) == {"query": [QUERY]}
    assert request[4]["Accept"] == "application/sparql-results+json"
    assert "Authorization" not in request[4]


def test_preview_is_offline(connection, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["cli.py", "query", "--graph", "dbpedia", "--dry-run", QUERY]
    )
    cli.main()
    assert QUERY in capsys.readouterr().out
    assert not connection.calls


@pytest.mark.parametrize(
    "query",
    [
        "invalid",
        "ASK { ?s ?p ?o }",
        "DELETE WHERE { ?s ?p ?o }",
        "SELECT * FROM <https://example.org> WHERE { ?s ?p ?o }",
        "SELECT * WHERE { SERVICE <https://example.org> { ?s ?p ?o } }",
    ],
)
def test_rejected_before_connection(monkeypatch, query):
    monkeypatch.setattr(
        executor,
        "HTTPSConnection",
        lambda *_args, **_kw: pytest.fail("Unexpected connection"),
    )
    with pytest.raises(ValueError):
        executor.execute_query("https://example.org/sparql", query)


def test_empty_result_and_configured_parameters(connection):
    empty = {"head": {"vars": ["x"]}, "results": {"bindings": []}}
    connection.body = json.dumps(empty).encode()
    assert (
        executor.execute_query("http://example.org/sparql?test=1", QUERY, timeout=5)
        == empty
    )
    assert connection.calls[0][1] == 5
    assert parse_qs(urlsplit(connection.calls[0][3]).query) == {
        "test": ["1"],
        "query": [QUERY],
    }


@pytest.mark.parametrize(
    "status, body, message",
    [
        (429, b"private details", "HTTP 429"),
        (502, b"", "HTTP 502"),
        (200, None, "timed out"),
        (200, b"<html>", "invalid JSON"),
        (200, b'{"boolean":true}', "Expected SPARQL SELECT"),
        (
            200,
            b'{"head":{"vars":["x"]},"results":{"bindings":[{"x":null}]}}',
            "Expected SPARQL SELECT",
        ),
    ],
)
def test_endpoint_failure(connection, monkeypatch, capsys, status, body, message):
    connection.status, connection.body = status, body
    monkeypatch.setattr(sys, "argv", ["cli.py", "query", "--graph", "dbpedia", QUERY])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert message in output.err
    assert "private details" not in output.err
