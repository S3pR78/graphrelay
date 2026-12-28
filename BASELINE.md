# GPT-4.1 Mini baseline on QALD-9-Plus

On 2026-12-28, GraphRelay at [`82cce79`](https://github.com/S3pR78/graphrelay/commit/82cce79b4469c488e05fd857a9cbbb8d050adc31)
sent the same ten German questions to `openai/gpt-4.1-mini` through OpenRouter
for each graph. Of the 20 generated queries, **7 returned exactly the expected
answer set**. Only question 135 matched on both graphs.

## Results

A hit requires a successful comparison and equality of the distinct answer
values. The hit rate divides hits by all ten questions per graph, including
rejected queries. AKSW averages precision, recall and F1 over executed pairs
only. A valid query that returns no values counts as a scored pair with F1 = 0
when the reference is nonempty.

| Graph | Hits | Hit rate | Scored | Empty | Wrong nonempty | Rejected | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DBpedia | 5/10 | 50% | 8/10 | 3 | 0 | 2 | 0.625 | 0.625 | 0.625 |
| Wikidata | 2/10 | 20% | 6/10 | 3 | 1 | 4 | 0.333 | 0.333 | 0.333 |

The combined hit rate was 35% (7/20). These measurements describe this small
sample on the public endpoints at the time of the run.

## Per-question outcomes

| ID | Topic | DBpedia | Wikidata |
| ---: | --- | --- | --- |
| 143 | Berlin area code | Hit | Empty |
| 32 | Angela Merkel's birth name | Empty | Hit |
| 135 | Michael Jackson's death date | Hit | Hit |
| 171 | Boston Tea Party date | Empty | Empty |
| 40 | Queen Victoria's parents | Syntax error | Blocked SERVICE |
| 160 | Harry Potter author | Empty | Blocked SERVICE |
| 168 | The Big Bang Theory cast | Syntax error | Blocked SERVICE |
| 110 | Kurosawa films | Hit | Blocked SERVICE |
| 120 | Spouse of Bill Clinton's daughter | Hit | Wrong value |
| 56 | FC Porto stadium capacity | Hit | Empty |

All 20 responses passed Rust extraction. Python rejected six queries before
execution. The DBpedia syntax errors involved an unescaped comma (40) and
slashes in prefixed names (168). All three empty DBpedia predictions used
`dbo:` for properties that the references queried with `dbp:`. The prompt
listed `dbo:` and `dbr:`.

Four Wikidata queries requested an extra label column via
`SERVICE wikibase:label`, which the validator blocks. The empty predictions
used a different property (143), a different entity and property (171), or
a different entity (56) from the reference. For question 120, the model
followed `P25` (mother) from `Q909` instead of `P40` (child) from `Q1124`.
It returned `Q5935213` while the reference returned `Q15142858`.

## Reproduce the run

Follow the [evaluation setup](README.md#evaluate-sparql) and use the
[default configuration](config.toml). The fixed QALD-9-Plus test sample
contains [DBpedia queries](benchmarks/qald9plus/dbpedia/test.yml) and
[Wikidata queries](benchmarks/qald9plus/wikidata/test.yml). The CLI supplied
the graph name, configured prefixes and one question per prompt. It used
AKSW text2sparql-client 2.1.0 to compare each prediction with its reference
on the same endpoint.

| Graph | Endpoint | Original runtime | Model calls |
| --- | --- | ---: | ---: |
| DBpedia | https://dbpedia.org/sparql | 107.279 s | 10 |
| Wikidata | https://query.wikidata.org/sparql | 25.713 s | 10 |

With the project environment active and `OPENROUTER_API_KEY` set, run both
commands from the repository root. Each makes ten paid model calls. The CLI
returns a nonzero exit status for an incomplete run and saves partial results.

```bash
python cli.py evaluate --graph dbpedia --benchmark qald9plus --language de
python cli.py evaluate --graph wikidata --benchmark qald9plus --language de
```

The first DBpedia run scored five pairs (F1 0.800). HTTP 502 interrupted
reference requests for 135 and 171 and the prediction request for 160.
A separate replay of those three pairs with the saved queries took 58.271 s
and used no extra model calls. It recovered one hit and two empty results.
The reported DBpedia scores combine these three pairs with the original five.
All 14 scored reference sets matched the earlier reference check.

Live data and model responses can change. For an offline check, run the
following command in a directory containing the saved comparison files.
For DBpedia, use the merged results from the replay to reproduce the table.

```bash
text2sparql evaluate graphrelay reference.json predicted.json -l "['de']"
```

The raw responses, queries, errors, timings and result sets are local under
`results/`. To verify the hit rate, count the question IDs with matching
nonempty sets in `reference.json` and `predicted.json` and divide by ten.
