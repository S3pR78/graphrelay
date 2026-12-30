"""Render ask results locally without requesting labels or calling a model."""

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
