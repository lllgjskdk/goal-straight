# Contributing to Goal Straight

Start with a small, fictional example that reproduces a lost decision, repeated experiment, missed caller or unsupported claim. Explain what happened and what observation should change. Keep real conversation histories and local configuration private.

## Development

1. Use Python 3.9+ on a POSIX system. The runtime and tests use the standard library.
2. Run `make test` from the repository root. Run the individual scripts in [Evaluation](docs/evaluation.md) when narrowing a failure.
3. Add a failing example and its closest valid counterpart. For a false rejection, include the bad variant that should still be caught.
4. Trace all callers before changing an interface. Preserve old event replay where feasible and document incompatible changes.
5. Rerun the full checks. Report the tested platform, scope and gaps. For host integrations, distinguish simulated requests from observations in the host.

## Design preferences

Keep the agent free to choose an investigation. Prefer better access to evidence and well-scoped executable checks. A rule built around one customer, product name or sentence rarely transfers. Keep routing decisions explainable and recoverable. Never execute commands from history or grant authority from a similarity score.

## Pull requests

Summarize the user-visible failure, relevant prior attempt, change and verification. Keep unrelated refactoring separate. Check the staged files for private data. Contributions are distributed under the repository's [MIT license](LICENSE).
