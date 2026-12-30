import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from report import compare, error_category, read, report

CLI = Path(__file__).resolve().parents[1] / "cli.py"


def save(folder, name, data):
    (folder / f"{name}.json").write_text(json.dumps(data))


@pytest.fixture
def run(tmp_path):
    folder = tmp_path / "original"
    folder.mkdir()
    save(
        folder,
        "run",
        dict(
            graph="dbpedia",
            benchmark="sample",
            split="test",
            language="de",
            question_count=2,
            timings={"one": {}, "two": {}},
            total_seconds=3,
            model="demo",
            endpoint="https://example.org",
            benchmark_sha256="abc",
        ),
    )
    save(folder, "responses", {"one": {}, "two": {}})
    save(folder, "reference", {"one": {"Berlin": 1}})
    save(folder, "predicted", {"one": {"Berlin": 1}})
    save(folder, "errors", {"two": {"stage": "prediction", "error": "HTTP 502"}})
    score = {"set_P": 1, "set_recall": 1, "set_F": 1}
    save(folder, "metrics", {"one": score, "average": score})
    return folder


def test_offline_cli_combines_retry_and_second_graph(run, tmp_path):
    retry = run / "retry"
    retry.mkdir()
    save(
        retry,
        "run",
        dict(
            source="results/original",
            retry_seconds=2,
            model="demo",
            endpoint="https://example.org",
            benchmark_sha256="abc",
        ),
    )
    save(retry, "reference", {"one": {"Berlin": 1}, "two": {"Paris": 1}})
    save(retry, "predicted", {"one": {"Berlin": 1}, "two": {"London": 1}})
    save(retry, "errors", {})
    save(
        retry,
        "metrics",
        {
            key: {"set_P": n, "set_recall": n, "set_F": n}
            for key, n in [("one", 1), ("two", 0), ("average", 0.5)]
        },
    )
    other = tmp_path / "wikidata"
    other.mkdir()
    save(
        other,
        "run",
        dict(
            graph="wikidata",
            benchmark="sample",
            split="test",
            language="de",
            model="demo",
            timings={"three": {}},
            question_count=1,
            total_seconds=1,
        ),
    )
    save(other, "responses", {})
    save(other, "predicted", {})
    save(other, "reference", {})
    save(other, "errors", {"three": {"stage": "generation", "error": "HTTP 429"}})
    result = subprocess.run(
        [sys.executable, CLI, "report", retry, other],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "1/3 exact matches (33.3%)" in result.stdout
    assert "6.000 s" in result.stdout
    assert "Mismatch" in result.stdout
    assert "HTTP 429" in result.stdout
    assert "HTTP 502" not in result.stdout
    assert "| RESULT_MISMATCH | 1 | two |" in result.stdout
    assert "| RATE_LIMIT | 1 | three |" in result.stdout
    assert "ENDPOINT_ERROR" not in result.stdout
    assert "n/a / n/a / n/a" in result.stdout
    export = subprocess.run(
        [sys.executable, CLI, "report", "--errors-json", retry, other],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        env={},
    )
    first, second = json.loads(export.stdout)["runs"]
    assert first["run_id"] == "original" and first["retry_id"] == "retry"
    assert first["categories"] == {
        "RESULT_MISMATCH": {"count": 1, "question_ids": ["two"]}
    }
    assert second["graph"] == "wikidata" and second["retry_id"] is None
    assert second["categories"]["RATE_LIMIT"]["question_ids"] == ["three"]
    assert "HTTP 429" not in export.stdout
    comparison = compare([run, retry])
    assert "original/retry (retry)" in comparison
    assert "| Changed | ENDPOINT_ERROR | RESULT_MISMATCH | 1 | two |" in comparison
    assert (
        "Resolved: 0 · New: 0 · Persistent: 0 · Changed: 1 · Hits in both: 1"
        in comparison
    )
    assert "2/2 | 0.500 | -0.500 | n/a | n/a | 5.000 | +2.000" in comparison
    with pytest.raises(ValueError, match="one snapshot"):
        report([run, retry])


def test_reject_inconsistent_results(run):
    save(run, "reference", {"another": {"Berlin": 1}})
    with pytest.raises(ValueError, match="Inconsistent"):
        report([run])


def test_compare_cli_uses_first_baseline_for_all_variants(run, tmp_path):
    fast = shutil.copytree(run, tmp_path / "fast")
    slow = shutil.copytree(run, tmp_path / "slow")
    for folder, seconds, tokens in [(run, 3, 10), (fast, 2, 7), (slow, 5, 12)]:
        save(folder, "run", dict(read(folder, "run"), total_seconds=seconds))
        save(
            folder,
            "responses",
            {key: {"usage": {"total_tokens": tokens}} for key in ["one", "two"]},
        )
    save(fast, "predicted", {"one": {"Paris": 1}})
    zero = {"set_P": 0, "set_recall": 0, "set_F": 0}
    save(fast, "metrics", {"one": zero, "average": zero})
    result = subprocess.run(
        [sys.executable, CLI, "compare", run, fast, slow],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert (
        "0/2 (0.0%) | -50.0 | 1/2 | 0.000 | -1.000 | 14 | -6 | 2.000 | -1.000"
        in result.stdout
    )
    assert (
        "1/2 (50.0%) | +0.0 | 1/2 | 1.000 | +0.000 | 24 | +4 | 5.000 | +2.000"
        in result.stdout
    )

    assert "| New | HIT | RESULT_MISMATCH | 1 | one |" in result.stdout
    assert (
        result.stdout.count(
            "| Persistent | ENDPOINT_ERROR | ENDPOINT_ERROR | 1 | two |"
        )
        == 2
    )
    assert (
        "Resolved: 0 · New: 0 · Persistent: 1 · Changed: 0 · Hits in both: 1"
        in result.stdout
    )


def test_compare_groups_resolved_questions_and_handles_perfect_runs(run, tmp_path):
    perfect = shutil.copytree(run, tmp_path / "perfect")
    answers = {"two": {"Paris": 1}, "one": {"Berlin": 1}}
    save(perfect, "errors", {})
    save(perfect, "reference", answers)
    save(perfect, "predicted", answers)
    scores = read(perfect, "metrics")
    save(perfect, "metrics", dict(scores, two=scores["one"]))
    save(
        run,
        "errors",
        {key: {"stage": "prediction", "error": "HTTP 502"} for key in answers},
    )
    save(run, "reference", {})
    save(run, "predicted", {})
    result = compare([run, perfect])
    assert "| Resolved | ENDPOINT_ERROR | HIT | 2 | one, two |" in result
    assert (
        "Resolved: 2 · New: 0 · Persistent: 0 · Changed: 0 · Hits in both: 0" in result
    )
    same = shutil.copytree(perfect, tmp_path / "same")
    result = compare([perfect, same])
    assert "Hits in both: 2" in result
    assert "| Status |" not in result


def test_compare_incomplete_measurements(run, tmp_path):
    other = shutil.copytree(run, tmp_path / "other")
    save(other, "run", dict(read(other, "run"), scoring_error="Unavailable"))
    save(other, "responses", {"one": {"usage": {"total_tokens": 1}}})
    assert "0/2 | n/a | n/a | n/a | n/a |" in compare([run, other])


@pytest.mark.parametrize(
    "field", ["endpoint", "benchmark_sha256", "split", "language", "benchmark"]
)
def test_compare_requires_matching_inputs(run, tmp_path, field):
    other = shutil.copytree(run, tmp_path / "other")
    save(other, "run", {**read(other, "run"), field: "different"})
    with pytest.raises(ValueError, match="different benchmark"):
        compare([run, other])


def test_compare_groups_by_graph(run, tmp_path):
    other = shutil.copytree(run, tmp_path / "other")
    save(other, "run", dict(read(other, "run"), graph="wikidata"))
    with pytest.raises(ValueError, match="at least two"):
        compare([run, other])
    with pytest.raises(ValueError, match="Duplicate"):
        compare([run, run])
    db = shutil.copytree(run, tmp_path / "db")
    wd = shutil.copytree(other, tmp_path / "wd")
    result = compare([run, other, db, wd])
    assert result.count("(baseline)") == 2
    assert "## dbpedia" in result and "## wikidata" in result


def history(cli, *args):
    return subprocess.run(
        [sys.executable, "-B", cli, "experiments", "list", *args],
        capture_output=True,
        text=True,
        check=True,
        env={},
    )


def test_history_discovers_new_runs_without_config_or_index(run, tmp_path):
    cli = tmp_path / "cli.py"
    shutil.copy(CLI, cli)
    shutil.copy(CLI.with_name("report.py"), tmp_path)
    root = tmp_path / "results"
    assert "No readable experiments" in history(cli).stdout
    assert not root.exists()
    runs = root / "sample/dbpedia/runs"
    old = shutil.copytree(run, runs / "z-old")
    save(old, "run", dict(read(old, "run"), started_utc="2026-01-01T10:00:00+00:00"))
    assert "z-old" in history(cli).stdout
    new = shutil.copytree(run, runs / "a-new")
    save(new, "run", dict(read(new, "run"), started_utc="2026-01-02T10:00:00+00:00"))
    save(
        new,
        "responses",
        {key: {"usage": {"total_tokens": 15}} for key in ["one", "two"]},
    )
    output = history(cli).stdout
    assert output.index("a-new") < output.index("z-old")
    assert (
        "dbpedia | sample/test/de | demo | 1/2 (50.0%) | 1/2 | 1.000 | 30 | 3.000"
        in output
    )
    assert "1.000 | n/a | 3.000" in output


def test_history_keeps_retry_after_parent_and_warns_on_broken_run(run, tmp_path):
    runs = tmp_path / "sample/dbpedia/runs"
    original = shutil.copytree(run, runs / "original")
    retry = shutil.copytree(run, original / "retry-one")
    save(retry, "run", dict(read(run, "run"), source="original", retry_seconds=2))
    broken = runs / "broken"
    broken.mkdir()
    (broken / "run.json").write_text("{")
    result = history(CLI, "--results-dir", tmp_path)
    assert "Skipping sample/dbpedia/runs/broken" in result.stderr
    assert result.stdout.index(
        "3.000 | sample/dbpedia/runs/original |"
    ) < result.stdout.index("5.000 | sample/dbpedia/runs/original/retry-one (retry)")
    assert len(result.stdout.splitlines()) == 4


@pytest.mark.parametrize(
    ("stage", "message", "expected"),
    [
        ("validation", "Invalid SPARQL syntax.", "SYNTAX_ERROR"),
        ("validation", "Invalid SPARQL: syntax error (1:12).", "SYNTAX_ERROR"),
        ("validation", "Invalid SPARQL: undeclared prefix (1:12).", "UNDEFINED_PREFIX"),
        ("validation", "SERVICE and FROM are not allowed.", "FORBIDDEN_OPERATION"),
        ("validation", "Expected a SELECT query.", "FORBIDDEN_OPERATION"),
        ("validation", "Invalid input.", "VALIDATION_ERROR"),
        ("extraction", "Multiple blocks.", "EXTRACTION_ERROR"),
        ("generation", "OpenRouter request failed (HTTP 401).", "GENERATION_ERROR"),
        ("generation", "TimeoutError", "TIMEOUT"),
        ("reference", "text2sparql query timed out.", "TIMEOUT"),
        ("prediction", "text2sparql query failed (HTTP 502).", "ENDPOINT_ERROR"),
        ("prediction", "text2sparql query failed (HTTP 429).", "RATE_LIMIT"),
        ("reference", "KeyError", "EXECUTION_ERROR"),
        ("other", "Unknown", "UNKNOWN_ERROR"),
    ],
)
def test_error_category(stage, message, expected):
    assert error_category({"stage": stage, "error": message}) == expected


def test_error_analysis_counts_each_miss_once(run):
    assert "| ENDPOINT_ERROR | 1 | two |" in report([run])
    save(run, "errors", {})
    scores = read(run, "metrics")
    save(run, "metrics", dict(scores, two=scores["one"]))
    answers = {"one": {"Berlin": 1}, "two": {"Paris": 1}}
    save(run, "reference", answers)
    save(run, "predicted", answers)
    assert "### Error analysis" not in report([run])
    save(run, "predicted", {"one": {}, "two": {}})
    assert "| EMPTY_RESULT | 2 | one, two |" in report([run])
    save(run, "reference", {"one": {}, "two": {"Paris": 1}})
    result = report([run])
    assert "| EMPTY_REFERENCE | 1 | one |" in result
    assert "| EMPTY_RESULT | 1 | two |" in result


def test_model_cost_requires_complete_coverage(run):
    save(run, "responses", {"one": {"cost_credits": 0.1}})
    assert "Total model cost (credits): n/a" in report([run])
    save(run, "responses", {"one": {"cost_credits": 0.1}, "two": {"cost_credits": 0.2}})
    assert "Total model cost (credits): 0.3\n" in report([run])
