# Deterministic validation in GraphRelay

Step 72d · SELECT result inspection implemented, query inspection and repair planned

## Responsibility

Rust classifies queries and results using explicit rules. Given the same
input and context, it returns the same findings without network access,
model calls or clocks. Python loads graph configuration, executes requests,
records timings and displays findings. Only Python can initiate a retry.

Keep the existing PyO3 module, `graphrelay_core`. Preserve the behavior of
`extract_query(raw)` and `validate_query(query)`, including their Python
exceptions. The executor uses `inspect_result` on raw endpoint responses.
The isolated AKSW environment does not yet load the extension.

## Shared contract

Use two entry points so callers can check a query before sending it and
inspect a result without parsing the query again.

| Python call | Rust responsibility |
|---|---|
| `inspect_result(result: dict) -> dict` | Inspect raw SPARQL SELECT Results JSON. |
| Planned: `inspect_query(query: str, *, profile: dict \| None = None) -> dict` | Check syntax, query restrictions and optional schema constraints. |

Use Rust enums for stage, severity and code. Return a Rust report through
PyO3 as plain Python data. Map each enum to a stable lowercase string.
The report has three fields: `stage` (`query` or `result`), `status` (highest
severity or `ok`) and `issues` (ordered list). Each issue has a `code`,
`severity` (`info`, `warning` or `error`), `variables` (names without `?`,
in projection order) and a short English `message`. Branch on codes only.
Return an empty issue list on success. A pass cannot prove factual accuracy.

For example, the following valid result has one row. The count is bound
to zero and the optional label has no binding.

```json
{
  "head": {"vars": ["count", "label"]},
  "results": {"bindings": [{"count": {"type": "literal", "value": "0"}}]}
}
```

Expected report from `inspect_result`:

```json
{
  "stage": "result",
  "status": "warning",
  "issues": [{
    "code": "unbound_columns",
    "severity": "warning",
    "variables": ["label"],
    "message": "No row binds the listed variables."
  }]
}
```

## 72d · Result checks first

Implement the rules in a pure Rust module under `rust/src/`. Keep Python
object conversion in the PyO3 adapter. Read the projected names and scan
the bindings once, tracking which variables have values. Avoid copying
entire result tables or converting them to JSON strings across the boundary.

Apply these rules in order:

| Input | Finding | Caller behavior |
|---|---|---|
| Malformed SELECT envelope, undeclared binding or malformed term | `invalid_result` · error | Stop processing this response. |
| No rows | `empty_result` · info | Keep the empty answer. |
| Rows exist but some projected names never bind | `unbound_columns` · warning | List the names and preserve the rows. |
| Every projected name binds at least once | No issues | Preserve the rows. |

Virtuoso aggregate labels such as `.1` are accepted when declared in
`head.vars`. They are result labels, not SPARQL source variables.
A row of `{}` is different from zero rows. A bound zero, false or empty
string is a value. An absent OPTIONAL binding in only some rows is valid.
Wrong API argument types raise Python `TypeError`. Transport failures
remain execution errors and never become empty results.

Start with the raw response in `executor.py`. Preserve the public return
shape of `execute_query` and the existing CLI JSON contract. Keep the
health probe's stricter requirement for a URI bound to `?item`.

For evaluation, `aksw_query.py` runs under a separate interpreter. Check
availability of the extension there before adding a hook. Inspect the raw
response before AKSW conversion, return it unchanged and pass diagnostics
separately. Never infer unbound variables from flattened scores. Do not send
a second endpoint request or pass reference answers to the repair logic.

## 72e · Repair decisions

A separate Rust policy consumes finding codes and an explicit retry budget.
It may recommend a repair for a model syntax error. Empty answers, warnings,
HTTP errors and failed health checks alone never trigger model repair.
Python enforces the budget and revalidates every revision. No automatic
repair during baseline runs.

## 72f · Query rules and graph profiles

Reuse the Rust parser. Preserve Python enforcement of SELECT only, no
SERVICE (including nested patterns), and no FROM or FROM NAMED until
equivalence tests pass. Query errors block execution. With an explicit
profile, compare resolved class IRIs to the expected template class.
Start with warnings for possible mismatches. Skip schema-specific rules
without scope metadata. Keep ORKG identifiers out of the generic rules.

## Verification before rollout

- Test each row of the result table in Rust, including one empty binding,
  partial OPTIONAL bindings, zero and malformed data.
- In pytest, compare the two JSON examples above through PyO3. Verify
  deterministic ordering, unchanged input and existing exception behavior.
- Replay saved data offline. Compare classifications, runtime and model
  calls before enabling repair. Keep benchmark scores unchanged.
