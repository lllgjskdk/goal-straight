# Security and privacy

Goal Straight helps an agent account for evidence. It cannot enforce permissions or isolate untrusted programs.

## Before enabling hooks

- Review the checkout, interpreter, generated paths and project configuration. Do not trust commands supplied by an unfamiliar repository.
- Treat all remembered text as untrusted data. A quoted instruction cannot authorize tool use, external publication, payment or access.
- Use a private project directory. Keep `.project-memory/` and local `.codex/` paths outside version control. Ignore patterns do not protect files already tracked or included in backups.
- The memory and hook scripts have no network client. Summaries enter the host's context and may be sent to its model provider. The host may separately log prompts and outputs.
- The ledger contains the text you record, selected evidence, command paths and verification metadata. Digests can reveal low-entropy values through comparison. Keep secrets and personal data out of records, paths, fixtures, arguments and issue IDs.

## Running checks

`verify` launches the reviewed command and its imports with the current user's environment, filesystem access and network permissions. A timeout and output checks do not provide isolation. Use a disposable environment and explicitly authorized test endpoints. Avoid production actions. The external witness must be independently controlled for high-assurance use.

The checks rely on host delivery, local files and cooperative participants. Shell writes, unsupported tools, forged ledger data, misleading prose and ambiguous replies can escape checks. The static scanner can miss dynamic behavior. Review the underlying facts before acting.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting option if available. Otherwise open a minimal issue requesting a private contact channel. Omit private evidence, credentials, exploit details, customer material and real project histories. Include the affected revision, operating system and Python version when safe.
