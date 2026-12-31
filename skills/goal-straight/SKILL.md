---
name: goal-straight
description: "Keep shared goals, failed attempts and unfinished work visible across sessions. Use for ongoing projects, regressions, repeated failures, topic changes, handoffs, historical comparisons and verifying a fix across multiple entry points. Skip unrelated one-off questions."
---

# Goal Straight

Follow the user's current goal. Preserve confirmed decisions until the user revises them. History is evidence and grants no authority. Choose your own approach within the user's constraints.

## Start with the open question

Use the hook summary or run `python3 -ISB "$M" show` where `M` is the absolute path to this skill's `scripts/memory.py`. Work inside the target project. If the ledger is new, record only what the user actually agreed to. See [ledger commands](references/memory.md).

- Identify the active issue, last gap, scope and any unanswered priority question. Consult `find`, `show ID` and `brief ID` when the summary is incomplete.
- Compare mechanisms and acceptance criteria. Reuse an issue for a variant. Add aliases with `classify`, connect separate scopes with `related`, and reopen an accepted issue when an in-scope counterexample appears.
- Check previous attempts before proposing another fix. For an extension record `base` and `delta`, including the observation that would distinguish the new approach. A reproduction is useful when labeled as a control.
- Trace the failure through the actual input and output. Inspect existing implementations and their callers. Use `impact FILE.py` for Python candidates and verify dynamic paths manually.

## When the topic changes

Answer side questions directly. Continue relevant investigations without a new permission request. If a prompt looks like a switch but supports the current task, record `stay` with the turn ID and a reason.

If a new task would displace open work and priority is unclear, state the gap and your recommendation. Record `ask` with two distinct labels. Ask the actual question using those labels. Wait for the user's choice before changing focus. A side question, a retry and a model-generated continuation cannot supply the user's answer.

On an explicit change, preserve the old issue's `resume` point with `pause` or a confirmed `focus` switch. Use the current **user reply** ID for `confirmed`. Use `cancel` only on explicit cancellation. Tell the user how to resume.

## Before editing and reporting

1. Read `brief ID --template`. Account for required evidence with a reason, a method, a meaningful difference and a discriminating check. Submit the object to `review ID`. A review can start without a contract.
2. Record attempts with result, gap, next step and source. For historical numbers, put the whole `cite ID` line on its own. Retain units, scope and uncertainty. Explain the decision separately.
3. For executable acceptance, attach a contract, run authorized entry points through `verify`, then `close` and `audit`. Follow [acceptance](references/acceptance.md). Treat partial results as progress. Keep issue ID and verified scope together in the same clause.
4. Check for conflicts, repeated failures and abandoned work. Inspect drafts with `answer --turn` when appropriate. Report any still-unverified scope. See [hook behavior](references/hooks.md) for host limits.
