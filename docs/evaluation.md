# What improved and how to reproduce it

## Public checks

From the checkout root run `make test` or use these commands separately.

```sh
python3 -ISB skills/goal-straight/scripts/selftest.py
python3 -ISB tests/test_hooks.py
python3 -ISB tests/demo.py
```

The initial English release was exercised on macOS with Python 3.9.6. All three programs create disposable projects. None needs a model key or a network service.

| Program | What it checks | Local release result |
| --- | --- | --- |
| [Self-test](../skills/goal-straight/scripts/selftest.py) | CLI subprocesses, ledger validation, choices, citations, audit freshness and multiple entry points | 98 named checks passed |
| [Hook tests](../tests/test_hooks.py) | Repeated structured edits, long histories, conflicting configurations, repeat installation, linked memory files and quoted instructions | 6 test methods passed |
| [Discount example](../tests/demo.py) | Field-level evidence, caller coverage, scope and invalidation | Detected misleading explanations at both entries, then matched six local observations after a shared fix |

These counts measure different things. A negative test succeeds when a faulty action is rejected. Six observations in the demo come from three inputs at two entry points. The tests use simulated host payloads and real subprocesses. They do not measure the behavior of a running model, production adoption or the reliability of a particular editor's event delivery.

## What the negative controls catch

| Change one detail | Expected behavior |
| --- | --- |
| Vary a failed action's wording | Link the previous attempt and explain the difference |
| Change the action's object | Allow independent work when the previous match no longer applies |
| Mention a forbidden action as an example | Keep room for discussion and counterexamples |
| Ask about lunch instead of the recorded installer option | Keep the priority question pending |
| Answer “second” after reversing the displayed order | Follow the order actually shown |
| Quote the right number with the wrong unit | Reject the changed evidence |
| Add a row while retaining the same source, topic, original lines and order | Accept the fuller excerpt |
| Patch only the first caller | Identify the remaining failure in the second entry |
| Reintroduce a defect after acceptance | Invalidate the previous audit |

During English adaptation, a shared pair of letters could make unrelated option labels appear to match. The visible question now needs the normalized option labels. This intentionally trades paraphrase tolerance for clearer confirmation. An explicitly named evidence ID could also be ranked correctly but omitted from a comparison check. The comparison path now considers named records when determining relevance.

## Earlier private comparison

The precursor was developed against project conversations in another language. The following figures summarize a small internal replay. They are included to document why the mechanisms exist. Original prompts, replies and operational files remain private. These figures cannot be independently regenerated from this repository.

| Measure on the same 16 de-identified prompts | Earlier revision | Revised precursor |
| --- | ---: | ---: |
| Prompts retrieving every designated excerpt in isolation | 16/16 | 16/16 |
| Prompts retrieving every designated excerpt in a mixed history | 15/16 | 16/16 |
| Independently composed, supported drafts allowed by the checker | 14/16 | 16/16 |

The retrieval set had 36 designated excerpts across the 16 prompts. One mixed-history prompt lost a longer table. The revised selection preserves related longer excerpts when possible. For the draft check, evidence was selected from the original material before consulting the checker's requested IDs. One draft cited an executed test while the checker expected a planned test. Another supplied a complete table while the checker expected a shorter excerpt. Both errors were false rejections.

The same prompts were used during development and retesting. There was no randomized trial or held-out user population. The small sample cannot establish a reduction in real-world project drift, time saved, model accuracy or productivity. Passing a supported draft alone says nothing about false acceptance. The public tests include deliberately corrupted counterparts to make that distinction visible.

## How to evaluate your own workflow

1. Freeze a baseline and an independent set of prompts before modifying retrieval.
2. For each prompt identify the issue, relevant evidence, documented gaps and acceptable next action. Keep alternate valid sources separate.
3. Replay in isolation and with unrelated records. Measure complete retrieval per prompt and inspect missing excerpts.
4. Write supported answers without reading the tool's suggested IDs. Pair them with one-change corruptions such as swapped units, a missing limitation or a claim about an untested deployment.
5. Report false acceptance and false rejection separately. Count unique prompts separately from repeated hook calls. Track new regressions after every change.
6. For a live host trial, record delivery failures, unwanted interruptions and missed switches with user consent. Publish only de-identified, authorized aggregate results.
