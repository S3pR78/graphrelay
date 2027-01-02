"""Validate and execute a single SPARQL SELECT query."""

import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlencode, urlsplit

from graphrelay_core import validate_query
from pyparsing import ParseBaseException, ParseResults
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue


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


def health_query(graph: dict) -> str:
    query = graph.get("health_query")
    if not isinstance(query, str) or not query.strip():
        raise ValueError(
            "Configure a SELECT health_query for this graph in config.toml."
        )
    return query


def check_endpoint(endpoint: str, query: str) -> None:
    """Require a graph-specific witness, even if the server responds with HTTP 200."""
    try:
        result = execute_query(endpoint, query, timeout=15)
    except RuntimeError as error:
        raise RuntimeError(f"Endpoint health check failed: {error}") from error
    rows = result["results"]["bindings"]
    items = (row["item"] for row in rows if "item" in row)
    if not any(item["type"] == "uri" and item["value"].strip() for item in items):
        raise RuntimeError("Endpoint health check failed: no resource bound to ?item.")


def execute_query(
    endpoint: str, query: str, *, timeout: float = 60, timings: dict | None = None
) -> dict:
    """Return SPARQL Results JSON, preserving typed bindings and empty result sets."""
    start = monotonic()
    check_query(query)
    if timings is not None:
        timings["validation_seconds"] = round(monotonic() - start, 6)
    start = monotonic()
    url = urlsplit(endpoint)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
    ):
        raise ValueError("Invalid SPARQL endpoint.")
    connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
    path = url.path or "/"
    params = urlencode({"query": query})
    target = path + "?" + "&".join(filter(None, (url.query, params)))
    headers = {
        "Accept": "application/sparql-results+json",
        "User-Agent": "GraphRelay/0.1.0 (https://github.com/S3pR78/graphrelay)",
    }
    try:
        with closing(connection(url.hostname, url.port, timeout=timeout)) as client:
            client.request("GET", target, headers=headers)
            response = client.getresponse()
            if response.status != 200:
                raise RuntimeError(f"SPARQL endpoint returned HTTP {response.status}.")
            data = json.load(response)
    except TimeoutError:
        raise RuntimeError("SPARQL endpoint timed out.") from None
    except (HTTPException, OSError):
        raise RuntimeError("Could not reach the SPARQL endpoint.") from None
    except ValueError:
        raise RuntimeError("SPARQL endpoint returned invalid JSON.") from None

    if not (
        isinstance(data, dict)
        and isinstance(data.get("head"), dict)
        and isinstance(data["head"].get("vars"), list)
        and all(isinstance(var, str) for var in data["head"]["vars"])
        and isinstance(data.get("results"), dict)
        and isinstance(data["results"].get("bindings"), list)
        and all(
            isinstance(row, dict)
            and all(
                name in data["head"]["vars"]
                and isinstance(term, dict)
                and isinstance(term.get("type"), str)
                and isinstance(term.get("value"), str)
                for name, term in row.items()
            )
            for row in data["results"]["bindings"]
        )
    ):
        raise RuntimeError("Expected SPARQL SELECT results.")
    if timings is not None:
        timings["endpoint_seconds"] = round(monotonic() - start, 6)
    return data
