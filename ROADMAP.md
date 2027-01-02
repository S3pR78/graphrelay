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

### Python and Rust architecture (planned)

Python will manage the CLI, configuration, OpenRouter calls, and evaluation
with the AKSW client. It will also coordinate future agents and expose the
pipeline through MCP. Rust will initially handle one task in evaluation:
extracting SPARQL from a model response. Plain CLI prompts will keep returning
the original response.

Before expanding QALD-9-Plus to ten shared questions, take these steps:

1. **46b – Set up the tools.** Use Cargo to manage the Rust library, PyO3
   to expose its functions to Python, and maturin to build the extension.
2. **46c – Extract one query.** Preserve plain SPARQL. Strip a single enclosing
   Markdown code fence with a `sparql` label or no label. Preserve the query
   text exactly. Reject ambiguous responses such as multiple code blocks
   or surrounding explanations. Never guess or repair a query.
3. **46d – Integrate and test.** Call Rust from Python in place of
   `extract_query(raw)`. Keep raw responses in `responses.json` and accepted
   queries in `answers.json`. Keep the existing Python syntax and safety
   checks before execution. Test extraction in Rust and the Python interface
   with pytest, both offline and in CI.
4. **46e – Verify the baseline.** Replay saved raw GPT-4.1 Mini and Flint
   responses for DBpedia and Wikidata through both extractors. Compare
   query text and errors, then verify precision, recall, and F1 against
   the same saved results. Investigate differences before expanding the set.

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

## Long-term vision – An agentic Text2SPARQL system

Users should be able to ask a question in the CLI, ChatGPT, or Claude,
choose a knowledge graph, and inspect both the answer and the SPARQL
query that produced it. All three clients should use the same Python
pipeline, with configurable models and graph endpoints.

The milestones below are tentative. After each change to the pipeline,
compare answer quality, runtime, and model calls against the v0.2.0
baseline using the same held-out questions and endpoints for each graph.

### Validation and repair

- **v0.3.0 – Validator.** Rust already checks syntax and prefixes.
  Follow the [validation interface plan](VALIDATION.md) to classify SELECT
  results in Rust and expose the findings to Python. Keep the existing
  Python query restrictions until Rust passes the same safety tests.
- **v0.4.0 – Repair agent.** Use validation and execution errors to
  revise a query. Validate each revision, limit retries, and report
  unresolved failures.
- **v0.5.0 – Additional agents.** Use recurring baseline errors to decide
  whether to add schema discovery, entity linking, or other capabilities.
- **v0.6.0 – Coordination.** Decide when to call each agent or tool and
  when to stop. Record the steps so failures can be reproduced.

### Access from ChatGPT and Claude

- **v0.7.0 – MCP server.** Expose the shared pipeline through the Model
  Context Protocol (MCP). Let clients list configured graphs and submit a
  question with a graph ID. Return the generated SPARQL, results, and any
  errors. Keep credentials on the server.
- **v0.8.0 – Installable GraphRelay skill.** Package instructions for
  ChatGPT and Claude on selecting a graph, calling the MCP tools, and
  presenting the answer with its query. Document and test installation
  and connection to the server in each client.
- **v1.0.0 – End-to-end verification.** Run the same questions through
  the CLI, ChatGPT, and Claude on DBpedia and Wikidata. Verify the answers
  against each graph's references and publish results and known limitations.
