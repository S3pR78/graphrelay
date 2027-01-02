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

## Check endpoint data

With the SPARQL dependencies installed, preview the check offline or run it
without an OpenRouter key.

```bash
python cli.py health --graph orkg --dry-run
python cli.py health --graph orkg
```

For each graph, set a read-only `health_query` in `config.toml` that returns a
resource URI as `?item`. Use a graph-specific pattern and `LIMIT 1`. The check
uses the SELECT executor with a 15-second timeout. It confirms the presence
of sample data. Coverage and freshness still need separate checks.

Live `evaluate` runs (including `--answers`) check once before creating a run
or calling the model. A failed check exits with an error and produces no
scores. Dry runs stay offline. Interactive commands skip this check.

## Ask a question

Use the [OpenRouter setup](#send-a-prompt) and the Python environment with
the Rust extension from the [evaluation setup](#evaluate-sparql). The AKSW
client is only needed for benchmarks. Preview the prompt without a key or network:

```bash
python cli.py ask --graph dbpedia --dry-run "What is the capital of Germany?"
python cli.py ask --graph orkg --dry-run "List five papers and their contributions."
```

Each command below makes one potentially billable model request. GraphRelay
extracts the generated query, validates it and sends it to the selected public
endpoint. Use only questions you are comfortable sharing with these services.

```bash
python cli.py ask --graph dbpedia "What is the capital of Germany?"
python cli.py ask --graph wikidata "What is the capital of Germany?"
```

In a terminal, `ask` shows the answer first, followed by the SPARQL query,
tokens, cost and timings. DBpedia resource names and Wikidata IDs appear
alongside their URIs. Formatting makes no additional requests.
Use `--json` for raw JSON or `--text` for readable output. Redirecting or
piping output defaults to JSON. These options apply to live results only.

The JSON output includes the question, graph, model, extracted query, token
usage, cost in credits and timings in seconds. Inspect `result.results.bindings`
for the returned rows. An empty list means no matches. Missing usage or cost
is `null`. Invalid model output stops before the endpoint call. There are no
automatic retries. To generate a query without executing it, use
`python cli.py --graph dbpedia "What is the capital of Germany?"`.

## Interactive terminal

Start a session with the same setup as [ask](#ask-a-question).

```bash
python cli.py chat --graph dbpedia
```

Ask one complete question per line. The selected graph stays active until
you switch it. Each question uses the same pipeline as `ask` and may incur
model charges. Previous turns are not sent to the model. A failed question
does not end the session or trigger a retry.

- `/help` lists commands.
- `/graph` shows the current graph and available choices.
- `/graph wikidata` switches graphs for the session without editing the config.
- `/exit`, Ctrl+D or Ctrl+C ends the session.

Commands and blank lines never call a model. Use
`python cli.py chat --graph dbpedia --dry-run` to preview prompts and
switch graphs without an API key or network access.

## Run a SPARQL query

Use the Python environment and Rust extension from the [evaluation setup](#evaluate-sparql).
The standalone executor needs neither the AKSW client nor an OpenRouter key.
Pass a complete SELECT query with full IRIs or explicit PREFIX declarations.
The following examples ask both graphs for the capital of Germany.

```bash
python cli.py query --graph dbpedia 'SELECT ?capital WHERE { <http://dbpedia.org/resource/Germany> <http://dbpedia.org/ontology/capital> ?capital } LIMIT 1'
python cli.py query --graph wikidata 'SELECT ?capital WHERE { <http://www.wikidata.org/entity/Q183> <http://www.wikidata.org/prop/direct/P36> ?capital } LIMIT 1'
```

Add `--dry-run` to validate the query and display the configured endpoint
without sending it. The executor shares the evaluation checks and rejects
SERVICE, FROM and non-SELECT queries before connecting.

The command sends a GET request with a 60-second socket timeout and prints
SPARQL Results JSON. Look for Berlin or Q64 in
`results.bindings[0].capital.value`. An empty `bindings` array is valid.
Endpoint failures exit with code 1. Invalid input exits with code 2.
Use LIMIT for exploratory queries to keep the result small.

The executor uses the Rust [result validator](VALIDATION.md) and rejects
malformed SELECT responses. Empty and partially bound results keep their
original JSON. To inspect a result in Python after rebuilding the extension:

```python
from graphrelay_core import inspect_result

result = {
    "head": {"vars": ["count", "label"]},
    "results": {"bindings": [{"count": {"type": "literal", "value": "0"}}]},
}
print(inspect_result(result))  # Only label is unbound.
```

## Evaluate SPARQL

Evaluation uses a Rust extension to extract SPARQL from generated or saved
answers. Plain prompts still work with Python alone. Install [Rust and Cargo](https://rustup.rs/)
and [uv](https://docs.astral.sh/uv/), then run these commands from the
repository root. The AKSW client runs in a separate Python 3.12 environment
and may require a C compiler on Linux.

```bash
test -d .venv || uv venv --python 3.13
source .venv/bin/activate
uv pip install --group evaluation --group rust
env -u CONDA_PREFIX maturin develop --uv --locked --manifest-path rust/Cargo.toml
CFLAGS=-std=gnu17 uv tool install --python 3.12 'text2sparql-client==2.1.0'
text2sparql --version
```

Rebuild with the same maturin command after editing Rust or its dependencies.
The `env` prefix keeps maturin focused on the project environment when Conda
is active.

The fixed [QALD-9-Plus](https://github.com/KGQA/QALD_9_plus) sample uses the
same ten test IDs and the same German and English wording for
[DBpedia](benchmarks/qald9plus/dbpedia/test.yml) and
[Wikidata](benchmarks/qald9plus/wikidata/test.yml). Each graph has its own
reference queries. The sample includes single facts, lists and multi-hop
questions. Each file links to its source revision.

On 2026-12-28, the reference queries for IDs 45 and 119 returned no rows
on DBpedia, and ID 99 returned no rows on Wikidata. We replaced 99, 45
and 119 with 32, 171 and 160, respectively. All ten questions returned
at least one result on each endpoint that day. Live results can change.

See the [GPT-4.1 Mini baseline](BASELINE.md) for per-question results,
hit rates across all ten questions, and the commands used for both graphs.

Preview the prompts offline. Choose `dbpedia` or `wikidata` and `de` or `en`.
The default split is `test`. Paths in `[benchmarks.qald9plus.test]` are
relative to `config.toml`.

```bash
python cli.py evaluate --graph dbpedia --benchmark qald9plus --language de --dry-run
```

Removing `--dry-run` makes ten OpenRouter calls per graph and language.
Model charges may apply. For each evaluation response, the CLI prints input,
output and total tokens. The matching entry in `responses.json` stores
`usage.prompt_tokens`, `usage.completion_tokens` and `usage.total_tokens`,
even if validation later rejects the query. If OpenRouter omits the total,
GraphRelay adds the two counts when both are available. Missing counts use
`null`. The entire `usage` field is `null` for saved answers or unavailable
usage data. For a single question with `--graph`, the CLI writes token counts
to stderr and the query to stdout.

To reuse saved queries without a key, replace
`--dry-run` with `--answers path/to/answers.json`. The file must cover all ten
IDs for the selected graph and language. Earlier single-question runs can
still be scored offline as described below.

Both modes run the reference and predicted queries against the same live
endpoint. No local RDF store is needed. This baseline supports unranked
SELECT questions without SERVICE or FROM.

Rust preserves plain queries and removes a single Markdown code fence labelled
`sparql` or unlabelled. It rejects multiple blocks or text around a block.
Rust parses the extracted query with spargebra and reports syntax errors and
undeclared prefixes. Python checks the query type and blocks SERVICE and FROM
before execution. In `errors.json`, `extraction` and `validation` distinguish
these two stages.

Each run creates a new local directory under
`results/<benchmark>/<graph>/runs/`. It contains the settings and timings
(`run.json`), raw responses (`responses.json`), accepted queries
(`answers.json`), reference and predicted
results, errors, and per-question and average precision, recall and F1
(`metrics.json`). Only successful pairs count. Incomplete runs exit with
an error. If no pair succeeded, there is no metrics file.

To score saved results again offline, run this inside a successful run directory
using the original language.

```bash
text2sparql evaluate graphrelay reference.json predicted.json -l "['de']"
```

## Evaluation reports

Each evaluation writes `report.md` in its run directory, including partial
runs. To rebuild a report from saved results or summarize several runs
together, pass their directories to the offline command. It uses Python's
standard library and prints Markdown to stdout.

```bash
python3 cli.py report path/to/dbpedia-run path/to/wikidata-run > baseline-report.md
```

For the [GPT-4.1 Mini baseline](BASELINE.md), pass the merged DBpedia retry
directory inside the original run and the original Wikidata directory.
The report reads the parent run's timing and token data and adds the retry
duration once. Supply one snapshot per run.

Exact matches require equal nonempty sets. All questions count toward the
hit rate. Precision, recall and F1 use the saved AKSW scores for executed
pairs. Missing token counts appear as `n/a`, including totals with incomplete
coverage. Each row shows the question ID, outcome, F1 and token counts.

### Model cost and timings

Each question has a row in `report.md`. The matching `responses.json` entry
stores `cost_credits` from [OpenRouter usage.cost](https://openrouter.ai/docs/cookbook/administration/usage-accounting).
A saved answer incurs zero new model credits. Missing costs are unknown,
even if token counts are available. The total requires costs for every question.

In `run.json`, `timings[question_id]` stores elapsed seconds for each attempted
stage, including failures. Skipped stages are absent and appear as `n/a`.

- `generation_seconds` measures the model request including network time.
- `validation_seconds` covers syntax and safety checks after extraction.
- `reference_seconds` and `prediction_seconds` measure the two AKSW calls,
  including client startup, network time and response parsing.
- `endpoint_seconds` sums attempted calls, even if the first call failed.

Older runs retain their recorded values. A retry snapshot shows original
per-question timings because only the total retry duration is available.

### Error analysis

Each evaluation also writes `error_analysis.json` next to `report.md`.
To export one or more existing snapshots offline, redirect JSON output to
a new file. Pick one snapshot per original run.

```bash
python cli.py report --errors-json path/to/dbpedia-run path/to/wikidata-run > error_analysis.json
```

Schema version 1 contains a `runs` array. Each entry identifies the original
run, optional retry, graph, benchmark, split, language and model. It records
`question_count`, `hits`, `misses`, `scored` and `scoring_failed`.
Each key in `categories` maps to a `count` and a list of `question_ids`.
Counts sum to `misses`, including valid but incorrect results. A perfect run
has an empty `categories` object. Look up execution details by question ID
in the snapshot's `errors.json`. The export omits raw messages, prompts and
model responses.

Each graph with missed questions gets a table of categories, counts and
question IDs. Each miss appears once. The question rows retain the original
stage and message. Rebuild older reports with the same offline `report` command.

- `EMPTY_RESULT` means a nonempty reference and an empty prediction.
  `EMPTY_REFERENCE` flags a reference that needs review. `RESULT_MISMATCH`
  means two different nonempty answer sets.
- Validation distinguishes syntax errors, undeclared prefixes and forbidden
  operations. Other validation failures remain `VALIDATION_ERROR`.
- Rate limits and timeouts are separate from other generation or execution
  failures. An endpoint HTTP error is distinct from a valid empty result.

Categories describe observed outcomes. They cannot establish why a valid
query returned the wrong answers. Run-level scoring failures are reported
separately and do not change the question counts.

## Experiment history

```bash
python cli.py experiments list
python cli.py experiments list --results-dir /path/to/another/checkout/results
```

The command scans `results/<benchmark>/<graph>/runs/` next to the CLI on each
invocation. It reads saved JSON offline, without an index or API key. Newest
runs appear first. Retry snapshots follow their original run and include its
runtime. The last column is relative to the selected results directory.
Unreadable runs produce warnings on stderr. Missing F1 or token totals
appear as `n/a`. Saved answers exclude model generation time.

## Compare experiments offline

Pass two or more saved directories per graph in the order you want to compare
them. The first directory for each graph is its baseline. The command prints
Markdown and does not contact a model or endpoint.

```bash
python3 cli.py compare path/to/baseline path/to/variant-a path/to/variant-b > comparison.md
```

Within each graph, the benchmark checksum, split, language, endpoint and
question IDs must match. Each change is the row value minus its baseline.
Hit rate changes use percentage points. Check the scored counts before
interpreting F1 because failed queries can change which questions contribute.
Negative token and runtime changes mean savings. Missing measurements
produce `n/a` for the corresponding change.

A retry can be compared with its original run to inspect recovery. It reuses
the same model responses and adds retry time. Saved-answer runs exclude
generation time, so compare timings within the same execution mode.

### Error changes by question

Each variant is compared with the first run for its graph. The comparison
rebuilds categories from saved results, so older runs work without
`error_analysis.json`. The table groups question IDs by transition.

| Status | Baseline | Variant |
| --- | --- | --- |
| Resolved | Miss | Exact match |
| New | Exact match | Miss |
| Persistent | Miss | Same error category |
| Changed | Miss | Different error category |

Questions answered correctly in both runs appear only in the summary.
A resolved error indicates a recovered hit. A retry or a change in endpoint
availability can also explain that recovery.

## Run offline checks

With the extension built and the project environment active, run these checks
without an API key or a live SPARQL service.

```bash
uv pip install --group dev
cargo fmt --manifest-path rust/Cargo.toml --check
cargo clippy --locked --manifest-path rust/Cargo.toml --all-targets -- -D warnings
cargo test --locked --manifest-path rust/Cargo.toml
python -m pytest -q
```
