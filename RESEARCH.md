# Agentic Text-to-SPARQL research

## Where to resume

Step 52 ended at `edac58e` on `main`. The local branch
`checkpoint/step-52` marks this commit. The Rust validator checks syntax
and prefix declarations. Python still enforces SELECT and blocks SERVICE
and FROM. GraphRelay records token usage per question for new model calls.
The [CI run](https://github.com/S3pR78/graphrelay/actions/runs/52351172977)
passed for both changes.

After reviewing the research and agreeing on a roadmap, commit the notes
on `research/agentic-text2sparql` and return to `main` with
`git switch main`. Review the proposed roadmap before applying it to
[ROADMAP.md](ROADMAP.md). Resume v0.3.0 by testing whether Rust can enforce
the existing query restrictions with the same protection as Python.

## Research questions

1. Which failures can a validator diagnose before execution?
2. When does a repair attempt help, and when should the pipeline stop?
3. Which errors call for entity linking or schema discovery?
4. How can we compare quality, latency, model calls and token use fairly?

Start with the [baseline](BASELINE.md) and its six rejected queries.
The German sample yielded 5/10 exact matches on DBpedia and 2/10 on Wikidata.
Token counts were unavailable for that run. Use the same questions and
endpoints for comparisons and keep reference answers out of model prompts.

## Findings

For each source, record its link, publication date, method, evaluation
setup, measured results, limitations and relevance to GraphRelay. Separate
published findings from our own experiments and design decisions.

## Proposed roadmap

For each proposed milestone, identify the failure it addresses, the smallest
testable change, the success criterion and the cost in calls and tokens.
