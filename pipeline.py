"""Turn one natural-language question into a validated SPARQL result."""

from time import monotonic

from graphrelay_core import extract_query

from executor import execute_query


def ask(question: str, *, make_prompt, generate) -> dict:
    """Use the supplied graph prompt builder and model client once each."""
    if not question.strip():
        raise ValueError("Expected a non-empty question.")
    started = monotonic()
    endpoint, prompt = make_prompt(question)
    begin = monotonic()
    response = generate(prompt)
    timings = {"generation_seconds": round(monotonic() - begin, 6)}
    try:
        query = extract_query(response.text)
        result = execute_query(endpoint, query, timings=timings)
    except (ValueError, RuntimeError) as error:
        raise RuntimeError(f"{error} {response.token_summary()}") from error
    timings["total_seconds"] = round(monotonic() - started, 6)
    return {
        "question": question,
        "query": query,
        "result": result,
        "usage": response.usage,
        "cost_credits": response.cost_credits,
        "timings": timings,
    }
