import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import graphrelay_core
import pytest
import yaml

import cli
import evaluation

ROOT = Path(__file__).resolve().parents[1]
PREDICTION = 'SELECT ?x WHERE { VALUES ?x { "030" } }'
USAGE = {"prompt_tokens": 70, "completion_tokens": 20, "total_tokens": 90}


@pytest.fixture
def full_project(tmp_path, monkeypatch):
    shutil.copy(ROOT / "config.toml", tmp_path)
    shutil.copytree(ROOT / "benchmarks", tmp_path / "benchmarks")
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "cli.py"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(
        cli, "ask_openrouter", lambda *_: pytest.fail("Live model call")
    )
    monkeypatch.setattr(
        evaluation, "aksw", lambda *_: pytest.fail("Unexpected AKSW call")
    )
    monkeypatch.setattr(evaluation, "check_endpoint", lambda *_: None)
    return tmp_path


@pytest.fixture
def project(full_project):
    """Keep the one-question scenarios independent of the full benchmark size."""
    for graph in ("dbpedia", "wikidata"):
        path = full_project / "benchmarks/qald9plus" / graph / "test.yml"
        data = yaml.safe_load(path.read_text())
        data["questions"] = [q for q in data["questions"] if q["id"] == 143]
        path.write_text(yaml.safe_dump(data))
    return full_project


def run(monkeypatch, graph, *options, language="de"):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cli.py",
            "evaluate",
            "--graph",
            graph,
            "--benchmark",
            "qald9plus",
            "--language",
            language,
            *options,
        ],
    )
    cli.main()


def read(path):
    return json.loads(path.read_text())


@pytest.mark.parametrize("language", ["de", "en"])
def test_shared_benchmark_preview_is_offline(
    full_project, monkeypatch, capsys, language
):
    monkeypatch.setattr(
        evaluation, "check_endpoint", lambda *_: pytest.fail("Unexpected health check")
    )
    ids = [143, 32, 135, 171, 40, 160, 168, 110, 120, 56]
    previews = {}
    for graph in ("dbpedia", "wikidata"):
        run(monkeypatch, graph, "--dry-run", language=language)
        output = capsys.readouterr().out
        lines = output.splitlines()
        assert [line for line in lines if line.startswith("qald9plus_")] == [
            f"qald9plus_{graph}:{qid}-{language}" for qid in ids
        ]
        previews[graph] = [line for line in lines if line.startswith("Question: ")]
        assert len(previews[graph]) == len(set(previews[graph])) == 10
        assert "SELECT" not in output
    assert previews["dbpedia"] == previews["wikidata"]
    assert not (full_project / "results").exists()


@pytest.mark.parametrize("label", ["sparql", "SPARQL", ""])
def test_rust_extraction_preserves_query_text(label):
    query = '  SELECT ?x WHERE { VALUES ?x { "Köln" } }\r\n'
    assert graphrelay_core.extract_query(query) == query
    assert graphrelay_core.extract_query(f"```{label}\r\n{query}```") == query


def test_rust_extraction_raises_python_value_error():
    block = f"```sparql\n{PREDICTION}\n```"
    with pytest.raises(ValueError, match="one code block"):
        graphrelay_core.extract_query(f"{block}\n{block}")


@pytest.mark.parametrize(
    "case",
    [
        "dbpedia-40",
        "dbpedia-168",
        "wikidata-40",
        "wikidata-160",
        "wikidata-168",
        "wikidata-110",
    ],
)
def test_rust_rejects_invalid_baseline_queries(case):
    query = (ROOT / "tests/fixtures/baseline" / f"{case}.rq").read_text()
    reason = "syntax error" if case.startswith("dbpedia") else "undeclared prefix"
    message = rf"Invalid SPARQL: {reason} \(error at \d+:\d+\)"
    with pytest.raises(ValueError, match=message):
        graphrelay_core.validate_query(query)
    with pytest.raises(ValueError, match=message):
        evaluation.check_query(query)


def test_declared_service_still_blocked_by_evaluation():
    query = """
    PREFIX wikibase: <http://wikiba.se/ontology#>
    SELECT ?item WHERE { SERVICE wikibase:label { ?item ?p ?o } }
    """
    assert graphrelay_core.validate_query(query) is None
    with pytest.raises(ValueError, match="SERVICE and FROM"):
        evaluation.check_query(query)


@pytest.mark.parametrize("saved", [False, True])
def test_unhealthy_endpoint_stops_before_run(project, monkeypatch, capsys, saved):
    def fail_check(endpoint, query):
        assert endpoint == "https://dbpedia.org/sparql"
        assert "ontology/capital" in query
        raise RuntimeError("Endpoint health check failed: no data.")

    def version(*args):
        assert args == ("--version",)
        return "text2sparql 2.1.0 (Python 3.12)"

    monkeypatch.setattr(evaluation, "aksw", version)
    monkeypatch.setattr(evaluation, "check_endpoint", fail_check)
    options = []
    if saved:
        path = project / "answers.json"
        path.write_text(
            json.dumps([{"qname": "qald9plus_dbpedia:143-de", "query": PREDICTION}])
        )
        options = ["--answers", str(path)]
    else:
        monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "dbpedia", *options)
    assert exc.value.code == 1
    assert "health check failed" in capsys.readouterr().err
    assert not (project / "results").exists()


def test_preview_extracts_saved_query_offline(project, monkeypatch, capsys):
    path = project / "answers.json"
    raw = f"```sparql\n{PREDICTION}\n```"
    path.write_text(json.dumps([{"qname": "qald9plus_dbpedia:143-de", "query": raw}]))
    run(monkeypatch, "dbpedia", "--answers", str(path), "--dry-run")
    output = capsys.readouterr().out
    assert PREDICTION in output and "```" not in output
    assert not (project / "results").exists()


@pytest.mark.parametrize(
    "raw, stage",
    [
        (f"Here is the query:\n```sparql\n{PREDICTION}\n```", "extraction"),
        (
            "```sparql\nSELECT * FROM <https://example.org> WHERE { ?s ?p ?o }\n```",
            "validation",
        ),
        ("```sparql\ninvalid\n```", "validation"),
    ],
)
def test_rejected_response_never_reaches_endpoint(project, monkeypatch, raw, stage):
    def aksw(*args):
        assert args == ("--version",)
        return "text2sparql 2.1.0 (Python 3.12)"

    monkeypatch.setattr(evaluation, "aksw", aksw)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(cli, "ask_openrouter", lambda *_: cli.ModelResponse(raw, USAGE))
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "dbpedia")
    assert exc.value.code == 1
    (folder,) = (project / "results/qald9plus/dbpedia/runs").iterdir()
    key = "qald9plus_dbpedia:143-de"
    assert read(folder / "responses.json")[key]["response"] == raw
    assert read(folder / "responses.json")[key]["usage"] == USAGE
    assert read(folder / "answers.json") == []
    times = read(folder / "run.json")["timings"][key]
    assert ("validation_seconds" in times) == (stage == "validation")
    assert "endpoint_seconds" not in times
    assert read(folder / "errors.json")[key]["stage"] == stage
    assert read(folder / "run.json")["scored"] == 0


def test_checks_all_questions_before_generation(project, monkeypatch, capsys):
    path = project / "benchmarks/qald9plus/dbpedia/test.yml"
    data = yaml.safe_load(path.read_text())
    data["questions"].append({"id": 144, "question": {"en": "English only"}})
    path.write_text(yaml.safe_dump(data))
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "dbpedia")
    assert exc.value.code == 2
    assert "missing question" in capsys.readouterr().err


def test_generate_and_score(project, monkeypatch, capsys):
    key = "qald9plus_dbpedia:143-de"
    calls = []
    raw = f"```sparql\n{PREDICTION}\n  ```"

    def generate(prompt, model, api_key):
        assert api_key == "test-key"
        assert "Vorwahl von Berlin" in prompt and "areaCode" not in prompt
        return cli.ModelResponse(raw, USAGE, 0.000123)

    def aksw(*args):
        if args[0] == "--version":
            return "text2sparql 2.1.0 (Python 3.12)"
        assert args[args.index("-l") + 1] == "['de']"
        if args[0] == "query":
            calls.append(args[args.index("-e") + 1])
            assert "areaCode" in read(args[1])["questions"][0]["query"]["sparql"]
            if "-a" in args:
                assert read(args[-1]) == [{"qname": key, "query": PREDICTION + "\n"}]
            return json.dumps({key: {"030": 1}})
        assert args[:2] == ("evaluate", "graphrelay")
        assert read(args[2]) == read(args[3]) == {key: {"030": 1}}
        scores = {"set_P": 1.0, "set_recall": 1.0, "set_F": 1.0}
        return json.dumps({key: scores, "average": scores})

    ticks = iter([0, 1, 1.25, 2, 2.000017, 3, 3.125, 4, 4.375, 5])
    monkeypatch.setattr(
        evaluation, "time", SimpleNamespace(monotonic=lambda: next(ticks))
    )
    monkeypatch.setattr(cli, "ask_openrouter", generate)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(evaluation, "aksw", aksw)
    run(monkeypatch, "dbpedia")
    assert calls == ["https://dbpedia.org/sparql"] * 2
    output = capsys.readouterr().out
    assert "F1: 1.000" in output
    assert "Tokens: input 70 | output 20 | total 90" in output
    (folder,) = (project / "results/qald9plus/dbpedia/runs").iterdir()
    assert read(folder / "run.json")["scored"] == 1
    assert read(folder / "responses.json")[key]["response"] == raw
    assert read(folder / "answers.json") == [{"qname": key, "query": PREDICTION + "\n"}]
    assert read(folder / "responses.json")[key]["usage"] == USAGE
    assert read(folder / "metrics.json")[key]["set_F"] == 1.0
    report = (folder / "report.md").read_text()
    analysis = read(folder / "error_analysis.json")
    assert analysis["schema_version"] == 1
    (entry,) = analysis["runs"]
    assert entry["run_id"] == folder.name
    assert entry["hits"] == 1 and entry["misses"] == 0
    assert entry["categories"] == {}
    assert "1/1 exact matches (100.0%)" in report
    assert "70 / 20 / 90" in report
    assert read(folder / "responses.json")[key]["cost_credits"] == 0.000123
    assert read(folder / "run.json")["timings"][key] == {
        "generation_seconds": 0.25,
        "validation_seconds": 0.000017,
        "reference_seconds": 0.125,
        "prediction_seconds": 0.375,
        "endpoint_seconds": 0.5,
    }
    assert "0.000123 | 0.250000 | 0.000017 | 0.125000 | 0.375000 | 0.500000" in report
    assert read(folder / "errors.json") == {}
    assert all("test-key" not in file.read_text() for file in folder.iterdir())


def test_replay_separates_endpoint_errors_from_empty_results(project, monkeypatch):
    key = "qald9plus_wikidata:143-de"
    path = project / "saved.json"
    path.write_text(json.dumps([{"qname": key, "query": PREDICTION}]))

    def aksw(*args):
        if args[0] == "--version":
            return "text2sparql 2.1.0 (Python 3.12)"
        assert args[0] == "query"
        assert args[args.index("-e") + 1] == "https://query.wikidata.org/sparql"
        if "-a" in args:
            raise RuntimeError("HTTP 429")
        return json.dumps({key: {"030": 1}})

    monkeypatch.setattr(evaluation, "aksw", aksw)
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "wikidata", "--answers", str(path))
    assert exc.value.code == 1
    (folder,) = (project / "results/qald9plus/wikidata/runs").iterdir()
    assert read(folder / "errors.json")[key] == {
        "stage": "prediction",
        "error": "HTTP 429",
    }
    assert read(folder / "run.json")["scored"] == 0
    assert read(folder / "responses.json")[key]["usage"] is None
    assert read(folder / "responses.json")[key]["cost_credits"] == 0
    times = read(folder / "run.json")["timings"][key]
    assert "generation_seconds" not in times
    assert times["endpoint_seconds"] == round(
        times["reference_seconds"] + times["prediction_seconds"], 6
    )
    assert not (folder / "metrics.json").exists()
    (entry,) = read(folder / "error_analysis.json")["runs"]
    assert entry["scored"] == 0 and not entry["scoring_failed"]
    assert entry["categories"] == {"RATE_LIMIT": {"count": 1, "question_ids": [key]}}


def test_aksw_error_with_success_exit_code(monkeypatch):
    def execute(command, **kwargs):
        assert "OPENROUTER_API_KEY" not in kwargs["env"]
        return subprocess.CompletedProcess(command, 0, "{}", "Error: HTTP Error 429")

    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(
        shutil, "which", lambda _: str(Path(sys.executable).with_name("text2sparql"))
    )
    monkeypatch.setattr(subprocess, "run", execute)
    with pytest.raises(RuntimeError, match="HTTP 429"):
        evaluation.aksw("query", "questions.yml")


@pytest.mark.parametrize(
    "query",
    [
        "DELETE WHERE { ?s ?p ?o }",
        "SELECT * FROM <https://example.org> WHERE { ?s ?p ?o }",
        "SELECT * WHERE { OPTIONAL { SERVICE <https://example.org> { ?s ?p ?o } } }",
        "This is not a query.",
    ],
)
def test_unsafe_or_invalid_queries_are_rejected(query):
    with pytest.raises(ValueError):
        evaluation.check_query(query)


def test_partial_run_scores_valid_empty_prediction(project, monkeypatch):
    path = project / "benchmarks/qald9plus/dbpedia/test.yml"
    data = yaml.safe_load(path.read_text())
    data["questions"].append(dict(data["questions"][0], id=144))
    path.write_text(yaml.safe_dump(data))
    key = "qald9plus_dbpedia:144-de"
    answers = iter([cli.ModelResponse("invalid", USAGE), cli.ModelResponse(PREDICTION)])
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(cli, "ask_openrouter", lambda *_: next(answers))

    def aksw(*args):
        if args[0] == "--version":
            return "text2sparql 2.1.0 (Python 3.12)"
        if args[0] == "query":
            return json.dumps({key: {} if "-a" in args else {"030": 1}})
        assert read(args[3]) == {key: {}}
        zero = {"set_P": 0.0, "set_recall": 0.0, "set_F": 0.0}
        return json.dumps({key: zero, "average": zero})

    monkeypatch.setattr(evaluation, "aksw", aksw)
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "dbpedia")
    assert exc.value.code == 1
    (folder,) = (project / "results/qald9plus/dbpedia/runs").iterdir()
    assert read(folder / "run.json")["scored"] == 1
    assert read(folder / "run.json")["failed"] == 1
    assert read(folder / "metrics.json")[key]["set_F"] == 0.0
    responses = read(folder / "responses.json")
    assert responses["qald9plus_dbpedia:143-de"]["usage"] == USAGE
    assert responses[key]["usage"] is None
    report = (folder / "report.md").read_text()
    assert "0/2 exact matches" in report
    assert "Scored: 1/2" in report
    assert "Empty prediction | 0.000" in report
    assert "validation" in report
    assert "n/a / n/a / n/a" in report
    (entry,) = read(folder / "error_analysis.json")["runs"]
    assert entry["misses"] == entry["question_count"] == 2
    assert entry["scored"] == 1
    assert entry["categories"] == {
        "SYNTAX_ERROR": {"count": 1, "question_ids": ["qald9plus_dbpedia:143-de"]},
        "EMPTY_RESULT": {"count": 1, "question_ids": [key]},
    }


def test_failed_generation_keeps_duration_without_inventing_cost(project, monkeypatch):
    def fail(*args):
        raise RuntimeError("HTTP 429")

    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy")
    monkeypatch.setattr(cli, "ask_openrouter", fail)
    monkeypatch.setattr(
        evaluation, "aksw", lambda *_: "text2sparql 2.1.0 (Python 3.12)"
    )
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, "dbpedia")
    assert exc.value.code == 1
    (folder,) = (project / "results/qald9plus/dbpedia/runs").iterdir()
    times = read(folder / "run.json")["timings"]["qald9plus_dbpedia:143-de"]
    assert set(times) == {"generation_seconds"}
    assert "Total model cost (credits): n/a" in (folder / "report.md").read_text()
