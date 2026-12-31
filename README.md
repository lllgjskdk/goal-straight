# Goal Straight

**Keep the goal visible when the conversation gets long.**

Goal Straight gives coding agents a project-local record of what the user agreed to, what failed, and what still needs proof. It combines an English agent skill, a Python CLI, optional Codex hooks and executable acceptance checks.

[Try the demo](#try-it-in-a-temporary-project) · [Install](#install-the-skill) · [CLI guide](skills/goal-straight/references/memory.md) · [Hook protocol](skills/goal-straight/references/hooks.md) · [Acceptance](skills/goal-straight/references/acceptance.md) · [Evaluation](docs/evaluation.md)

## A correct total can hide a wrong answer

A store gives members a ten-credit discount. A voucher saves the same amount. Both customers pay 90 credits. An agent fixes the total and says the voucher customer received a **membership** discount. A test that compares only prices will pass.

The [runnable example](tests/demo.py) preserves the failed approach, makes the explanation a separate criterion and checks both the receipt and the preview.

| Step | What you can observe |
| --- | --- |
| Check only the amount | All three inputs match while a customer still gets a misleading explanation. |
| Review the proposed fix | The shared pricing function has a second caller missing from the plan. |
| Check amount and reason | Both screens fail the voucher case on `reason`. |
| Fix the shared function | Two entry points match three independently specified cases each. |
| Claim a live deployment | The draft check rejects a live claim backed by local results. |
| Put back the defect | A fresh audit rejects the old receipt without rerunning the application. |

## Try it in a temporary project

Use Python 3.9 or later on macOS or Linux. The runtime uses the standard library. No account, API key, vector database or package installation is needed for the examples.

```sh
git clone https://github.com/lllgjskdk/goal-straight.git
cd goal-straight
python3 -ISB tests/demo.py
```

The demo prints the failures it expects to catch and exits successfully only if the checks behave as described. It creates and removes its own scratch project. To run the complete public checks from the repository root, use `make test` or the [individual commands](docs/evaluation.md#public-checks).

## What changes in a real conversation

| Failure pattern | How Goal Straight helps | What still needs judgment |
| --- | --- | --- |
| A new idea displaces unfinished work | The summary leads with goals, active issue, remaining gap and next step. A pending choice survives compaction. | Decide whether the request is a side question, a prerequisite or a real switch. |
| An old approach returns under a new name | Record the method, observable result, gap and next experiment. A repeated method needs a link to its baseline and a concrete difference. | Distinguish a controlled reproduction from an unproductive retry. |
| A familiar bug appears with new details | Search by issue, topic, aliases, earlier outcomes and shared implementation. Reopen regressions inside the accepted scope. | Decide whether two symptoms have the same cause. |
| An attractive idea conflicts with an agreement | Bring active agreements into the review. Flag some explicit conflicts in the draft. | Interpret the latest user decision and record what it replaces. |
| A number travels between examples | Keep cited claims with their case, unit, qualifiers and source. | Check whether the source itself is accurate. |
| “Fixed” outlives its evidence | Bind an acceptance plan to actual entries, independent examples and file versions. Audit before reporting. | Verify that criteria capture the user's real need. |

The agent chooses how to investigate and implement. A recorded decision can change when the user changes direction. No model weights are updated. The project supplies context and checks a small set of observable transitions.

## Install the skill

From this repository, copy only the skill directory into a free local slot. The command leaves an existing installation untouched.

```sh
dest="$HOME/.codex/skills/goal-straight"
mkdir -p "$HOME/.codex/skills"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    cp -R skills/goal-straight "$dest"
fi
M="$dest/scripts/memory.py"
```

Start a new session in your target repository. Ask the agent to use `$goal-straight`. For another agent, provide [SKILL.md](skills/goal-straight/SKILL.md) and point it at the same CLI. The hook installer targets Codex. Other hosts need a compatible event adapter.

### Start a ledger

For a safe first run, use this fictional issue in a temporary directory. The same commands work at a real project root with your own approved facts. Keep the shell variable `M` from installation.

```sh
sandbox="$(mktemp -d)"
cd "$sandbox"
python3 -ISB "$M" record <<'JSON'
[
  {"op":"agree","id":"G1","text":"Explain the discount shown to the customer","source":"Example brief"},
  {"op":"issue","id":"Q1","path":"Pricing/Attribution","problem":"Voucher shown as membership","accept":"Both screens show the correct amount and discount reason","source":"Example ticket"},
  {"op":"focus","id":"Q1"},
  {"op":"try","id":"T1","issue":"Q1","method":"Compare totals alone","result":"Amounts match","gap":"Two discounts have the same amount","next":"Check the displayed reason","source":"Sample inspection"}
]
JSON
python3 -ISB "$M" show
python3 -ISB "$M" find "voucher"
python3 -ISB "$M" cite T1
python3 -ISB "$M" brief Q1 --template
```

The ledger lives under `.project-memory/`. Open `focus.md` for the current state and `attempts.md` for the sequence of experiments. Use the CLI to change state. The Markdown files are generated views. The CLI can run without a host or hooks.

### Add automatic checks when useful

Inside a project with a nonempty ledger, preview the commands first.

```sh
python3 -ISB "$(dirname "$M")/configure.py"
```

After reviewing paths, use `--install` in the intended project and review the commands in the host's hook settings. The installer preserves differing configurations. It never grants trust. See [installation, recovery and removal](skills/goal-straight/references/hooks.md).

### Example handoff

> **User** · Could you also make an installer?
>
> **Agent** · The receipt is correct, but preview still labels vouchers as membership. I recommend finishing that check first. Should I fix preview or build the installer first?
>
> **User** · How long would packaging take?
>
> **Agent** · I need to check signing and packaging dependencies before estimating. The priority choice is still open.
>
> **User** · Build the installer first.
>
> **Agent** · I saved the preview case. When we resume, run the voucher input through both screens and compare the displayed reason.

The pending question is a deliberate decision by the agent. The hook can check for a visible question and a later reply. Only the user can decide the priority.

## What improved in the original project

A small private replay compared two earlier revisions on the same sixteen prompts with unrelated history mixed in. Complete retrieval of designated evidence went from **15/16 to 16/16**. Supported drafts allowed through went from **14/16 to 16/16**. The two false rejections involved a planned test and an expanded excerpt. These are development observations from an earlier language version. They do not estimate the English edition's effect on real users. [Read the methods, caveats and public reproductions](docs/evaluation.md).

## How the pieces fit

```text
User request -> project summary -> agent investigates and chooses an approach
                       ^                          |
                       |                          v
              project ledger <--- choice, attempt, review and evidence
                       |                          |
                       v                          v
                draft inspection           verify -> close -> audit
```

- [Architecture](docs/architecture.md) explains retrieval, state transitions, stale evidence and extension points.
- [Memory reference](skills/goal-straight/references/memory.md) covers events, examples and the CLI.
- [Acceptance guide](skills/goal-straight/references/acceptance.md) documents multi-entry verification and external evidence.
- [Security and privacy](SECURITY.md) covers the trust boundary. [Contributing](CONTRIBUTING.md) explains how to add a regression.

## Limits

Goal Straight cannot guarantee recall, infer user intent reliably or prove a business outcome from local tests. Its English language checks are heuristic. Long summaries omit evidence. Hooks depend on delivery and trust, and structured edit checks do not intercept arbitrary shell writes. A model receiving the summary can see its contents. Keep confidential material out of records. Review every program before running `verify`, which launches real processes with your permissions.

## License

[MIT](LICENSE) · Copyright 2026 lllgjskdk
