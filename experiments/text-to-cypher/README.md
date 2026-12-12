# Can a model find the query?

`cg-check-answers` shows that the graph holds the answers to `questions/`. This asks a model the same
questions in plain words, runs the Cypher it writes (read-only) and scores the rows against the
same right answers, so the two can be compared question by question.

The model gets one of three contexts: `names` (labels, relationships and properties, no meaning),
`guide` (`docs/schema-guide.md`) or `starters` (the guide and the starter queries). It may try three
times: an error or an empty result goes back to it. It may also say `CANNOT`, which is the right reply
to a question the graph has a known gap for.

| Word | Means |
|---|---|
| right | exactly the right answer |
| close | recall and precision both at least 80% |
| part / wrong | some / none of it right |
| empty / failed / refused | no rows / no usable query / `CANNOT` |

How to run it: the head of `run.py`. Records: one folder per run, with the setup and the prompt.
