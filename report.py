"""Build Markdown reports from local GraphRelay evaluation files."""

import argparse
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


def read(folder, name):
    path = folder / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def token_counts(usage):
    return [
        (usage or {}).get(key)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
    ]


def cell(value):
    return "n/a" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


@dataclass
class Summary:
    run: dict
    source: Path
    snapshot: Path
    hits: int
    scored: int
    f1: float | None
    tokens: int | None
    seconds: float
    issues: dict[str, list[str]]

    def error_analysis(self):
        return {
            "run_id": self.source.name,
            "retry_id": self.snapshot.name if self.snapshot != self.source else None,
            "graph": self.run["graph"],
            "benchmark": self.run["benchmark"],
            "split": self.run["split"],
            "language": self.run["language"],
            "model": self.run["model"],
            "question_count": self.run["question_count"],
            "hits": self.hits,
            "misses": self.run["question_count"] - self.hits,
            "scored": self.scored,
            "scoring_failed": bool(self.run.get("scoring_error")),
            "categories": {
                name: {"count": len(ids), "question_ids": ids}
                for name, ids in sorted(self.issues.items())
            },
        }

    @property
    def rate(self):
        return self.hits / self.run["question_count"]


def error_category(error):
    """Classify saved diagnostics without executing the query again."""
    stage, message = error["stage"], error["error"]
    if stage == "validation":
        if "undeclared prefix" in message:
            return "UNDEFINED_PREFIX"
        if message.startswith(
            ("Invalid SPARQL syntax", "Invalid SPARQL: syntax error")
        ):
            return "SYNTAX_ERROR"
        if message in ("SERVICE and FROM are not allowed.", "Expected a SELECT query."):
            return "FORBIDDEN_OPERATION"
        return "VALIDATION_ERROR"
    if stage == "extraction":
        return "EXTRACTION_ERROR"
    if stage in ("generation", "reference", "prediction"):
        if "HTTP 429" in message:
            return "RATE_LIMIT"
        if message == "TimeoutError" or "timed out" in message:
            return "TIMEOUT"
        if stage == "generation":
            return "GENERATION_ERROR"
        if "HTTP " in message:
            return "ENDPOINT_ERROR"
        return "EXECUTION_ERROR"
    return "UNKNOWN_ERROR"


def performance_table(run, responses):
    lines = [
        "### Model cost and timings",
        "",
        "| Question | Cost (credits) | Generation (s) | Validation (s) | Reference (s) | Prediction (s) | Endpoint total (s) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    costs = []
    for key, times in run["timings"].items():
        cost = responses.get(key, {}).get("cost_credits")
        if cost is not None:
            costs.append(Decimal(str(cost)))
        endpoint = times.get("endpoint_seconds")
        if (
            endpoint is None
            and "reference_seconds" in times
            and "prediction_seconds" in times
        ):
            endpoint = times["reference_seconds"] + times["prediction_seconds"]
        durations = [
            times.get(f"{stage}_seconds")
            for stage in ("generation", "validation", "reference", "prediction")
        ]
        durations.append(endpoint)
        row = [
            key,
            cost,
            *(f"{value:.6f}" if value is not None else None for value in durations),
        ]
        lines.append("| " + " | ".join(map(cell, row)) + " |")
    total = format(sum(costs), "f") if len(costs) == run["question_count"] else "n/a"
    lines.extend(["", f"Total model cost (credits): {total}"])
    return lines


def section(folder, *, details=True):
    run = read(folder, "run")
    source = folder
    retry = 0
    if "retry_seconds" in run:
        # A retry snapshot contains merged scores but inherits the original prompts.
        source = folder.parent
        original = read(source, "run")
        if Path(run["source"]).name != source.name or any(
            run[field] != original[field]
            for field in ("model", "endpoint", "benchmark_sha256")
        ):
            raise ValueError(f"Retry does not match its parent run: {folder}")
        retry = run["retry_seconds"]
        run = original

    refs = read(folder, "reference")
    predictions = read(folder, "predicted")
    errors = read(folder, "errors")
    responses = read(source, "responses")
    keys = run["timings"].keys()
    count = run["question_count"]
    if (
        not count
        or len(keys) != count
        or refs.keys() != predictions.keys()
        or predictions.keys() & errors.keys()
        or predictions.keys() | errors.keys() != keys
        or not responses.keys() <= keys
    ):
        raise ValueError(f"Inconsistent question IDs or counts in {folder}")
    scores = {}
    if predictions and not run.get("scoring_error"):
        scores = read(folder, "metrics")
        if scores.keys() != predictions.keys() | {"average"}:
            raise ValueError(f"Inconsistent metric IDs in {folder}")

    issues = {}
    hits = empty = 0
    rows = []
    counts = []
    for key in keys:
        tokens = token_counts(responses.get(key, {}).get("usage"))
        counts.append(tokens)
        if key in errors:
            error = errors[key]
            category = error_category(error)
            outcome = f"{error['stage']} — {error['error']}"
        elif not refs[key]:
            outcome = "Empty reference"
            category = "EMPTY_REFERENCE"
        elif not predictions[key]:
            outcome = "Empty prediction"
            category = "EMPTY_RESULT"
            empty += 1
        elif set(predictions[key]) == set(refs[key]):
            outcome = "Hit"
            category = None
            hits += 1
        else:
            outcome = "Mismatch"
            category = "RESULT_MISMATCH"
        if category:
            issues.setdefault(category, []).append(key)
        if not details:
            continue
        f1 = f"{scores[key]['set_F']:.3f}" if key in scores else "n/a"
        rows.append("| " + " | ".join(map(cell, [key, outcome, f1, *tokens])) + " |")

    seconds = run["total_seconds"] + retry
    totals = [sum(col) if None not in col else None for col in zip(*counts)]
    summary = Summary(
        run,
        source.resolve(),
        folder.resolve(),
        hits,
        len(scores) - 1 if scores else 0,
        scores["average"]["set_F"] if scores else None,
        totals[-1],
        seconds,
        issues,
    )
    if not details:
        return "", summary

    timing = f"{seconds:.3f} s"
    if retry:
        timing += f" ({run['total_seconds']:.3f} s original + {retry:.3f} s retry)"
    lines = [
        f"## {cell(run['graph'])} · {cell(run['benchmark'])}/{cell(run['split'])} · {run['language']}",
        "",
        f"Model: {cell(run['model'] or 'saved answers')} · Run: `{source.name}`",
        "",
        f"**Exact matches: {hits}/{count} ({hits / count:.1%})** · Scored: {len(scores) - 1 if scores else 0}/{count} · "
        f"Empty predictions: {empty} · Errors: {len(errors)}",
        "",
    ]
    if scores:
        avg = scores["average"]
        lines.append(
            f"Precision: {avg['set_P']:.3f} · Recall: {avg['set_recall']:.3f} · F1: {avg['set_F']:.3f}"
        )
    else:
        lines.append(
            "Scores unavailable. "
            + cell(run.get("scoring_error", "No completed pairs."))
        )
    lines.extend(
        [
            "",
            f"Runtime: {timing} · Tokens (input / output / total): "
            + " / ".join(map(cell, totals)),
            "",
            "| Question | Outcome | F1 | Input | Output | Total |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
            *rows,
        ]
    )
    lines.extend(["", *performance_table(run, responses)])
    if source != folder:
        lines.extend(
            [
                "",
                "Per-question measurements cover the original run only. Retry time is included in overall runtime.",
            ]
        )
    if issues:
        lines.extend(
            [
                "",
                "### Error analysis",
                "",
                "| Category | Count | Question IDs |",
                "| --- | ---: | --- |",
            ]
        )
        for name, ids in sorted(
            issues.items(), key=lambda pair: (-len(pair[1]), pair[0])
        ):
            lines.append(f"| {name} | {len(ids)} | {', '.join(map(cell, ids))} |")
    return "\n".join(lines), summary


def report(folders):
    return build_reports(folders)[0]


def build_reports(folders):
    """Build Markdown and machine-readable diagnostics from the same snapshots."""
    sections = []
    analyses = []
    hits = count = 0
    seconds = 0.0
    seen = set()
    for folder in folders:
        body, summary = section(folder)
        source = summary.source
        if source in seen:
            raise ValueError(f"Choose one snapshot per run: {source.name}")
        seen.add(source)
        sections.append(body)
        analyses.append(summary.error_analysis())
        hits += summary.hits
        count += summary.run["question_count"]
        seconds += summary.seconds
    markdown = (
        "\n\n".join(
            [
                "# GraphRelay evaluation",
                f"**{hits}/{count} exact matches ({hits / count:.1%})** · Total runtime: {seconds:.3f} s",
                "Exact matches require equal nonempty answer sets. All questions count toward the hit rate. "
                "Precision, recall and F1 cover scored pairs only. Token totals require complete counts.",
                *sections,
            ]
        )
        + "\n"
    )
    return markdown, {"schema_version": 1, "runs": analyses}


def delta(value, baseline, fmt):
    if value is None or baseline is None:
        return "n/a"
    return f"{value - baseline:{fmt}}"


def errors_by_question(summary):
    return {key: name for name, ids in summary.issues.items() for key in ids}


def error_changes(baseline, variant, label):
    """Compare every missed question once, including changes between categories."""
    current = errors_by_question(variant)
    counts = {"Resolved": 0, "New": 0, "Persistent": 0, "Changed": 0}
    transitions = {}
    affected = baseline.keys() | current.keys()
    for key in sorted(affected):
        before = baseline.get(key, "HIT")
        after = current.get(key, "HIT")
        if after == "HIT":
            status = "Resolved"
        elif before == "HIT":
            status = "New"
        elif before == after:
            status = "Persistent"
        else:
            status = "Changed"
        counts[status] += 1
        transitions.setdefault((status, before, after), []).append(key)

    counts["Hits in both"] = variant.run["question_count"] - len(affected)
    lines = [
        "",
        f"### Error changes · {cell(label)}",
        "",
        " · ".join(f"{name}: {count}" for name, count in counts.items()),
    ]
    if transitions:
        lines.extend(
            [
                "",
                "| Status | Baseline | Variant | Count | Question IDs |",
                "| --- | --- | --- | ---: | --- |",
            ]
        )
        for (status, before, after), ids in transitions.items():
            lines.append(
                f"| {status} | {before} | {after} | {len(ids)} | {', '.join(map(cell, ids))} |"
            )
    return lines


def comparison_table(group):
    base = group[0]
    run = base.run
    graph = run["graph"]
    if len(group) < 2:
        raise ValueError(f"{graph}: provide at least two snapshots per graph")
    fields = ("benchmark", "split", "language", "endpoint", "benchmark_sha256")
    for item in group:
        if any(not run[key] or item.run[key] != run[key] for key in fields) or (
            item.run["timings"].keys() != run["timings"].keys()
        ):
            raise ValueError(
                f"{graph}: different benchmark, language, endpoint or question IDs"
            )
    lines = [
        f"## {cell(graph)} · {cell(run['benchmark'])}/{cell(run['split'])} · {cell(run['language'])}",
        "",
        "| Run | Model | Hit rate | Δ pp | Scored | F1 | Δ F1 | Tokens | Δ tokens | Time (s) | Δ s |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    n = run["question_count"]
    baseline_errors = errors_by_question(base)
    details = []
    for item in group:
        label = item.source.name
        if item.source != item.snapshot:
            label += f"/{item.snapshot.name} (retry)"
        if item is base:
            label += " (baseline)"
        changes = ["—"] * 4
        if item is not base:
            details.extend(error_changes(baseline_errors, item, label))
            changes = [
                delta(100 * item.rate, 100 * base.rate, "+.1f"),
                delta(item.f1, base.f1, "+.3f"),
                delta(item.tokens, base.tokens, "+d"),
                delta(item.seconds, base.seconds, "+.3f"),
            ]
        row = [
            label,
            item.run["model"] or "saved answers",
            f"{item.hits}/{n} ({item.rate:.1%})",
            changes[0],
            f"{item.scored}/{n}",
            f"{item.f1:.3f}" if item.f1 is not None else None,
            changes[1],
            item.tokens,
            changes[2],
            f"{item.seconds:.3f}",
            changes[3],
        ]
        lines.append("| " + " | ".join(map(cell, row)) + " |")
    return "\n".join(lines + details)


def compare(folders):
    groups = {}
    seen = set()
    for folder in folders:
        _, summary = section(folder, details=False)
        if summary.snapshot in seen:
            raise ValueError(f"Duplicate snapshot: {folder}")
        seen.add(summary.snapshot)
        groups.setdefault(summary.run["graph"], []).append(summary)
    if not groups:
        raise ValueError("Provide at least two runs")
    return (
        "\n\n".join(
            [
                "# GraphRelay experiment comparison",
                "Changes are relative to the first row per graph. Hit rate uses all questions "
                "and changes are in percentage points (pp). F1 covers scored pairs only. "
                "Missing scores or incomplete token totals appear as n/a.",
                "Positive time and token changes mean more usage. Saved answers exclude generation time. "
                "Retries include the original runtime and reuse its responses.",
                *(comparison_table(group) for group in groups.values()),
            ]
        )
        + "\n"
    )


def main(args, *, compare_runs=False):
    command = "compare" if compare_runs else "report"
    description = (
        "Compare saved runs against the first run per graph."
        if compare_runs
        else __doc__
    )
    parser = argparse.ArgumentParser(prog=f"cli.py {command}", description=description)
    parser.add_argument("runs", type=Path, nargs="+", help="Saved evaluation directory")
    if not compare_runs:
        parser.add_argument(
            "--errors-json",
            action="store_true",
            help="Print error analysis as JSON instead of Markdown.",
        )
    options = parser.parse_args(args)
    try:
        if compare_runs:
            print(compare(options.runs), end="")
        elif options.errors_json:
            _, analysis = build_reports(options.runs)
            print(json.dumps(analysis, ensure_ascii=False, indent=2))
        else:
            print(report(options.runs), end="")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f"Cannot read evaluation: {error}")


def experiments(args):
    parser = argparse.ArgumentParser(
        prog="cli.py experiments", description="List local evaluation runs offline."
    )
    parser.add_argument("action", choices=["list"])
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path(__file__).with_name("results"),
        help="Results directory (default: results next to cli.py)",
    )
    root = parser.parse_args(args).results_dir
    if root.exists() and not root.is_dir():
        parser.error(f"Not a directory: {root}")

    rows = []
    for path in sorted(root.glob("*/*/runs/*/**/run.json")):
        folder = path.parent
        relative = folder.relative_to(root)
        try:
            _, item = section(folder, details=False)
            run = item.run
            started = str(run.get("started_utc") or "")
            count = run["question_count"]
            retry = item.source != item.snapshot
            row = [
                started[:19].replace("T", " ") or None,
                run["graph"],
                f"{run['benchmark']}/{run['split']}/{run['language']}",
                run["model"] or "saved answers",
                f"{item.hits}/{count} ({item.rate:.1%})",
                f"{item.scored}/{count}",
                f"{item.f1:.3f}" if item.f1 is not None else None,
                item.tokens,
                f"{item.seconds:.3f}",
                f"{relative} (retry)" if retry else relative,
            ]
            rows.append(
                (
                    started,
                    str(item.source),
                    not retry,
                    "| " + " | ".join(map(cell, row)) + " |",
                )
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"Skipping {relative}: {error}", file=sys.stderr)

    if not rows:
        print(f"No readable experiments found in {root}.")
        return
    print(
        "| Started (UTC) | Graph | Benchmark/split/lang | Model | Hit rate | Scored | F1 | Tokens | Time (s) | Run |"
    )
    print("| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for *_, row in sorted(rows, key=lambda entry: entry[:3], reverse=True):
        print(row)
