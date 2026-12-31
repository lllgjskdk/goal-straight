# Architecture and design decisions

The core is a replayable project ledger. The CLI and hooks read the same files and use the same checks. There is no background service, embedding index or model provider.

## State and derived views

| Local path under `.project-memory/` | Role |
| --- | --- |
| `events.jsonl` | Ordered decisions, issues, attempts, reviews, executions and closure records |
| `index.jsonl` | Optional curated evidence with provenance and replacement links |
| `focus.md` and `attempts.md` | Regenerable human-readable views |
| `.turns.jsonl` | Turn provenance and possible links to pending questions |
| `.checks/` | Per-event delivery and inspection receipts |
| `.lock` | Exclusive writer marker |

The snapshot version covers the event bytes and optional index. A write validates all events and derived views before replacing the ledger. Individual files are replaced atomically. Interrupted updates across several files can leave old views. Use `render` after checking the source files. Version checks prevent normal concurrent changes from silently overwriting a decision. A party able to rewrite all project files can also rewrite its evidence.

## Following an issue

```text
open -> active -> paused -> active
           |                   |
           +---- review <------+
                    |
               verify each entry
                    |
            matching run -> close -> accepted -> audit
                                        |
                                counterexample -> reopen
```

The same issue can accumulate many observations and controls. Explicit corrections retire a record from live evidence while retaining provenance. A review binds the active agreements and relevant evidence to the intended experiment. If its basis changes, refresh the decision. A plan can name dependencies even before the implementation changes. Verification captures the tested versions. A later audit compares against those versions.

A single active focus keeps handoffs legible. An agent may investigate alternatives or add observations on paused issues. A pending question changes what structured edits can proceed. Confirmation depends on turn provenance, the delivered question and the selected option when identifiable. A human or agent still needs to check the meaning of the answer.

## Retrieval and context budget

1. Parse the current request apart from fenced examples, blockquotes and common pasted formats. Select a likely issue using explicit IDs, aliases and overlapping evidence. Keep the active issue visible even when another subject ranks higher.
2. Score lexical matches with document frequency and length normalization. Combine ranked lists for body, topic, identifier and recency. Boost the issue and related records. These scores order candidates only.
3. Reserve space for core state before filling the 2,150-character budget. Prefer the latest attempt, relevant designs and experiments, then recent evidence and ranked records. Retrieve full records when truncation matters.
4. Distinguish scheduled tests from measured results. An expanded source excerpt can support a shorter one when source, issue, topic and kind agree and original rows remain in order.
5. Keep suggestions separate from decisions. Candidate similarity never grants a user authorization, changes an existing agreement or accepts an issue.

## Module map

All modules live in [the skill scripts folder](../skills/goal-straight/scripts/).

| Module | Responsibility |
| --- | --- |
| `common.py` | JSON parsing, hashing, file checks, root selection and writes |
| `memory.py` | CLI, transitions, snapshots, reviews, execution bookkeeping and audit |
| `history.py` | Evidence cards, query routing, retrieval, excerpts and bounded summaries |
| `guidance.py` | English lexical normalization, action comparisons and priority questions |
| `answer.py` | Draft inspection, attribution, scope, possible drift and completion claims |
| `impact.py` | Bounded Python AST inspection without importing project modules |
| `acceptance.py` | Contracts, oracles, explicit command validation, case runner and observations |
| `history_hook.py` | Event routing, refresh, turn provenance and correction behavior |
| `configure.py` | Preview and project-scoped hook installation |
| `selftest.py` | Portable black-box regression tests |

## Extension points

For a new language, start with paired positive and negative examples for routing, negation, quoted questions and equivalent actions. Keep existing event meanings stable. For another host, map the session, agent, turn and event identifiers and test retry semantics. For a new application, write a read-only adapter around the real entry and keep expected results independent. Extend the static scanner only when its results can be validated against actual callers.

The current implementation replays files from disk. Large ledgers can increase hook latency. The context limit bounds the output size, not the amount read. Measure latency before using this on a large archive.
