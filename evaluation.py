"""Run an AKSW benchmark using GraphRelay prompts or saved predictions."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path

import yaml
from graphrelay_core import extract_query, validate_query
from pyparsing import ParseBaseException, ParseResults
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

from report import build_reports


@contextmanager
def measure(times, stage):
    """Record elapsed time even if a stage raises an exception."""
    start = time.monotonic()
    try:
        yield
    finally:
        times[f"{stage}_seconds"] = round(time.monotonic() - start, 6)


def check_query(text):
    """Only send read-only queries without external datasets or federation."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a non-empty SPARQL query.")
    validate_query(text)
    # Keep the existing AST checks for query type, datasets and federation.
    try:
        tree = parseQuery(text)
    except (ParseBaseException, RecursionError, IndexError) as error:
        raise ValueError("Invalid SPARQL syntax.") from error
    if tree[1].name != "SelectQuery":
        raise ValueError("Expected a SELECT query.")

    def check(node):
        if isinstance(node, CompValue):
            if node.name in {"ServiceGraphPattern", "DatasetClause"}:
                raise ValueError("SERVICE and FROM are not allowed.")
            for child in node.values():
                check(child)
        elif isinstance(node, (ParseResults, list, tuple)):
            for child in node:
                check(child)

    check(tree)


def load_benchmark(args, config, root):
    for name in (args.benchmark, args.split, args.graph):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
            raise ValueError(f"Invalid benchmark, graph or split name: {name!r}.")
    if not re.fullmatch("[a-z]{2}", args.language):
        raise ValueError("Expected a two-letter language code, e.g. de.")
    try:
        path = config["benchmarks"][args.benchmark][args.split][args.graph]
    except (KeyError, TypeError):
        raise ValueError(
            "No benchmark mapping for this benchmark, split and graph."
        ) from None
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Invalid benchmark path.")
    content = (root / path).read_bytes()
    try:
        data = yaml.safe_load(content)
        prefix = data["dataset"]["prefix"]
        questions = data["questions"]
        if (
            not isinstance(prefix, str)
            or not prefix.strip()
            or not isinstance(questions, list)
            or not questions
        ):
            raise ValueError("Expected a dataset prefix and a non-empty question list.")
        cases = {}
        for q in questions:
            key = f"{prefix}:{q['id']}-{args.language}"
            if type(q["id"]) is not int or key in cases:
                raise ValueError("Question IDs must be unique integers.")
            text = q["question"].get(args.language)
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{key}: missing question in '{args.language}'.")
            if "RESULT_ORDER_MATTERS" in q.get("features", []):
                raise ValueError(f"{key}: ranked results are not supported yet.")
            check_query(q["query"]["sparql"])
            cases[key] = q
    except (yaml.YAMLError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"Invalid AKSW benchmark: {path}") from error
    return data["dataset"], cases, hashlib.sha256(content).hexdigest()


def load_answers(path, cases):
    if not path:
        return {}
    items = json.loads(path.read_text(encoding="utf-8"))
    answers = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("query"), str):
            raise ValueError("Expected answers with qname and query.")
        key = item.get("qname")
        if not isinstance(key, str) or key not in cases or key in answers:
            raise ValueError("Unexpected or duplicate qname in answers.")
        answers[key] = item["query"]
    if answers.keys() != cases.keys():
        raise ValueError(
            "Answers must match all selected question IDs and the language."
        )
    return answers


def aksw(*args):
    executable = shutil.which("text2sparql")
    if not executable:
        raise RuntimeError("Install text2sparql-client==2.1.0 (see README).")
    # uv tool installs the client with its own interpreter and dependencies.
    python = Path(executable).resolve().with_name("python")
    if not python.is_file():
        raise RuntimeError("Install the AKSW client with uv tool (see README).")
    command = [executable, *args]
    if args[0] == "query":
        command = [python, Path(__file__).with_name("aksw_query.py"), *args[1:]]
    env = os.environ.copy()
    env.pop("OPENROUTER_API_KEY", None)
    try:
        proc = subprocess.run(
            command, env=env, text=True, capture_output=True, timeout=200
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"text2sparql {args[0]} timed out.") from None
    # AKSW 2.1.0 logs endpoint exceptions but returns an empty result and exit code 0.
    if proc.returncode or "Error:" in proc.stderr:
        status = re.search(r"HTTP Error (\d{3})", proc.stderr)
        reason = f"HTTP {status[1]}" if status else "see endpoint and input settings"
        raise RuntimeError(f"text2sparql {args[0]} failed ({reason}).")
    return proc.stdout


def save(path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def score(run, lang, predicted):
    scores = json.loads(
        aksw(
            "evaluate",
            "graphrelay",
            run / "reference.json",
            run / "predicted.json",
            "-l",
            lang,
        )
    )
    avg = scores["average"]
    if not predicted.keys() <= scores.keys():
        raise RuntimeError("AKSW returned incomplete scores.")
    save(run / "metrics.json", scores)
    print(
        f"Precision: {avg['set_P']:.3f}  Recall: {avg['set_recall']:.3f}  F1: {avg['set_F']:.3f}"
    )


def evaluate(args, config, root, make_prompt, generate):
    dataset, cases, digest = load_benchmark(args, config, root)
    saved = load_answers(args.answers, cases)
    prompts = {}
    for key, q in cases.items():
        endpoint, prompts[key] = make_prompt(q["question"][args.language])
    source = str(args.answers) if args.answers else config["model"]
    print(
        f"{args.benchmark}/{args.split} | {args.graph} | {args.language} | {len(cases)} question(s)"
    )
    print(f"Endpoint: {endpoint}")
    print(f"Source: {source}")
    if args.dry_run:
        for key, prompt in prompts.items():
            preview = extract_query(saved[key]) if saved else prompt
            if saved:
                check_query(preview)
            print(f"{key}\n{preview}")
        return

    client = aksw("--version").strip()
    if not client.startswith("text2sparql 2.1.0 "):
        raise RuntimeError("Expected text2sparql-client==2.1.0.")
    start = time.monotonic()
    now = datetime.now(timezone.utc)
    parent = root / "results" / args.benchmark / args.graph / "runs"
    parent.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=now.strftime("%Y%m%dT%H%M%SZ-"), dir=parent))
    print(f"Results: {run}", flush=True)
    info = dict(
        graph=args.graph,
        endpoint=endpoint,
        benchmark=args.benchmark,
        split=args.split,
        language=args.language,
        benchmark_sha256=digest,
        answers_file=str(args.answers) if saved else None,
        prompt_sha256=None
        if saved
        else hashlib.sha256(json.dumps(prompts, sort_keys=True).encode()).hexdigest(),
        started_utc=now.isoformat(),
        client=client,
        command=sys.argv,
        model=None if saved else config["model"],
        provider=None if saved else config["provider"],
        question_count=len(cases),
        timings={},
    )
    answers, responses, errors = [], {}, {}
    reference, predicted = {}, {}
    lang = repr([args.language])
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        one = Path(tmp) / "question.yml"
        answer = Path(tmp) / "answer.json"
        options = ["query", one, "-l", lang, "-e", endpoint]
        for i, (key, q) in enumerate(cases.items(), 1):
            print(f"[{i}/{len(cases)}] {key}", flush=True)
            times = info["timings"][key] = {}
            stage = "generation"
            try:
                if saved:
                    raw, usage, cost = saved[key], None, 0
                else:
                    with measure(times, stage):
                        response = generate(prompts[key])
                    raw, usage, cost = (
                        response.text,
                        response.usage,
                        response.cost_credits,
                    )
                    print(response.token_summary(), flush=True)
                responses[key] = {
                    "prompt": None if saved else prompts[key],
                    "response": raw,
                    "usage": usage,
                    "cost_credits": cost,
                }
                stage = "extraction"
                query = extract_query(raw)
                stage = "validation"
                with measure(times, stage):
                    check_query(query)
                row = {"qname": key, "query": query}
                answers.append(row)
                save(answer, [row])
                # Isolate each pair so a failed endpoint request cannot score as zero.
                save(one, {"dataset": dataset, "questions": [q]})
                stage = "reference"
                with measure(times, stage):
                    target = json.loads(aksw(*options))[key]
                stage = "prediction"
                with measure(times, stage):
                    result = json.loads(aksw(*options, "-a", answer))[key]
                reference[key], predicted[key] = target, result
            except (ValueError, KeyError, RuntimeError, HTTPException, OSError) as exc:
                message = (
                    str(exc)
                    if isinstance(exc, (ValueError, RuntimeError))
                    else type(exc).__name__
                )
                errors[key] = {"stage": stage, "error": message}
                print(f"{key} ({stage}): {message}", file=sys.stderr)
            if "reference_seconds" in times:
                times["endpoint_seconds"] = round(
                    times["reference_seconds"] + times.get("prediction_seconds", 0), 6
                )
            save(run / "responses.json", responses)
            save(run / "answers.json", answers)
            save(run / "errors.json", errors)
            save(run / "reference.json", reference)
            save(run / "predicted.json", predicted)
    info.update(scored=0, failed=len(errors))
    try:
        if predicted:
            score(run, lang, predicted)
            info["scored"] = len(predicted)
    except (RuntimeError, ValueError, KeyError, TypeError) as error:
        info["scoring_error"] = str(error)
        raise RuntimeError(f"Scoring failed: {error}") from error
    finally:
        info["total_seconds"] = round(time.monotonic() - start, 3)
        save(run / "run.json", info)
        try:
            markdown, analysis = build_reports([run])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"Could not build reports: {error}", file=sys.stderr)
        else:
            try:
                (run / "report.md").write_text(markdown, encoding="utf-8")
            except OSError as error:
                print(f"Could not write report.md: {error}", file=sys.stderr)
            try:
                save(run / "error_analysis.json", analysis)
            except OSError as error:
                print(f"Could not write error_analysis.json: {error}", file=sys.stderr)
        print(
            f"Scored: {info['scored']}/{len(cases)} | Failed: {len(errors)} | {info['total_seconds']}s"
        )
    if errors:
        raise RuntimeError("Incomplete evaluation. See errors.json.")
