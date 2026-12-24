import argparse
import json
import os
import tomllib
from contextlib import closing
from http.client import HTTPException, HTTPSConnection
from pathlib import Path


def ask_openrouter(prompt: str, model: str, api_key: str) -> str:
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
        if response.status != 200:
            raise RuntimeError(f"OpenRouter request failed (HTTP {response.status}).")
        try:
            data = json.load(response)
            answer = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError("Unexpected response from OpenRouter.") from None

    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("OpenRouter returned no text.")
    return answer


def main() -> None:
    parser = argparse.ArgumentParser(description="Send a prompt to OpenRouter.")
    parser.add_argument("prompt", help="The prompt to send.")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show the settings and prompt locally."
    )
    args = parser.parse_args()

    config_path = Path(__file__).with_name("config.toml")
    try:
        with config_path.open("rb") as file:
            config = tomllib.load(file)
    except (OSError, ValueError) as error:
        parser.error(f"Cannot read config.toml: {error}")

    for key in ("provider", "model"):
        value = config.get(key)
        if not isinstance(value, str) or not value.strip():
            parser.error(f"config.toml: '{key}' must be a non-empty string.")

    if config["provider"] != "openrouter":
        parser.error("config.toml: only 'openrouter' is supported.")

    if args.dry_run:
        print(f"Provider: {config['provider']}")
        print(f"Model: {config['model']}")
        print(args.prompt)
        return

    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        parser.error("Set OPENROUTER_API_KEY in this shell or use --dry-run.")
    if not api_key.isascii() or not api_key.isprintable() or " " in api_key:
        parser.error("Invalid OPENROUTER_API_KEY format.")

    try:
        answer = ask_openrouter(args.prompt, config["model"], api_key)
    except RuntimeError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, HTTPException):
        parser.exit(1, "Could not reach OpenRouter. Check your connection and retry.\n")
    print(answer)


if __name__ == "__main__":
    main()
