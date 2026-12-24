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

1. Review the official `text2sparql-client` and the evaluation methods
   published by mKGQAgent and GRASP. Check how each handles custom questions,
   reference queries, and reproducible runs.
2. Choose a benchmark whose questions and reference queries match the
   selected graph. For one known question, verify that the evaluator accepts
   the reference query and detects a query that returns incorrect results.
3. Use the CLI to generate a SPARQL query for the same question. Compare
   its results with the reference results to establish a first baseline.
4. Measure precision, recall, and F1 on a fixed test set. Include nDCG when
   result order matters. Keep test questions and reference queries out of
   prompt examples.

## Later – Validation and repair

Use baseline errors to guide the next steps. Add a validator first, then
a repair agent. After each change, compare answer quality and runtime
against the baseline on the same test set.
