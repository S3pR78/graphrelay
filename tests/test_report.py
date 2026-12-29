import json
import subprocess
import sys
from pathlib import Path

import pytest

from report import report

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
    assert "n/a / n/a / n/a" in result.stdout
    with pytest.raises(ValueError, match="one snapshot"):
        report([run, retry])


def test_reject_inconsistent_results(run):
    save(run, "reference", {"another": {"Berlin": 1}})
    with pytest.raises(ValueError, match="Inconsistent"):
        report([run])
