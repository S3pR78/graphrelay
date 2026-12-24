import argparse
import tomllib
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Show the configured provider and model, then echo a prompt."
    )
    parser.add_argument("prompt", help="The prompt to echo.")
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

    print(f"Provider: {config['provider']}")
    print(f"Model: {config['model']}")
    print(args.prompt)


if __name__ == "__main__":
    main()
