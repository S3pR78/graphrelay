"""Render ask results locally without requesting labels or calling a model."""

import sys
from http.client import HTTPException
from urllib.parse import unquote


def clean(text):
    return "".join(char if char.isprintable() else " " for char in text)


def display_value(term):
    if term is None:
        return "—"
    value = term["value"]
    if term["type"] == "uri" and value.startswith(
        (
            "http://dbpedia.org/resource/",
            "https://dbpedia.org/resource/",
            "http://www.wikidata.org/entity/",
            "https://www.wikidata.org/entity/",
        )
    ):
        label = unquote(value.rsplit("/", 1)[-1]).replace("_", " ")
        return f"{clean(label)}  ({clean(value)})"
    return clean(value) or '""'


def format_answer(data):
    result = data["result"]
    columns = result["head"]["vars"]
    rows = result["results"]["bindings"]
    lines = [clean(data["question"]), ""]
    if not rows:
        lines.append("No results.")
    for index, row in enumerate(rows, 1):
        if len(rows) > 1:
            lines.append(f"Result {index} of {len(rows)}")
        for name in columns:
            lines.append(f"  {clean(name)}: {display_value(row.get(name))}")
        if not columns:
            lines.append("  (no bound variables)")
    lines.extend(
        [
            "",
            f"Graph: {clean(data['graph'])}   Model: {clean(data['model'])}",
            "",
            "SPARQL",
        ]
    )
    lines.extend("  " + clean(line) for line in data["query"].strip().splitlines())
    usage = data["usage"] or {}
    cost = data["cost_credits"]
    times = data["timings"]

    def tokens(key):
        value = usage.get(key)
        return "n/a" if value is None else value

    lines.extend(
        [
            "",
            f"Tokens: {tokens('total_tokens')} ({tokens('prompt_tokens')} in, {tokens('completion_tokens')} out)",
            "Cost: n/a" if cost is None else f"Cost: {cost} credits",
            f"Time: {times['total_seconds']:.3f} s total",
            f"  Generation {times['generation_seconds']:.3f} s  |  Validation {times['validation_seconds']:.3f} s  |  Endpoint {times['endpoint_seconds']:.3f} s",
        ]
    )
    return "\n".join(lines)


def chat(graph, graphs, build_prompt, answer_question, *, dry_run=False):
    """Keep the selected graph across turns without sending conversation history."""
    print("GraphRelay chat | /help for commands | /exit to quit")
    print(
        "Dry run: no requests." if dry_run else "Each question may use model credits."
    )
    try:
        while True:
            text = input(f"GraphRelay [{clean(graph)}] > ").strip()
            if not text:
                continue
            try:
                if text == "/exit":
                    return
                if text == "/help":
                    print("/graph [name]  Show or switch graphs")
                    print("/exit          End this session")
                    print(
                        "Ask one complete question per line. Previous turns are not sent."
                    )
                    continue
                if text.startswith("/"):
                    parts = text.split()
                    if parts == ["/graph"]:
                        print(
                            f"Current: {clean(graph)} | Available: {clean(', '.join(graphs))}"
                        )
                    elif parts[0] == "/graph" and len(parts) == 2:
                        build_prompt(graphs, parts[1], "")
                        graph = parts[1]
                        print(f"Switched to {clean(graph)}.")
                    else:
                        print(
                            "Unknown command or invalid arguments. Type /help.",
                            file=sys.stderr,
                        )
                    continue
                if dry_run:
                    endpoint, prompt = build_prompt(graphs, graph, text)
                    print(f"Endpoint: {endpoint}\n{prompt}")
                else:
                    print(format_answer(answer_question(graph, text)))
            except (ValueError, RuntimeError) as error:
                print(clean(str(error)), file=sys.stderr)
            except (OSError, HTTPException):
                print(
                    "Could not reach OpenRouter. Check your connection and retry.",
                    file=sys.stderr,
                )
    except (EOFError, KeyboardInterrupt):
        print()
