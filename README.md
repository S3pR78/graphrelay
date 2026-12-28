# GraphRelay

GraphRelay is a Python project for translating natural language questions
into SPARQL queries for knowledge graphs such as DBpedia. The CLI sends
prompts through OpenRouter and evaluates generated queries against a
configured SPARQL endpoint. See the [roadmap](ROADMAP.md).

## Installation

You need Git, access to this repository, and Python 3.11 or newer.
Plain prompts use only the Python standard library. The examples use Bash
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
For example, to try Flint 1.1, edit just these two lines.

```toml
provider = "openrouter"
model = "recursive/flint-v1.1:free"
```

Repeat the dry run to confirm the new model ID, then send the same prompt.
If you see HTTP 429, wait for the suggested retry interval, if provided.

## Evaluate SPARQL

From the repository root, use [uv](https://docs.astral.sh/uv/) to install
the evaluation dependencies. The AKSW client runs in its own Python 3.12
environment. Building it on Linux may require a C compiler.

```bash
test -d .venv || uv venv --python 3.13
source .venv/bin/activate
uv pip install --group evaluation
CFLAGS=-std=gnu17 uv tool install --python 3.12 'text2sparql-client==2.1.0'
text2sparql --version
```

Preview the questions and prompts offline. The included QALD-9-Plus sample
contains one question per graph. Choose `dbpedia` or `wikidata`, and `de` or
`en`. The default split is `test`. Paths in `[benchmarks.qald9plus.test]`
are relative to `config.toml`.

```bash
python cli.py evaluate --graph dbpedia --benchmark qald9plus --language de --dry-run
```

Remove `--dry-run` to call OpenRouter once per question using the key above.
Model charges may apply. To reuse saved queries without a key, replace
`--dry-run` with `--answers path/to/answers.json`. Both modes run the reference
and predicted queries against the same live endpoint. No local RDF store is
needed. This baseline supports unranked SELECT questions without SERVICE or FROM.

Each run creates a new local directory under
`results/<benchmark>/<graph>/runs/`. It contains the settings and timings
(`run.json`), raw responses, queries (`answers.json`), reference and predicted
results, errors, and per-question and average precision, recall and F1
(`metrics.json`). Only successful pairs count. Incomplete runs exit with
an error. If no pair succeeded, there is no metrics file.

To score saved results again offline, run this inside a successful run directory
using the original language.

```bash
text2sparql evaluate graphrelay reference.json predicted.json -l "['de']"
```

## Build the Rust extension (optional)

The CLI and evaluation still work without Rust. To develop the extension,
install [Rust and Cargo](https://rustup.rs/) and run these commands from
the repository root. The `env` prefix keeps maturin focused on the project
environment even when Conda is active.

```bash
test -d .venv || uv venv --python 3.13
source .venv/bin/activate
uv pip install --group rust
env -u CONDA_PREFIX maturin develop --uv --locked --manifest-path rust/Cargo.toml
python -c "import graphrelay_core; print(graphrelay_core.version())"
```

The last command prints the library version from `rust/Cargo.toml` (currently
`0.1.0`). Run the maturin command again after changing the Rust source.
