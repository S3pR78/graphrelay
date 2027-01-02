import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import cli

CLI = Path(__file__).resolve().parents[1] / "cli.py"


@pytest.mark.parametrize(
    "usage, expected, cost",
    [
        (
            {
                "prompt_tokens": 12,
                "completion_tokens": 3,
                "total_tokens": 15,
                "cost": 1,
            },
            {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
            1,
        ),
        (
            {"prompt_tokens": 12, "completion_tokens": 0},
            {"prompt_tokens": 12, "completion_tokens": 0, "total_tokens": 12},
            None,
        ),
        (
            {"prompt_tokens": -1, "completion_tokens": True, "total_tokens": 15},
            {"prompt_tokens": None, "completion_tokens": None, "total_tokens": 15},
            None,
        ),
        (None, None, None),
        ({}, None, None),
        ({"cost": 0.000123}, None, 0.000123),
        ({"cost": 0}, None, 0),
        ({"cost": -1}, None, None),
        ({"cost": True}, None, None),
        ({"cost": "unknown"}, None, None),
        ({"cost": float("nan")}, None, None),
    ],
)
def test_openrouter_token_usage(monkeypatch, usage, expected, cost):
    class Connection:
        def request(self, *args):
            pass

        def getresponse(self):
            data = {"choices": [{"message": {"content": "Hello"}}], "usage": usage}
            response = io.BytesIO(json.dumps(data).encode())
            response.status = 200
            return response

        def close(self):
            pass

    monkeypatch.setattr(cli, "HTTPSConnection", lambda *args, **kwargs: Connection())
    result = cli.ask_openrouter("Hi", "test", "dummy")
    assert result.text == "Hello"
    assert result.usage == expected
    assert result.cost_credits == cost


def test_graph_prompt_keeps_tokens_separate_from_query(monkeypatch, capsys):
    query = "SELECT * WHERE { ?s ?p ?o }"
    usage = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    monkeypatch.setattr(
        cli, "ask_openrouter", lambda *_: cli.ModelResponse(query, usage)
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(sys, "argv", ["cli.py", "--graph", "dbpedia", "Question"])
    cli.main()
    output = capsys.readouterr()
    assert output.out == query + "\n"
    assert output.err == "Tokens: input 12 | output 3 | total 15\n"


def test_dry_run_echoes_prompt_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    prompt = "Reply with exactly: Hello GraphRelay"

    result = subprocess.run(
        [sys.executable, CLI, "--dry-run", prompt],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.splitlines()[-1] == prompt
    assert result.stderr == ""


@pytest.mark.parametrize(
    "graph, endpoint, prefix, other_prefix",
    [
        ("dbpedia", "https://dbpedia.org/sparql", "dbo", "wdt"),
        ("wikidata", "https://query.wikidata.org/sparql", "wdt", "dbo"),
        ("orkg", "https://orkg.org/triplestore/sparql", "orkgp", "wdt"),
    ],
)
def test_graph_dry_run(monkeypatch, graph, endpoint, prefix, other_prefix):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    question = "Which cities are in Germany?"
    result = subprocess.run(
        [sys.executable, CLI, "--dry-run", "--graph", graph, question],
        capture_output=True,
        text=True,
        check=True,
    )

    assert f"Graph: {graph}\n" in result.stdout
    assert f"Endpoint: {endpoint}\n" in result.stdout
    assert f"PREFIX {prefix}:" in result.stdout
    assert f"PREFIX {other_prefix}:" not in result.stdout
    assert result.stdout.splitlines()[-1] == f"Question: {question}"
    assert result.stderr == ""


def test_unknown_graph_is_rejected(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    result = subprocess.run(
        [sys.executable, CLI, "--graph", "missing", "--dry-run", "Hello"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "Unknown graph 'missing'" in result.stderr
    assert result.stdout == ""


def test_invalid_endpoint_is_rejected(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    cli = tmp_path / "cli.py"
    cli.write_bytes(CLI.read_bytes())
    (tmp_path / "config.toml").write_text(
        'provider = "openrouter"\nmodel = "test"\n'
        '[graphs.demo]\nendpoint = "https://"\n'
        'prefixes = { ex = "https://example.org/" }\n'
    )

    result = subprocess.run(
        [sys.executable, cli, "--graph", "demo", "--dry-run", "Hello"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "invalid endpoint for 'demo'" in result.stderr
    assert result.stdout == ""
