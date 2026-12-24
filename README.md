# GraphRelay

GraphRelay is a Python project for translating natural language questions
into SPARQL queries for knowledge graphs such as DBpedia. The current CLI
sends a prompt to a model through OpenRouter and prints the reply.
See the [roadmap](ROADMAP.md) for planned SPARQL evaluation.

## Installation

You need Git, access to this repository, and Python 3.11 or newer.
The CLI uses only the Python standard library. The examples use Bash
and an SSH key configured for GitHub.

```bash
git clone git@github.com:S3pR78/graphrelay.git
cd graphrelay
python3 --version
```

## Try it offline

Use `--dry-run` to check the configuration and prompt without an API key
or a network request.

```bash
python3 cli.py --dry-run "Hello GraphRelay"
```

A fresh clone prints the following output.

```text
Provider: openrouter
Model: openai/gpt-4.1-mini
Hello GraphRelay
```

## Send a prompt

Create an [OpenRouter API key](https://openrouter.ai/settings/keys).
Run this command in Bash, paste your key at the hidden prompt, and press Enter.

```bash
read -rsp "OpenRouter API key: " OPENROUTER_API_KEY && export OPENROUTER_API_KEY
```

The key is available in this shell session. GraphRelay does not load `.env`
automatically. Never put your key in `config.toml` or commit it to Git.

The following command sends the prompt to OpenRouter and prints the model's
reply. The default model uses paid credits.

```bash
python3 cli.py "Reply with exactly: Hello GraphRelay"
```

## Switch models

Keep `provider = "openrouter"` in [config.toml](config.toml) and replace
`model` with an ID from the [OpenRouter catalog](https://openrouter.ai/models).
For example, to try Flint 1.1, set the file to the following values.

```toml
provider = "openrouter"
model = "recursive/flint-v1.1:free"
```

Repeat the dry run to confirm the new model ID, then send the same prompt.
If you see HTTP 429, wait for the suggested retry interval, if provided.
