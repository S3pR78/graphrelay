# Roadmap

## v0.1.0 – Command-line interface

No knowledge graph is required for this version.

1. Accept any prompt in the terminal and echo it back to check the input.
2. Read `provider` and `model` from a configuration file and print both values.
3. Read the API key from the local `OPENROUTER_API_KEY` environment variable
   and send the prompt to the configured model via OpenRouter.
4. Print the model's response in the terminal.
5. Switch to an open-weight model available through OpenRouter by changing
   the configuration, then repeat the test with the same prompt.

### Automated checks

- Run Ruff on staged Python files before each commit. With the first CLI
  file, verify that the hooks report lint errors and reformat code, then
  confirm that both checks pass after corrections.
- Later, run `ruff check` and `ruff format --check` in GitHub Actions on
  pushes and pull requests. Add a pytest test for the CLI prompt echo.
  Keep all checks independent of API keys and live model calls.

## v0.2.0 – Local evaluation

The evaluator will run locally and send both the generated query and the
reference query to the same configured SPARQL endpoint. This can be a public
endpoint such as DBpedia or one provided by the challenge organizers.
No local RDF store is required.

### Baseline architecture

- Keep generation in the GraphRelay CLI. Use the [AKSW client v2.1.0](https://github.com/AKSW/text2sparql-client/tree/v2.1.0)
  for query execution and scoring. It accepts saved predictions, so we can
  skip the HTTP service used by [mKGQAgent](https://github.com/WSE-research/text2sparql-agent).
- Keep questions, IDs, languages, and reference queries in a fixed AKSW
  YAML test set. Give the model only the current question and graph context.
  Keep test cases out of prompt examples.
- Save predictions as a JSON array with `qname` and `query` per answer.
  Run `text2sparql query` twice with the same endpoint and language, once
  for references and once with the saved answers. Capture errors separately
  during execution because the client can turn failures into empty results.
- Run `text2sparql evaluate` on the saved result sets. Report precision,
  recall, and F1 per question and overall using the AKSW scoring rules.
- Follow [GRASP](https://ad-publications.informatik.uni-freiburg.de/grasp/text2sparql-2026/)
  in keeping predictions, results, errors, and scores separate. Record the
  test set and prompt versions, graph version if known, endpoint, language,
  model, client version, command, date, and runtime. Re-score saved results
  without contacting the model or endpoint again.

### Multiple knowledge graphs (planned)

Keep `provider` and `model` at the top of `config.toml`. Add graph settings
and benchmark files as separate tables. Example paths refer to future AKSW
YAML files converted from the QALD-9-Plus test split.

```toml
[graphs.dbpedia]
endpoint = "https://dbpedia.org/sparql"
prefixes = { dbo = "http://dbpedia.org/ontology/", dbr = "http://dbpedia.org/resource/" }

[graphs.wikidata]
endpoint = "https://query.wikidata.org/sparql"
prefixes = { wd = "http://www.wikidata.org/entity/", wdt = "http://www.wikidata.org/prop/direct/" }

[benchmarks.qald9plus.test]
dbpedia = "benchmarks/qald9plus/dbpedia/test.yml"
wikidata = "benchmarks/qald9plus/wikidata/test.yml"
```

- Keep plain prompts and `--dry-run` working without graph settings. For
  SPARQL generation, `--graph` selects the graph name and prefixes for the
  prompt. A dry run shows the selection without making network requests.
- For evaluation, select the graph, benchmark, split, and language explicitly.
  Resolve paths relative to `config.toml`. Use the selected graph's endpoint
  for both queries. Keep reference queries and answers out of the prompt.
- Reject unknown graphs, invalid endpoint URLs, and missing benchmark
  mappings before any request. Never fall back to another graph.
- Compare runs by benchmark, split, question ID, and language. Score each
  graph against its own reference and record the graph key with the results.
  Use the same question wording across graphs and exclude overlapping test
  questions from prompt examples.

### Verification steps

1. Choose a matching graph, endpoint, and test set. Start with one
   single-column SELECT question with a non-empty reference result.
   Expect F1 = 1 for the reference and F1 = 0 for a valid query with
   disjoint results. Distinguish errors from valid empty answers.
2. Generate a query for the same question with the CLI, then measure the
   baseline on a fixed test set. Report failed cases and the number scored.
3. For questions marked `RESULT_ORDER_MATTERS`, verify that reversing the
   correct ranking lowers nDCG before reporting it. The client's default
   conversion assigns equal scores to all returned values.

## Later – Validation and repair

Use baseline errors to guide the next steps. Add a validator first, then
a repair agent. After each change, compare answer quality and runtime
against the baseline on the same test set.
