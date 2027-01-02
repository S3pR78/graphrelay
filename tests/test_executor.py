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
    "graph, host, path",
    [
        ("dbpedia", "dbpedia.org", "/sparql"),
        ("wikidata", "query.wikidata.org", "/sparql"),
        ("orkg", "orkg.org", "/triplestore/sparql"),
    ],
)
def test_query_cli(connection, monkeypatch, capsys, graph, host, path):
    monkeypatch.setattr(sys, "argv", ["cli.py", "query", "--graph", graph, QUERY])
    cli.main()
    assert json.loads(capsys.readouterr().out) == RESULT
    (request,) = connection.calls
    assert request[:3] == (host, 60, "GET")
    url = urlsplit(request[3])
    assert url.path == path
    assert parse_qs(url.query) == {"query": [QUERY]}
    assert request[4]["Accept"] == "application/sparql-results+json"
    assert "Authorization" not in request[4]


@pytest.mark.parametrize("graph", ["dbpedia", "wikidata", "orkg"])
def test_health_preview_and_live_request(connection, monkeypatch, capsys, graph):
    argv = ["cli.py", "health", "--graph", graph]
    monkeypatch.setattr(sys, "argv", [*argv, "--dry-run"])
    cli.main()
    preview = capsys.readouterr().out
    assert not connection.calls
    assert "SELECT ?item" in preview and "LIMIT 1" in preview
    row = {"item": {"type": "uri", "value": "https://example.org/resource"}}
    connection.body = json.dumps(
        {"head": {"vars": ["item"]}, "results": {"bindings": [row]}}
    ).encode()
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    assert f"Health check passed: {graph}" in capsys.readouterr().out
    (request,) = connection.calls
    assert parse_qs(urlsplit(request[3]).query)["query"][0] in preview


@pytest.mark.parametrize(
    "rows", [[], [{}], [{"item": {"type": "literal", "value": "0"}}]]
)
def test_health_rejects_missing_resource(connection, monkeypatch, capsys, rows):
    connection.body = json.dumps(
        {"head": {"vars": ["item"]}, "results": {"bindings": rows}}
    ).encode()
    monkeypatch.setattr(sys, "argv", ["cli.py", "health", "--graph", "orkg"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "no resource bound" in capsys.readouterr().err


def test_health_reports_http_error(connection):
    connection.status = 403
    with pytest.raises(RuntimeError, match="health check failed: .*HTTP 403"):
        executor.check_endpoint("https://example.org/sparql", QUERY)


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


@pytest.mark.parametrize(
    "graph, host, prefix",
    [
        ("dbpedia", "dbpedia.org", "dbo"),
        ("wikidata", "query.wikidata.org", "wdt"),
    ],
)
def test_ask_pipeline(connection, monkeypatch, capsys, graph, host, prefix):
    question = "Was ist die Hauptstadt von Deutschland?"
    usage = {"prompt_tokens": 70, "completion_tokens": 20, "total_tokens": 90}
    prompts = []

    def generate(prompt, model, key):
        prompts.append(prompt)
        assert f"PREFIX {prefix}:" in prompt
        assert question in prompt
        assert key == "test-key"
        return cli.ModelResponse(f"```sparql\n{QUERY}\n```", usage, 0.000123)

    monkeypatch.setattr(cli, "ask_openrouter", generate)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(sys, "argv", ["cli.py", "ask", "--graph", graph, question])
    cli.main()
    output = capsys.readouterr()
    assert "test-key" not in output.out + output.err
    data = json.loads(output.out)
    assert len(prompts) == 1
    assert data["graph"] == graph and data["question"] == question
    assert data["query"].strip() == QUERY
    assert data["usage"] == usage and data["cost_credits"] == 0.000123
    assert data["result"] == RESULT
    assert set(data["timings"]) == {
        "total_seconds",
        "generation_seconds",
        "validation_seconds",
        "endpoint_seconds",
    }
    assert all(value >= 0 for value in data["timings"].values())
    (request,) = connection.calls
    assert request[0] == host
    assert parse_qs(urlsplit(request[3]).query)["query"] == [data["query"]]
    assert "Authorization" not in request[4]


@pytest.mark.parametrize(
    "raw",
    [
        "invalid",
        "SELECT * WHERE { SERVICE <https://example.org> { ?s ?p ?o } }",
        "```sparql\ninvalid\n```\n```sparql\ninvalid\n```",
    ],
)
def test_ask_rejects_bad_model_output(connection, monkeypatch, capsys, raw):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(cli, "ask_openrouter", lambda *_: cli.ModelResponse(raw))
    monkeypatch.setattr(
        sys, "argv", ["cli.py", "ask", "--graph", "dbpedia", "Question"]
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert not connection.calls
    assert capsys.readouterr().out == ""


def test_ask_preview_without_key(connection, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["cli.py", "ask", "--graph", "wikidata", "--dry-run", "Question"]
    )
    cli.main()
    out = capsys.readouterr().out
    assert "https://query.wikidata.org/sparql" in out and "Question: Question" in out
    assert not connection.calls


@pytest.mark.parametrize(
    "graph, question, error",
    [
        ("unknown", "Question", "Unknown graph"),
        ("dbpedia", "   ", "non-empty question"),
        ("dbpedia", "Question", "OPENROUTER_API_KEY"),
    ],
)
def test_ask_input_errors(connection, monkeypatch, capsys, graph, question, error):
    monkeypatch.setattr(sys, "argv", ["cli.py", "ask", "--graph", graph, question])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert error in capsys.readouterr().err
    assert not connection.calls


@pytest.mark.parametrize(
    "tty, flags, as_json",
    [(True, [], False), (True, ["--json"], True), (False, ["--text"], False)],
)
def test_ask_display(connection, monkeypatch, capsys, tty, flags, as_json):
    connection.body = json.dumps(
        {
            "head": {"vars": ["capital"]},
            "results": {
                "bindings": [
                    {
                        "capital": {
                            "type": "uri",
                            "value": "http://dbpedia.org/resource/Berlin",
                        }
                    }
                ]
            },
        }
    ).encode()
    monkeypatch.setattr(sys.stdout, "isatty", lambda: tty)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(
        cli,
        "ask_openrouter",
        lambda *_: cli.ModelResponse(
            QUERY,
            {"prompt_tokens": 67, "completion_tokens": 47, "total_tokens": 114},
            0,
        ),
    )
    monkeypatch.setattr(
        sys, "argv", ["cli.py", "ask", "--graph", "dbpedia", *flags, "Question"]
    )
    cli.main()
    out = capsys.readouterr().out
    assert len(connection.calls) == 1
    if as_json:
        assert json.loads(out)["cost_credits"] == 0
    else:
        assert "capital: Berlin  (http://dbpedia.org/resource/Berlin)" in out
        assert out.index("Berlin") < out.index("SPARQL")
        assert "Tokens: 114 (67 in, 47 out)" in out
        assert "Cost: 0 credits" in out


def test_readable_empty_and_multiple_rows():
    from terminal import format_answer

    data = dict(
        question="Question",
        graph="wikidata",
        model="demo",
        query=QUERY,
        result={"head": {"vars": ["city", "name"]}, "results": {"bindings": []}},
        cost_credits=None,
        usage=None,
        timings=dict(
            total_seconds=1,
            generation_seconds=0.5,
            validation_seconds=0.1,
            endpoint_seconds=0.4,
        ),
    )
    text = format_answer(data)
    assert "No results." in text and "Cost: n/a" in text
    data["result"]["results"]["bindings"] = [
        {"city": {"type": "uri", "value": "http://www.wikidata.org/entity/Q64"}},
        {"name": {"type": "literal", "value": "Köln\x1b[31m"}},
    ]
    text = format_answer(data)
    assert "Result 2 of 2" in text and "city: Q64" in text and "name: —" in text
    assert "Köln" in text and "\x1b" not in text


def test_chat_switches_graphs_and_recovers(connection, monkeypatch, capsys):
    prompts = []

    def generate(prompt, model, key):
        prompts.append(prompt)
        if len(prompts) == 1:
            raise RuntimeError("HTTP 429")
        return cli.ModelResponse(QUERY)

    lines = iter(
        [
            "",
            "/help",
            "/graph",
            "/oops",
            "First",
            "/graph missing",
            "Second",
            "/graph wikidata",
            "Third",
            "/exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(cli, "ask_openrouter", generate)
    monkeypatch.setattr(sys, "argv", ["cli.py", "chat", "--graph", "dbpedia"])
    cli.main()
    output = capsys.readouterr()
    assert "HTTP 429" in output.err and "Unknown graph" in output.err
    assert "Unknown command" in output.err
    assert "Current: dbpedia" in output.out and "Switched to wikidata" in output.out
    assert output.out.count("Köln & Bonn") == 4
    assert len(prompts) == 3
    assert "First" not in prompts[1] and "Second" not in prompts[2]
    assert [call[0] for call in connection.calls] == [
        "dbpedia.org",
        "query.wikidata.org",
    ]


@pytest.mark.parametrize("stop", [EOFError, KeyboardInterrupt])
def test_chat_dry_run_and_exit(connection, monkeypatch, capsys, stop):
    lines = iter(["First", "/graph wikidata", "Second"])

    def read(_):
        line = next(lines, None)
        if line is None:
            raise stop
        return line

    monkeypatch.setattr("builtins.input", read)
    monkeypatch.setattr(
        sys, "argv", ["cli.py", "chat", "--graph", "dbpedia", "--dry-run"]
    )
    cli.main()
    output = capsys.readouterr()
    assert (
        "https://dbpedia.org/sparql" in output.out and "Question: First" in output.out
    )
    assert (
        "https://query.wikidata.org/sparql" in output.out
        and "Question: Second" in output.out
    )
    assert not output.err and not connection.calls


def test_chat_checks_graph_before_key(connection, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["cli.py", "chat", "--graph", "missing"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "Unknown graph" in capsys.readouterr().err
    assert not connection.calls


def test_executor_preserves_unbound_columns(connection):
    data = {"head": {"vars": ["x"]}, "results": {"bindings": [{}]}}
    connection.body = json.dumps(data).encode()
    assert executor.execute_query("https://example.org/sparql", QUERY) == data


def test_executor_rejects_malformed_rdf_term(connection):
    row = {"x": {"type": "unknown", "value": "x"}}
    connection.body = json.dumps(
        {"head": {"vars": ["x"]}, "results": {"bindings": [row]}}
    ).encode()
    with pytest.raises(RuntimeError, match="Expected SPARQL SELECT"):
        executor.execute_query("https://example.org/sparql", QUERY)
