"""Build Markdown reports from local GraphRelay evaluation files."""

import argparse
import json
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


def section(folder):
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

    hits = empty = 0
    rows = []
    counts = []
    for key in keys:
        tokens = token_counts(responses.get(key, {}).get("usage"))
        counts.append(tokens)
        if key in errors:
            error = errors[key]
            outcome = f"{error['stage']} — {error['error']}"
        elif not refs[key]:
            outcome = "Empty reference"
        elif not predictions[key]:
            outcome = "Empty prediction"
            empty += 1
        elif set(predictions[key]) == set(refs[key]):
            outcome = "Hit"
            hits += 1
        else:
            outcome = "Mismatch"
        f1 = f"{scores[key]['set_F']:.3f}" if key in scores else "n/a"
        rows.append("| " + " | ".join(map(cell, [key, outcome, f1, *tokens])) + " |")

    seconds = run["total_seconds"] + retry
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
    totals = [sum(col) if None not in col else "n/a" for col in zip(*counts)]
    lines.extend(
        [
            "",
            f"Runtime: {timing} · Tokens (input / output / total): "
            + " / ".join(map(str, totals)),
            "",
            "| Question | Outcome | F1 | Input | Output | Total |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
            *rows,
        ]
    )
    return "\n".join(lines), hits, count, seconds, source.resolve()


def report(folders):
    sections = []
    hits = count = 0
    seconds = 0.0
    seen = set()
    for folder in folders:
        body, matched, questions, elapsed, source = section(folder)
        if source in seen:
            raise ValueError(f"Choose one snapshot per run: {source.name}")
        seen.add(source)
        sections.append(body)
        hits += matched
        count += questions
        seconds += elapsed
    return (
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


def main(args):
    parser = argparse.ArgumentParser(prog="cli.py report", description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+", help="Saved evaluation directory")
    options = parser.parse_args(args)
    try:
        print(report(options.runs), end="")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f"Cannot read evaluation: {error}")
