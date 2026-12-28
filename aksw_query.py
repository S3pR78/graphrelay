"""Run the AKSW query command in the client's own Python environment."""

from urllib.error import HTTPError

from SPARQLWrapper import JSON, SPARQLWrapper
from text2sparql_client.commands import query

AGENT = "GraphRelay/0.1.0 (https://github.com/S3pR78/graphrelay)"


def fetch(sparql, endpoint):
    client = SPARQLWrapper(endpoint, agent=AGENT)
    client.setTimeout(60)
    client.setQuery(sparql)
    client.setReturnFormat(JSON)
    return client.query().convert()


if __name__ == "__main__":
    # AKSW 2.1.0 has no user-agent option and normally hides request failures.
    # Only replace the transport in this isolated process, never the scoring.
    query.get_json = fetch
    try:
        query.query_command()
    except HTTPError as error:
        raise SystemExit(f"HTTP Error {error.code}") from None
