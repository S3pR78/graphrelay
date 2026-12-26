import subprocess
import sys
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parents[1] / "cli.py"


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
