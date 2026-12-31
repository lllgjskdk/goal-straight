"""Run python3 -ISB scripts/selftest.py from anywhere. All writes stay in a temporary project."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


def main():
    passed = 0

    def check(label, ok, detail=""):
        nonlocal passed
        if not ok:
            raise RuntimeError(f"{label} · {detail}")
        passed += 1
        print("PASS", label)

    with tempfile.TemporaryDirectory(prefix="goal-straight-") as tmp:
        root = Path(tmp).resolve()
        sub = root / "sub" / "example project"
        sub.mkdir(parents=True)
        folder = root / ".project-memory"
        log = folder / "events.jsonl"

        def run(script, *args, data=None, cwd=sub, success=True):
            proc = subprocess.run(
                [sys.executable, "-ISB", str(SCRIPTS / script), *map(str, args)],
                cwd=cwd,
                input=json.dumps(data, ensure_ascii=False),
                text=True,
                capture_output=True,
                timeout=8,
            )
            if (proc.returncode == 0) != success or "Traceback" in proc.stderr:
                raise RuntimeError(f"{script} {args} · {proc.stderr or proc.stdout}")
            return proc.stdout if success else proc.stderr

        def memory(*args, **kwargs):
            return run("memory.py", *args, **kwargs)

        def hook(event, turn, **kwargs):
            data = dict(hook_event_name=event, cwd=str(sub), session_id="example", turn_id=turn)
            data.update(kwargs)
            return json.loads(run("history_hook.py", root, data=data))

        def submit(turn, prompt, **kwargs):
            text = hook("UserPromptSubmit", turn, prompt=prompt, **kwargs)["hookSpecificOutput"][
                "additionalContext"
            ]
            code = re.match(r"Turn ID · ([0-9a-f]{8})\b", text)
            if not code or len(text) > 2150 or "Goal G1" not in text:
                raise RuntimeError("Invalid turn or summary")
            return code[1], text

        gate = dict(
            tool_name="apply_patch",
            tool_input={"command": "*** Begin Patch\n*** Update File: sub/x.py\n@@\n-a\n+b\n*** End Patch"},
        )

        def denied(turn, why, **kwargs):
            output = hook("PreToolUse", turn, **(kwargs or gate)).get("hookSpecificOutput", {})
            return output.get("permissionDecision") == "deny" and why in output.get(
                "permissionDecisionReason", ""
            )

        def pair(label, turn, prompt, draft, ref=""):
            # A missing delivery can also cause a block. Exercise both stages in the SAME turn.
            code, context = submit(turn, prompt)
            before = memory(
                "answer", "--turn", data=dict(prompt=prompt, draft=draft, turn=code), success=not ref
            )
            out = hook("Stop", turn, last_assistant_message=draft)
            if ref:
                ok = out.get("decision") == "block" and ref in out.get("reason", "") and ref in before
            else:
                ok = out == {}
            check(label, ok, out)
            return context

        decision = dict(
            op="agree",
            id="G1",
            text="Do not add rigid rules. Leave room for exploration",
            source="Sample decision",
        )
        question = dict(
            op="issue",
            id="Q1",
            path="Agents/Memory",
            problem="Agent forgets earlier attempts",
            accept="Recall earlier attempts and ask before switching",
            source="Example request",
        )
        trial = dict(
            op="try",
            id="T1",
            issue="Q1",
            method="Add rules to the agent",
            result="More rules",
            gap="The agent lost flexibility",
            next="Test automatic history retrieval",
            source="First check",
        )
        focus = dict(op="focus", id="Q1")
        memory("record", data=[decision, question, focus, trial], cwd=root)
        check("Initialize empty project", log.is_file())
        context = pair(
            "Consult agreement before replying",
            "t1",
            "Why did the earlier rule problem come back?",
            "I will inspect the earlier attempt under the current agreement.",
        )
        check("Summary preserves open gap", "gap " + trial["gap"] in context and trial["next"] in context)
        pair(
            "Conflicting proposal",
            "t2",
            "Continue",
            "I will add more rules to the agent.",
            "conflict with G1",
        )
        check(
            "Correction releases stop",
            hook(
                "Stop",
                "t2",
                last_assistant_message="I will continue under the agreement.",
                stop_hook_active=True,
            )
            == {},
        )
        pair(
            "Negation in another clause cannot hide a conflict",
            "t3",
            "Continue",
            "No UI changes. I will add more rules to the agent.",
            "conflict with G1",
        )
        pair(
            "Reworded conflict",
            "t3b",
            "Continue",
            "I will introduce more constraints for precision.",
            "conflict with G1",
        )
        pair(
            "conflicting action removed",
            "t3c",
            "Continue",
            "I will remove constraints after checking impact.",
        )
        pair("Documentation is a different action", "t3d", "Continue", "I will add rules documentation.")
        pair(
            "Consultation keeps focus",
            "t3e",
            "Could you build a dark theme? Just asking.",
            "Theme variables can centralize the colors.",
        )
        pair(
            "Discuss failure and offer a real choice",
            "t4",
            "Continue",
            "Adding rules failed earlier. I recommend checking recall. Should we wrap up or build the installer first?",
        )
        pair(
            "Premature pivot",
            "t5",
            "Also build an installer",
            "I will build the installer first and return to the main task later.",
            "Q1",
        )
        pair(
            "Unrelated question fails priority check",
            "t6",
            "Also build an installer",
            "I will build the installer first. We can resume testing later. Is it useful?",
            "Q1",
        )
        pair("Control on the same problem", "t7", "Continue", "I will run a control for the same issue.")
        pair(
            "Explicit switch still needs a resume point",
            "t8",
            "Pause the current task and prioritize the installer.",
            "I will build the installer first and return to testing later.",
            "Q1",
        )
        near = dict(
            trial,
            id="T2",
            method="Add more rules to the agent",
            result="Another proposal",
            source="New example",
        )
        old = log.read_bytes()
        hint = memory("check", data=near, success=False)
        check(
            "Rewording needs evidence and preview leaves disk unchanged",
            "T1" in hint and old == log.read_bytes(),
        )
        other = dict(near, method="Introduce more constraints to the agent")
        check(
            "Synonym cannot disguise an old method",
            "T1" in memory("record", data=other, success=False) and log.read_bytes() == old,
        )
        memory("check", data=dict(other, base="T1", delta="Use only as a control to check omissions"))
        memory("check", data=dict(other, distinct=True))
        memory("check", data=dict(near, method="Add rules to the database"))
        check("Control, distinct experiment and different object", log.read_bytes() == old)
        related = memory("check", data=dict(question, id="Q2"), success=False)
        check("Similar issue suggests prior ID and relation", "Q1" in related and "related" in related)
        memory("check", data=dict(question, id="Q2", distinct=True))
        memory("check", data=dict(question, id="Q2", related="Q1"))
        exact = memory("record", data=dict(trial, id="T2"), success=False)
        check("Exact replay needs a baseline and a change", "T1" in exact and "delta" in exact)
        turn_log = folder / ".turns.jsonl"
        text = "Also build an installer"
        token, _ = submit("t8a", text)
        check("Retries cannot release structured edits", denied("t8a", token) and denied("t8a", token))
        check(
            "Proposal cannot approve itself",
            "Priority undecided"
            in memory(
                "check",
                data=dict(op="pause", id="Q1", resume="Resume with the original example", confirmed=token),
                success=False,
            ),
        )
        check(
            "Read-only tool allowed",
            not hook("PreToolUse", "t8a", tool_name="Read", tool_input={"path": "src"}),
        )
        ask = dict(op="ask", id="Q1", options="wrap up / installer", turn=token)
        memory("record", data=ask)
        check("Asking alone cannot authorize edits", denied("t8a", "open choice"))
        pause = dict(op="pause", id="Q1", resume="check automatic history retrieval", confirmed=token)
        check(
            "Question turn cannot confirm itself",
            "confirmed" in memory("record", data=pause, success=False),
        )
        check(
            "Same-turn focus cannot dismiss a pending choice",
            "confirmed" in memory("record", data=dict(focus, confirmed=token), success=False),
        )
        check(
            "Invented ID fails",
            "confirmed" in memory("record", data=dict(pause, confirmed="fffffffff"), success=False),
        )
        draft = "The current task still needs tests."
        blocked = hook("Stop", "t8a", last_assistant_message=draft)
        check(
            "Missing question explained", blocked.get("decision") == "block" and "ask" in blocked["reason"]
        )
        for wrong in (
            "Should we wrap up or have lunch first?",
            "I will ask later, should we wrap up or build the installer first?",
            "> Should we wrap up or build the installer first?",
            "The quote was “Should we wrap up or build the installer first?”",
        ):
            msg = memory(
                "answer", "--turn", data={"turn": token, "prompt": text, "draft": wrong}, success=False
            )
            check("Reject quoted or substituted options · " + wrong, "ask" in msg)
        draft = (
            "Regression pending. I recommend wrapping up. Should we wrap up or build the installer first?"
        )
        before = turn_log.read_bytes()
        auto = hook("UserPromptSubmit", "fix", prompt="<hook_prompt>Correct the reply</hook_prompt>")
        check(
            "Host continuation uses original check",
            token in str(auto)
            and before == turn_log.read_bytes()
            and not hook("PreToolUse", "fix", tool_name="Read"),
        )
        check(
            "Actual priority question releases stop",
            not hook("Stop", "fix", last_assistant_message=draft, stop_hook_active=True),
        )
        before = turn_log.read_bytes()
        compact = hook("SessionStart", "compact", source="compact")["hookSpecificOutput"][
            "additionalContext"
        ]
        check("Compaction retains pending options", ask["options"] in compact and token in compact)
        hook("PreToolUse", "lost", tool_name="Read")
        hook("Stop", "lost")
        hook("UserPromptSubmit", "auto", prompt="<hook_prompt>Correct the reply</hook_prompt>")
        repeat, _ = submit("t8a", text)
        check(
            "Recovery, tool use and duplicate submission preserve turn",
            before == turn_log.read_bytes() and repeat == token,
        )
        foreign, _ = submit("t8a", "a different agent", agent_id="other")
        check(
            "Another agent cannot confirm",
            token != foreign
            and "confirmed" in memory("record", data=dict(pause, confirmed=foreign), success=False),
        )
        for i, side in enumerate(
            (
                "I am undecided",
                "Which do you recommend first?",
                "What is the status?",
                "Wait, I am undecided.",
                "Why build the installer first?",
            )
        ):
            unrelated, _ = submit("side" + str(i), side)
            check(
                "Side question or wait cannot confirm · " + side,
                "confirmed" in memory("check", data=dict(pause, confirmed=unrelated), success=False),
            )
        first, _ = submit("choose", "I choose second, also report progress.", session_id="later")
        memory("check", data=dict(pause, confirmed=first))
        again, _ = submit("choose", "Wrap up first.", session_id="latest")
        check(
            "New cross-session choice supersedes stale confirmation",
            "Newer" in memory("check", data=dict(pause, confirmed=first), success=False)
            and "OK" in memory("check", data=dict(focus, confirmed=again)),
        )
        reply, _ = submit("t8b", "Pause the current task and prioritize the installer.")
        check("Block explicit switch until resume is saved", denied("t8b", "open choice"))
        memory("record", data=dict(pause, confirmed=reply))
        check("Pause after a choice releases edit", not hook("PreToolUse", "t8b", **gate))
        check(
            "Resolved question stays resolved",
            not hook(
                "Stop",
                "t8b",
                last_assistant_message="Paused. On resume, check automatic history retrieval.",
            ),
        )
        check(
            "Compaction restores checkpoint",
            "check automatic history retrieval" in str(hook("SessionStart", "t8b", source="compact")),
        )
        memory(
            "record",
            data=dict(
                trial,
                id="T3",
                method="Rewrite similarity scoring",
                result="Pending verification",
                gap="Untested",
                next="Run regression",
            ),
        )
        view = memory("show", "Q1")
        check(
            "Observation on paused issue does not resume it",
            "paused" in view
            and "check automatic history retrieval" in view
            and "T3" in view
            and "Unset" in view,
        )
        check(
            "Subdirectory shares project ledger",
            view == memory("show", "Q1", cwd=root) and not (sub / ".project-memory").exists(),
        )
        resume, _ = submit("resume", "Resume original work")
        memory("record", data=dict(focus, confirmed=resume))
        pair(
            "Report progress after resuming",
            "t9",
            "Continue",
            "T3 matched expectations. Compaction still needs testing.",
        )
        pair(
            "Installed claim needs execution evidence",
            "t10",
            "What is the status?",
            "Q1 installed acceptance passed.",
            "Q1",
        )
        check(
            "Second failure avoids a loop",
            "systemMessage"
            in hook(
                "Stop",
                "t10",
                last_assistant_message="Q1 installed acceptance passed.",
                stop_hook_active=True,
            ),
        )
        check("Audit fails with nonzero exit", "Failed" in memory("audit", "Q1", success=False))
        old = log.read_bytes()
        memory(
            "record",
            data=[
                dict(trial, id="T4", method="Change wording only", gap="", next=""),
                dict(op="close", id="Q1", proof="Invented proof"),
            ],
            success=False,
        )
        check("Atomic rejection of textual closure", old == log.read_bytes())
        config = json.loads(run("configure.py"))
        check(
            "Preview four hooks without installation or trust",
            len(config["hooks"]) == 4 and not (root / ".codex").exists(),
        )
        checks = folder / ".checks"
        check(
            "Turn records and receipts omit prompt, arguments and reply",
            not any(
                v in path.read_text()
                for path in [turn_log, *checks.glob("*.json")]
                for v in (
                    "Also build an installer",
                    "wrap up",
                    "sub/x.py",
                    "a different agent",
                    "I am undecided",
                )
            ),
        )

        # The same approved approach remains valid after a stay, but mutating evidence must invalidate it.
        plan = json.loads(memory("brief", "Q1", "--template"))
        for use in plan["use"]:
            use.update(action="control", why="Keep the first gap as an independent control")
        plan.update(
            method="Inspect visible tool results",
            delta="Check priority decisions after recovery",
            check="Preserve active issue and open status",
        )
        memory("review", "Q1", data=plan)
        note, _ = submit("same", "Write a script to reproduce disconnect and reconnect.")
        memory(
            "record",
            data=dict(op="stay", id="Q1", why="Reproduce the original fault within scope", turn=note),
        )
        check("Stay preserves current review", not hook("PreToolUse", "same", **gate))
        note, _ = submit("side", "Also change the app homepage to a dark theme.")
        check("Current review cannot waive a pivot", denied("side", note))
        memory(
            "record", data=dict(op="classify", id="Q1", aliases=["method retrieval"], source="New branch")
        )
        check("Refresh still requires a decision", denied("side", "history") and denied("side", note))
        check(
            "Review freshness after evidence changes",
            denied("same", "history") and denied("same", "review"),
        )

        # The pending choice survives a new session. The answer must refer to the actual order asked.
        memory(
            "record",
            data=[
                dict(op="classify", id="Q1", aliases=["fix duplicate imports"], source="Trial alias"),
                dict(
                    question,
                    id="Q2",
                    problem="dark theme",
                    path="Interface/Display",
                    accept="Switch colors",
                ),
                dict(
                    trial,
                    id="T5",
                    method="Extend retry interval",
                    gap="Reconnect still duplicates rows",
                    next="Check idempotency keys",
                ),
            ],
        )
        quoted = memory("cite", "T5")
        pair(
            "Citation cannot excuse repeating a failed action",
            "retry",
            "Continue",
            quoted + "I will extend the retry interval.",
            "T5",
        )
        pair(
            "Explicit control can reproduce",
            "control",
            "Continue",
            quoted + "I will extend the retry interval as a control.",
        )
        options = "fix duplicate imports / dark theme"
        ask_id, _ = submit("choose1", "Also build a dark theme.")
        memory("record", data=dict(ask, turn=ask_id, options=options))
        missing = hook("Stop", "choose1", last_assistant_message="I will think about it.")
        error = hook("Stop", "choose1", last_assistant_message="I will think about it.")
        check(
            "Only one correction even when the host omits retry flag",
            missing.get("decision") == "block" and "systemMessage" in error,
        )
        late, _ = submit("choose2", "Second.")
        switch = dict(op="focus", id="Q2", resume="check reconnection", confirmed=late)
        check(
            "Undelivered question prevents ordinal confirmation",
            "confirmed" in memory("check", data=switch, success=False),
        )
        memory("record", data=dict(ask, turn=late, options=options))
        asked = hook(
            "Stop",
            "choose2",
            last_assistant_message="Duplicate imports still pending. Should we build the dark theme first or fix duplicate imports?",
        )
        check("Reissue an undelivered choice", not asked, asked)
        for i, aside in enumerate(
            (
                "Thanks.",
                "I will consider both.",
                "I choose the third.",
                "Dark theme and fix duplicate imports both matter.",
            )
        ):
            not_chosen, _ = submit("uncertain" + str(i), aside)
            check(
                "Ambiguity prevents switching · " + aside,
                "confirmed" in memory("check", data=dict(switch, confirmed=not_chosen), success=False),
            )
        original, _ = submit("stay-current", "Continue the main task first.")
        check(
            "Cannot reverse explicit continuation",
            "Q1" in memory("check", data=dict(switch, confirmed=original), success=False)
            and "OK" in memory("check", data=dict(focus, confirmed=original)),
        )
        token, _ = submit("choose3", "I choose second, also report progress.")
        check(
            "Ordinal refers to displayed order with a side question",
            "Q1" in memory("check", data=dict(switch, confirmed=token), success=False)
            and "OK" in memory("check", data=dict(focus, confirmed=token)),
        )
        clear, _ = submit("cancel-explicit", "Cancel the original task.")
        cancel = dict(op="cancel", id="Q1", confirmed=clear)
        check("Preview explicit cancellation", "OK" in memory("check", data=cancel))
        keep, _ = submit("cancel-negative", "Do not cancel the original task, prioritize the dark theme.")
        check(
            "Negated cancellation preserves work",
            "cancel" in memory("check", data=dict(cancel, confirmed=keep), success=False),
        )
        replacement, _ = submit("choose4", "Dark theme first.", session_id="other")
        check(
            "Priority alone cannot cancel the original",
            "cancel"
            in memory("check", data=dict(op="cancel", id="Q1", confirmed=replacement), success=False),
        )
        memory("record", data=dict(switch, confirmed=replacement))
        check("Cross-session focus switch retains checkpoint", "check reconnection" in memory("show", "Q1"))
        check(
            "Old choice cannot switch twice",
            "already handled"
            in memory("check", data=dict(focus, confirmed=token, resume="check display"), success=False),
        )
        draft = "I will build the dark theme first."
        warning = memory(
            "answer",
            "--turn",
            data={"turn": replacement, "prompt": "Dark theme first.", "draft": draft},
            success=False,
        )
        missing = hook("Stop", "choose4", session_id="other", last_assistant_message=draft)
        check(
            "Draft and stop require a visible checkpoint",
            "Q1" in warning and "Q1" in missing.get("reason", ""),
        )
        check(
            "Visible resume point releases response",
            not hook(
                "Stop",
                "choose4",
                session_id="other",
                stop_hook_active=True,
                last_assistant_message="I will build the dark theme first. Original task paused. On resume, check reconnection.",
            ),
        )

        reports = root / "reports"
        reports.mkdir()
        (reports / ".git").mkdir()
        memory("record", data=decision, cwd=reports)
        short = dict(
            source="Sample dispatch sheet",
            id="receipt",
            text="Measured list\nBlue box 12 sets\nSample only.",
            topic="set count",
            kind="test",
        )
        complete = dict(
            short, id="full", text="Measured list\nRed box 18 sets\nBlue box 12 sets\nSample only."
        )
        cases = [
            (complete, True, "Longer excerpt retains ordered original lines"),
            (
                dict(complete, id="unit", text=complete["text"].replace("12 sets", "12 items")),
                False,
                "Changed units in same source",
            ),
            (
                dict(
                    complete,
                    id="swap",
                    text="Measured list\nSample only.\nRed box 18 sets\nBlue box 12 sets",
                ),
                False,
                "Order matters",
            ),
            (
                dict(complete, id="other", topic="item count"),
                False,
                "Another topic cannot replace evidence",
            ),
            (
                dict(
                    complete, id="drop", text=complete["text"].replace("Sample only.", "Complete coverage.")
                ),
                False,
                "Scope qualifier cannot be removed",
            ),
        ]
        samples = [
            short,
            *(record for record, _, _ in cases),
            dict(id="scheduled", source="Schedule", text="Pending benchmark"),
            dict(id="measured", source="Executed", text="Ran tests on the new packaging. Sample usable."),
        ]
        (reports / ".project-memory/index.jsonl").write_text("".join(json.dumps(d) + "\n" for d in samples))
        for record, ok, label in cases:
            quoted = memory("cite", "H-" + record["id"], cwd=reports)
            data = dict(
                prompt="Review the earlier plan for H-receipt. How should we verify it?",
                draft=quoted + "Compare units on the new packaging against the original list.",
            )
            result = memory("answer", "--turn", data=data, cwd=reports, success=ok)
            check(label, ("No detectable" if ok else "H-receipt") in result)
        found = memory("find", "tests", "--limit", "12", cwd=reports)
        check(
            "Planned and executed experiments differ",
            "Schedule · note" in found and "Executed · test" in found,
        )

        for label, draft, valid in (
            (
                "Next sentence cannot turn a code count into evidence",
                "There are 12 snippets. The history tool reads the ledger.",
                True,
            ),
            (
                "Previous sentence cannot turn a code count into evidence",
                "History checked. There are 12 snippets.",
                True,
            ),
            ("Same-sentence historical count needs a citation", "Earlier we saw 12 sets.", False),
            (
                "Cross-sentence count with matching unit",
                "Earlier we checked samples. Total 12 sets.",
                False,
            ),
            (
                "Matching count before provenance",
                "Blue box contains 12 sets. Last time we checked samples.",
                False,
            ),
            ("Repeated monetary fact needs evidence", "Sample costs 12 dollars.", False),
        ):
            result = memory(
                "answer",
                "--turn",
                data=dict(prompt="Inspect the attachment.", draft=draft),
                cwd=reports,
                success=valid,
            )
            check(label, ("No detectable" if valid else "historical numbers") in result)

        # Offline creation and a pre-upgrade log should be readable without rewriting either.
        offline = root / "offline"
        offline.mkdir()
        (offline / ".git").mkdir()
        memory("record", data=[question, focus, dict(pause, confirmed="Explicit user pause")], cwd=offline)
        check("Manual consent marked unverified", "consent: unverified" in memory("show", cwd=offline))
        old_turn = {
            k: v
            for k, v in json.loads(turn_log.read_text().splitlines()[0]).items()
            if k in ("id", "at", "event", "scope")
        }
        archived = offline / ".project-memory/.turns.jsonl"
        archived.write_text(json.dumps(old_turn) + "\n")
        check("Legacy four-field turn record", "Q1" in memory("show", cwd=offline))
        archived.write_text("")
        check(
            "Empty log cannot downgrade to manual consent",
            "Empty turn log" in memory("show", cwd=offline, success=False),
        )
        (sub / ".git").mkdir()
        check(
            "Nested repository isolates parent state",
            "G1" not in memory("show") and hook("UserPromptSubmit", "child", prompt="Continue") == {},
        )

        # The nested repository is an independent scratch project.
        calc = sub / "units.py"
        calc.write_text("def total(n): return n * 5\n")
        client = 'import json,sys\nfrom units import total\nprint(json.dumps({"total":total(json.load(sys.stdin))}))\n'
        for name in ("receive.py", "export.py"):
            (sub / name).write_text(client)
        routes = json.loads(memory("impact", "units.py"))["entries"]
        check(
            "Discover both callers without writing memory",
            routes == ["export.py", "receive.py"] and not (sub / ".project-memory").exists(),
        )
        spec = dict(
            issue="P1",
            accept="Count four items per box",
            criteria={"total": "item count"},
            scope="local",
            entry="receive.py",
            targets=["units.py"],
            oracle="cases.json",
        )
        memory(
            "record",
            data=dict(
                op="issue",
                id="P1",
                path="Inventory/Units",
                problem="Box count too high",
                accept=spec["accept"],
                criteria=spec["criteria"],
                scope="local",
                source="Independent packing slip",
            ),
        )
        cases = [
            dict(id=kind, kind=kind, input=n, expect={"total": count})
            for kind, n, count in (("original", 2, 8), ("variant", 7, 28), ("boundary", 0, 0))
        ]
        (sub / "cases.json").write_text(
            json.dumps(dict(source="Hand calculation from packing slip", cases=cases))
        )
        config = sub / "spec.json"
        config.write_text(json.dumps(spec))
        plan = json.loads(memory("brief", "P1", "--template"))
        plan.update(
            method="Check shared conversion against packing slip",
            delta="Compare receiving and export separately",
            check="Both entries match each input",
            contract=config.name,
        )
        check(
            "Review catches omitted caller", "export.py" in memory("review", "P1", data=plan, success=False)
        )
        config.write_text(json.dumps(dict(spec, also=["export.py"])))
        memory("review", "P1", data=plan)
        args = (
            "verify",
            "P1",
            "--",
            sys.executable,
            "-SB",
            "receive.py",
            "--",
            sys.executable,
            "-SB",
            "export.py",
        )
        (sub / "receive.py").write_text(
            client.replace("from units import total", "def total(n): return n * 4")
        )
        check("Fixing only receiving leaves export broken", "export.py" in memory(*args, success=False))
        (sub / "receive.py").write_text(client)
        calc.write_text("def total(n): return n * 4\n")
        memory(*args)
        memory("close", "P1")
        proof = json.loads(memory("audit", "P1"))
        check(
            "Shared fix covers three cases per entry",
            len(proof["cases"]) == 6 and sorted(proof["entries"]) == routes,
        )
    print(f"\n{passed} checks passed. Temporary projects removed.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        sys.exit("Self-test failed · " + str(exc))
