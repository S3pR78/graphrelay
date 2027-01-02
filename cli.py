import argparse
import json
import math
import os
import sys
import tomllib
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException, HTTPResponse, HTTPSConnection
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit


def rate_limit_message(response: HTTPResponse) -> str:
    message = "OpenRouter: rate limit reached (HTTP 429)."
    if response.getheader("X-Should-Retry", "").lower() == "false":
        return f"{message} Check the token limit before retrying."

    remaining = response.getheader("X-RateLimit-Remaining")
    if remaining == "0":
        message += " No requests left in this window."
    else:
        try:
            metadata = json.load(response)["error"]["metadata"]
        except (ValueError, KeyError, TypeError):
            metadata = {}
        if isinstance(metadata, dict) and (
            metadata.get("provider_code") or metadata.get("provider_name")
        ):
            message += " The model provider reported the limit."

    retry = response.getheader("Retry-After", "")
    if retry.isdecimal() and len(retry) <= 9:
        return f"{message} Retry after {int(retry)} seconds."

    reset = response.getheader("X-RateLimit-Reset", "")
    if reset.isdecimal() and len(reset) in (10, 13):
        seconds = int(reset) / 1000 if len(reset) == 13 else int(reset)
        when = datetime.fromtimestamp(seconds, tz=timezone.utc)
        return f"{message} Limit resets at {when:%Y-%m-%d %H:%M:%S} UTC."
    return f"{message} No retry time provided."


class ModelResponse(NamedTuple):
    text: str
    usage: dict[str, int | None] | None = None
    cost_credits: float | None = None

    def token_summary(self) -> str:
        if self.usage is None:
            return "Tokens: unavailable"
        fields = (
            ("input", "prompt_tokens"),
            ("output", "completion_tokens"),
            ("total", "total_tokens"),
        )
        counts = []
        for label, key in fields:
            value = self.usage[key]
            counts.append(f"{label} {value if value is not None else '?'}")
        return "Tokens: " + " | ".join(counts)


def token_usage(data: dict) -> dict[str, int | None] | None:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None
    counts = {}
    for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(field)
        counts[field] = value if type(value) is int and value >= 0 else None
    if counts["total_tokens"] is None:
        prompt, completion = counts["prompt_tokens"], counts["completion_tokens"]
        if prompt is not None and completion is not None:
            counts["total_tokens"] = prompt + completion
    return counts if any(value is not None for value in counts.values()) else None


def ask_openrouter(prompt: str, model: str, api_key: str) -> ModelResponse:
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    with closing(HTTPSConnection("openrouter.ai", timeout=60)) as connection:
        connection.request(
            "POST", "/api/v1/chat/completions", json.dumps(payload), headers
        )
        response = connection.getresponse()
        if response.status == 429:
            raise RuntimeError(rate_limit_message(response))
        if response.status != 200:
            raise RuntimeError(f"OpenRouter request failed (HTTP {response.status}).")
        try:
            data = json.load(response)
            answer = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError("Unexpected response from OpenRouter.") from None

    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("OpenRouter returned no text.")
    usage = data.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    if type(cost) not in (int, float) or cost < 0 or not math.isfinite(cost):
        cost = None
    return ModelResponse(answer, token_usage(data), cost)


def graph_endpoint(graphs: dict, name: str) -> str:
    if not isinstance(graphs, dict) or name not in graphs:
        raise ValueError(f"Unknown graph '{name}'. Check [graphs] in config.toml.")

    graph = graphs[name]
    if not isinstance(graph, dict):
        raise ValueError(f"config.toml: expected a [graphs.{name}] table.")

    endpoint = graph.get("endpoint")
    try:
        url = urlsplit(endpoint if isinstance(endpoint, str) else "")
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.port == 0
            or any(char.isspace() for char in endpoint)
        ):
            raise ValueError
    except ValueError:
        raise ValueError(f"config.toml: invalid endpoint for '{name}'.") from None

    return endpoint


def graph_prompt(graphs: dict, name: str, question: str) -> tuple[str, str]:
    endpoint = graph_endpoint(graphs, name)
    prefixes = graphs[name].get("prefixes")
    if not isinstance(prefixes, dict) or not prefixes:
        raise ValueError(f"config.toml: missing prefixes for '{name}'.")
    declarations = []
    for prefix, iri in prefixes.items():
        if not isinstance(iri, str) or not iri.strip():
            raise ValueError(f"config.toml: invalid prefix '{prefix}' for '{name}'.")
        declarations.append(f"PREFIX {prefix}: <{iri}>")

    prefix_block = "\n".join(declarations)
    prompt = (
        f"Write a SPARQL query for the {name} knowledge graph. "
        "Return only the query, including any required PREFIX declarations.\n"
        f"Available prefixes:\n{prefix_block}\nQuestion: {question}"
    )
    return endpoint, prompt


def read_api_key(parser) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        parser.error("Set OPENROUTER_API_KEY in this shell or use --dry-run.")
    if not api_key.isascii() or not api_key.isprintable() or " " in api_key:
        parser.error("Invalid OPENROUTER_API_KEY format.")
    return api_key


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "experiments":
        import report

        report.experiments(sys.argv[2:])
        return

    if len(sys.argv) > 2 and sys.argv[1] in ("report", "compare"):
        import report

        report.main(sys.argv[2:], compare_runs=sys.argv[1] == "compare")
        return

    chatting = sys.argv[1:2] == ["chat"]
    asking = sys.argv[1:2] == ["ask"]
    evaluating = sys.argv[1:2] == ["evaluate"]
    querying = len(sys.argv) > 2 and sys.argv[1] == "query"
    checking = sys.argv[1:2] == ["health"]
    if checking:
        parser = argparse.ArgumentParser(
            prog="cli.py health", description="Check for data at a SPARQL endpoint."
        )
        parser.add_argument("--graph", required=True)
    elif chatting:
        parser = argparse.ArgumentParser(
            prog="cli.py chat",
            description="Ask independent questions in a terminal session.",
        )
        parser.add_argument(
            "--graph", required=True, help="Initial graph from config.toml."
        )
    elif asking:
        parser = argparse.ArgumentParser(
            prog="cli.py ask",
            description="Generate and execute a SELECT query for one question.",
        )
        parser.add_argument("--graph", required=True)
        parser.add_argument("prompt", metavar="question")
        output = parser.add_mutually_exclusive_group()
        output.add_argument(
            "--json", action="store_true", help="Print JSON even in a terminal."
        )
        output.add_argument(
            "--text",
            action="store_true",
            help="Print readable text even when redirected.",
        )
    elif querying:
        parser = argparse.ArgumentParser(
            prog="cli.py query",
            description="Run a SPARQL SELECT query without a model.",
        )
        parser.add_argument("--graph", required=True)
        parser.add_argument(
            "sparql",
            help="Complete SELECT query including required PREFIX declarations.",
        )
    elif evaluating:
        parser = argparse.ArgumentParser(
            prog=f"{Path(sys.argv[0]).name} evaluate",
            description="Evaluate a benchmark against a configured SPARQL endpoint.",
        )
        parser.add_argument("--graph", required=True)
        parser.add_argument("--benchmark", required=True)
        parser.add_argument(
            "--language", required=True, help="Question language, e.g. de."
        )
        parser.add_argument(
            "--split", default="test", help="Benchmark split (default: test)."
        )
        parser.add_argument(
            "--answers",
            type=Path,
            help="Reuse an AKSW answers.json instead of calling OpenRouter.",
        )
    else:
        parser = argparse.ArgumentParser(
            description="Send a prompt to OpenRouter.",
            epilog="For questions, see 'python cli.py ask --help' or 'python cli.py chat --help'. For SPARQL, see 'python cli.py query --help'. For benchmark runs, see 'python cli.py evaluate --help'. List saved runs with 'python cli.py experiments list'.",
        )
        parser.add_argument("prompt", help="The prompt to send.")
        parser.add_argument(
            "--graph", help="Generate SPARQL for a graph configured in config.toml."
        )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Check inputs locally without sending requests.",
    )
    args = parser.parse_args(
        sys.argv[2:]
        if chatting or asking or evaluating or querying or checking
        else sys.argv[1:]
    )

    config_path = Path(__file__).with_name("config.toml")
    try:
        with config_path.open("rb") as file:
            config = tomllib.load(file)
    except (OSError, ValueError) as error:
        parser.error(f"Cannot read config.toml: {error}")

    if querying or checking:
        try:
            endpoint = graph_endpoint(config.get("graphs"), args.graph)
            from executor import (
                check_endpoint,
                check_query,
                execute_query,
                health_query,
            )

            query = (
                health_query(config["graphs"][args.graph]) if checking else args.sparql
            )

            if args.dry_run:
                check_query(query)
                print(f"Graph: {args.graph}\nEndpoint: {endpoint}\n{query}")
            elif checking:
                check_endpoint(endpoint, query)
                print(f"Health check passed: {args.graph} ({endpoint})")
            else:
                result = execute_query(endpoint, query)
                print(json.dumps(result, indent=2, ensure_ascii=False))
        except ImportError as error:
            parser.error(f"Missing SPARQL dependency ({error.name}). See README setup.")
        except ValueError as error:
            parser.error(str(error))
        except RuntimeError as error:
            parser.exit(1, f"{error}\n")
        return

    for key in ("provider", "model"):
        value = config.get(key)
        if not isinstance(value, str) or not value.strip():
            parser.error(f"config.toml: '{key}' must be a non-empty string.")

    if config["provider"] != "openrouter":
        parser.error("config.toml: only 'openrouter' is supported.")

    def make_prompt(question):
        if args.graph is None:
            return None, question
        return graph_prompt(config.get("graphs", {}), args.graph, question)

    def answer_question(graph, question):
        from pipeline import ask

        result = ask(
            question,
            make_prompt=lambda text: graph_prompt(config.get("graphs"), graph, text),
            generate=lambda prompt: ask_openrouter(
                prompt, config["model"], read_api_key(parser)
            ),
        )
        return {"graph": graph, "model": config["model"], **result}

    try:
        if chatting:
            from terminal import chat

            graphs = config.get("graphs")
            graph_prompt(graphs, args.graph, "")
            if not args.dry_run:
                read_api_key(parser)
            chat(
                args.graph, graphs, graph_prompt, answer_question, dry_run=args.dry_run
            )
            return

        if evaluating:
            from evaluation import evaluate

            key = None if args.dry_run or args.answers else read_api_key(parser)
            evaluate(
                args,
                config,
                config_path.parent,
                make_prompt,
                lambda prompt: ask_openrouter(prompt, config["model"], key),
            )
            return

        if asking:
            if not args.prompt.strip():
                parser.error("Expected a non-empty question.")
            if not args.dry_run:
                data = answer_question(args.graph, args.prompt)
                if args.text or (not args.json and sys.stdout.isatty()):
                    from terminal import format_answer

                    print(format_answer(data))
                else:
                    print(json.dumps(data, indent=2, ensure_ascii=False))
                return

        endpoint, prompt = make_prompt(args.prompt)
        if args.dry_run:
            print(f"Provider: {config['provider']}")
            print(f"Model: {config['model']}")
            if args.graph is not None:
                print(f"Graph: {args.graph}")
                print(f"Endpoint: {endpoint}")
            print(prompt)
            return
        answer = ask_openrouter(prompt, config["model"], read_api_key(parser))
    except ImportError as error:
        if error.name == "graphrelay_core":
            parser.error(
                "Build or update graphrelay_core for SPARQL. "
                "See 'Evaluate SPARQL' in the README."
            )
        if isinstance(error, ModuleNotFoundError):
            parser.error(
                f"Missing {error.name}. Run 'uv pip install --group evaluation'."
            )
        raise
    except ValueError as error:
        parser.error(str(error))
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, HTTPException) as error:
        message = (
            str(error)
            if evaluating
            else "Could not reach OpenRouter. Check your connection and retry."
        )
        parser.exit(1, f"{message}\n")
    if args.graph is not None:
        print(answer.token_summary(), file=sys.stderr)
    print(answer.text)


if __name__ == "__main__":
    main()
