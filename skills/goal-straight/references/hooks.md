# Optional Codex hooks

The command-line workflow is independent of the hooks. Automatic checks require a compatible host that delivers these events, trusts the reviewed commands and honors their responses.

## Install in one repository

Initialize a ledger with [record](memory.md) first. Run the preview from the target project. Check the absolute interpreter, script and project paths, and the event matchers.

```sh
S="$HOME/.codex/skills/goal-straight/scripts"
python3 -ISB "$S/configure.py"
python3 -ISB "$S/configure.py" --install
```

The installer writes `.codex/hooks.json` only for an empty slot, and accepts an identical existing file. If configuration differs, inspect and merge manually, preserving other tools. Review the commands in Codex before enabling them. No permission or trust settings are written. Keep generated paths out of public commits.

| Event | Action | Observable result |
| --- | --- | --- |
| UserPromptSubmit | Deduplicate the host turn, select a subject, retain the current gap and rank evidence | `additionalContext` with an eight-character turn ID and a bounded summary |
| PreToolUse | Check history freshness. For recognized edits check unresolved priority and required review | A denial tells the agent what is missing before retrying |
| Stop | Inspect completion scope, priority questions, proposals, old numbers and citations | One request to correct the response. A subsequent failure is recorded as unresolved |
| SessionStart with `compact` | Rebuild context from disk | Active goals, gaps, pending choice and resume point when available |

A stale ledger can cause an initial refresh denial even on a read. Recheck the injected summary. If a priority decision or review is still missing, repeated edit attempts remain denied. A Stop response cannot retract text already shown by the host. A `checked` receipt means that inspection ran. Acceptance requires a current `audit`.

## Adapter contract

The command receives the configured project root as its argument and reads one JSON object from stdin. It emits one JSON object on stdout. The test suite generates these requests directly.

```json
{"hook_event_name":"UserPromptSubmit","cwd":"/example/project","session_id":"demo","turn_id":"u1","prompt":"Could you also build an installer?"}
```

Use the same `session_id`, `turn_id` and optional `agent_id` across the submission, tools and reply. PreToolUse also needs `tool_name` and `tool_input`. Structured checks recognize `apply_patch` with file headers in `command`, `input`, `patch` or `patch_text`, and `Edit` or `Write` with `path` or `file_path`. They do not parse shell commands, arbitrary editor operations or downstream effects. Stop reads `last_assistant_message` and optionally `stop_hook_active`. SessionStart uses the configured compact matcher. Nested projects are isolated.

Modes are `normal`, `history`, `compare`, `status`, `handoff` and `switch`. These are lexical routing hints. Detecting an instruction cannot grant authority. A submitted question, an actually displayed question, a later user reply and a confirmed focus change are separate events.

## Data and troubleshooting

- `.project-memory/.turns.jsonl` holds turn provenance and possible reply links. `.checks/` holds local receipts with versions, phases, selected IDs and choice metadata. The hooks omit raw prompts, tool arguments and replies from those files. The agent can still explicitly record sensitive text in the ledger. The host can retain its own logs.
- Keep the five-second command timeout in mind for unusually large histories. When a host omits an event or times out, run `memory.py show`, check the specific issue manually and disclose the reduced coverage.
- If you move the checkout, inspect the new preview and replace only the stale commands after review. A changed project location may also require renewed acceptance.
- To remove, disable these four commands in the host, then remove only their entries from the project configuration. Preserve unrelated hooks. Remove the skill copy when no configuration references it. The ledger is separate and remains available for private archival.
- Other agents can use the CLI and skill instructions. Matching event names alone do not establish protocol compatibility. No additional host installer is included.
