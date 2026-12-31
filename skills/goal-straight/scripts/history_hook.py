"""Synchronous project hooks. Never start a subprocess or a network request."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guidance
from answer import inspect_answer
from common import (
    digest,
    dump,
    parse,
    project_root,
    regular,
    replace_file,
    require,
    rows,
    snapshot,
)
from history import CONSULT, SUMMARY, anchors, directed, prepare_turn, relevant, request_text, summary

from memory import CHOICES, Project, log_turn, read_history, receipt_for, turn_log

PROMPT, BEFORE, STOP = "UserPromptSubmit", "PreToolUse", "Stop"


def recall(parts, prompt="", turn=""):
    return summary(*read_history(parts), prompt, turn=turn)


def context(event, text):
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def deny(reason):
    return {
        "hookSpecificOutput": {
            "hookEventName": BEFORE,
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def again(data, warning):
    # Stop continues an already emitted answer. It cannot retract one. Never loop.
    if data.get("stop_hook_active"):
        return {
            "systemMessage": "This turn lacks a successful check. Do not claim closure." + warning[:700]
        }
    return {"decision": "block", "reason": warning}


def fail(event, data):
    warning = "Cannot read project history. Check .project-memory, version and permissions. Disclose the missing check."
    if event == BEFORE:
        return deny(warning)
    if event == "SessionStart":
        return {"systemMessage": warning}
    return again(data, warning)


def editing(data):
    """Guard structured edit calls, without interpreting arbitrary shell commands."""
    tool = data.get("tool_name")
    payload = data.get("tool_input")
    if not isinstance(payload, dict) or tool not in ("apply_patch", "Edit", "Write"):
        return False
    if tool == "apply_patch":
        patch = (
            payload.get("command")
            or payload.get("input")
            or payload.get("patch")
            or payload.get("patch_text")
        )
        return isinstance(patch, str) and bool(
            re.search(r"^\*\*\* (?:Add|Update|Delete) File:", patch, re.M)
        )
    return bool(payload.get("file_path") or payload.get("path"))


def review_needed(root, key):
    if not key:
        return ""
    p = Project(root)
    q = p.book.get(key)
    if q["status"] in ("cancelled", "paused", "accepted"):
        return (
            f"{key} is {q['status']}. Reopen in-scope regressions or create a related issue for new scope."
        )
    plan = p.book.plans.get(key)
    if plan:
        try:
            if plan.get("spec"):
                p.plan(key)
            else:
                p.current_review(key)
            return ""
        except (ValueError, OSError) as exc:
            return (
                f"{key} evidence changed · {exc}. Repeat brief and review. "
                "For a broken baseline, review without a plan first. Repair it and review again with change."
            )
    if not p.brief(key)["required"]:
        return ""
    return (
        f"{key} has evidence but no current review. Edit skipped. "
        f"Run memory.py brief {key} --template. Inspect callers and existing code with memory.py impact FILE for Python. "
        "Explain reuse or exclusion, difference and test. "
        f"Pipe JSON to memory.py review {key}. Keep the approach if appropriate."
    )


def local_decisions(previous, parts, turn):
    """Only this turn's appended decisions may be consumed without re-delivering the ledger."""
    size = previous.get("size")
    if not turn or type(size) is not int or not 0 < size < len(parts[0]):
        return False
    if digest(parts[0][:size] + b"\0" + parts[1]) != previous.get("version"):
        return False
    extra = list(rows(parts[0][size:]))
    return bool(extra) and all(
        e.get("op") in CHOICES and e.get("turn") == turn and e.get("consent") == "linked" for e in extra
    )


def decision_needed(book, mode, origin, token):
    if book.asking:
        return (
            f"{book.asking['id']} has an open choice. Ask the user and wait for a reply before recording focus or pause. "
            "Read-only exploration can continue. An ask event cannot settle a choice."
        )
    if mode not in ("handoff", "switch") or not origin:
        return ""
    if book.get(origin)["status"] == "accepted":
        return ""
    decision = book.decision(token, origin)
    if decision and decision["op"] != "ask":
        return ""
    if mode == "switch":
        return f"{origin} needs a decision. For an explicit switch use pause, confirmed {token} and resume. Otherwise use stay."
    return (
        f"{origin} unfinished. Turn ID · {token}. Before displacing work record ask and ask for priority. "
        "Use stay with a reason to continue. Retrying alone cannot release this check."
    )


def automatic(data):
    """A Stop continuation is not a fresh user confirmation."""
    prompt = (data.get("prompt") or "").lstrip()
    return bool(
        not prompt
        or data.get("stop_hook_active")
        or prompt.startswith(
            (
                "<hook_prompt",
                "Correct the last response without repeating executed actions.",
                "Current history check missing.",
            )
        )
    )


def reply_link(folder, book, query):
    """Reject clear non-answers. A possible answer never changes focus by itself."""
    absent = ("", "", False)
    if not book.asking or book.asking.get("consent") != "linked":
        return absent
    asked = book.asking["turn"]
    item = next((t for t in turn_log(folder) if t["id"] == asked), None)
    require(item, "Missing question turn")
    question = receipt_for(folder, item)
    delivered = question.get("phase") == "checked"
    if not delivered and not directed(query):
        return absent
    statements = []
    for clause in re.split(r"[，,。；;！!\n]", query):
        if not clause.strip() or CONSULT.search(clause) or SUMMARY.search(clause):
            continue
        if re.search(
            r"(?i)\?|\b(?:why|which|explain|recommend|undecided|wait|hold on|not yet|don't|do not|neither|unsure)\b",
            clause,
        ):
            continue
        statements.append(clause.strip())
    if not statements:
        return absent
    cancel = any(re.match(r"^(?:please |i )?(?:cancel|abandon|terminate)\b", s, re.I) for s in statements)
    targets = {guidance.selected_target(book, s, question.get("order", [])) for s in statements} - {None}
    if len(targets) > 1:
        return absent
    if targets:
        return asked, next(iter(targets))[1], cancel
    # A later turn alone is not a choice. An explicit new direction can supersede
    # the old options, and continuing the original work always identifies its issue.
    if cancel or any(directed(s) for s in statements):
        return asked, "", cancel
    if any(
        guidance.CONTINUES.search(s)
        and re.search(r"(?i)\b(?:current task|main task|original task|original issue)\b", s)
        for s in statements
    ):
        return asked, book.asking["id"], False
    return absent


def handle(root, data):
    event = data["hook_event_name"]
    if event not in (PROMPT, BEFORE, STOP, "SessionStart"):
        return {}
    here = Path(data["cwd"]).resolve()
    if root != here and root not in here.parents:
        return {}
    if root != here and project_root(here) != root:
        return {}
    folder = root / ".project-memory"
    version, parts = snapshot(folder)
    scope = digest([data.get("session_id"), data.get("agent_id")])
    if event == "SessionStart":
        items = turn_log(folder)
        recent = next((t["id"] for t in reversed(items) if t["scope"] == scope), "")
        return context(event, recall(parts, "", recent))
    session, turn = data["session_id"], data["turn_id"]
    require(isinstance(session, str) and session and isinstance(turn, str) and turn, "no-turn")
    checks = folder / ".checks"
    require(not checks.is_symlink(), "Invalid receipt path")
    checks.mkdir(exist_ok=True, mode=0o700)
    name = digest([session, turn, data.get("agent_id")])
    receipt = checks / (name + ".json")
    require(not receipt.is_symlink(), "Invalid receipt file")
    previous = {}
    if receipt.exists():
        try:
            previous = parse(regular(receipt).read_text(encoding="utf8"))
        except ValueError:
            previous = {}
        if not isinstance(previous, dict):
            previous = {}
    # Hosts may assign a fresh host turn to the continuation generated by Stop.
    # Route it back to the same review without minting another user ID.
    if (event == PROMPT and automatic(data) and not previous) or previous.get("continuation"):
        item = next((t for t in reversed(turn_log(folder)) if t["scope"] == scope), None)
        if item and (not previous or previous["continuation"] == item["id"]):
            prior = receipt_for(folder, item)
            if prior.get("phase") == "revise":
                replace_file(receipt, dump({"continuation": item["id"]}))
                receipt = checks / (item["event"] + ".json")
                previous = prior
        if previous.get("continuation"):
            previous = {}
    token = previous.get("turn", "")
    origin = previous.get("origin", previous.get("active_at_read"))
    if event == PROMPT and not automatic(data):
        # Validate before recording. Never create a turn on a tool call, Stop or compaction.
        project = Project(root)
        require(project.version == version, "History changed before registration")
        book, all_cards = project.book, project.cards
        prompt = data.get("prompt") or ""
        query = request_text(prompt)
        reply_to, selected, cancel = reply_link(folder, book, query)
        token = log_turn(folder, name, scope, digest(["agent", data.get("agent_id")]), reply_to)
        text, mode, needed, subject, chosen = prepare_turn(book, all_cards, prompt, turn=token)
        explicit = re.findall(r"[A-Za-z0-9_-]+", query)
        origin = book.active
        edit_issue = subject if subject == origin or subject in explicit else None
        if mode in ("switch", "handoff"):
            edit_issue = origin
        active_at_read = book.active
        record = dict(
            version=version,
            phase="read",
            mode=mode,
            needed=needed,
            edit_issue=edit_issue,
            subject=subject,
            directed=chosen,
            active_at_read=active_at_read,
            origin=origin,
            turn=token,
            choice_issue=selected,
            cancel_requested=cancel,
            size=len(parts[0]),
        )
        if not previous or previous.get("turn") != token:
            replace_file(receipt, dump(record))
        return context(event, text)
    if event == PROMPT:
        return context(event, recall(parts, "", token))
    mode, needed = previous.get("mode", "normal"), previous.get("needed", [])
    edit_issue = previous.get("edit_issue")
    subject = previous.get("subject", edit_issue)
    chosen = previous.get("directed") is True
    active_at_read = previous.get("active_at_read")
    fresh = (
        (previous.get("version") == version or local_decisions(previous, parts, token))
        and previous.get("phase") in ("read", "refresh", "revise")
        and mode in ("compare", "history", "status", "normal", "handoff", "switch")
        and isinstance(needed, list)
    )

    def save(phase, order=None):
        replace_file(
            receipt,
            dump(
                dict(
                    version=version,
                    phase=phase,
                    mode=mode,
                    needed=needed,
                    edit_issue=edit_issue,
                    subject=subject,
                    directed=chosen,
                    active_at_read=active_at_read,
                    origin=origin,
                    turn=token,
                    choice_issue=previous.get("choice_issue", ""),
                    cancel_requested=previous.get("cancel_requested", False),
                    order=order if order is not None else previous.get("order", []),
                    size=len(parts[0]),
                )
            ),
        )

    if event == STOP and previous.get("phase") in ("revise", "unresolved"):
        data = dict(data, stop_hook_active=True)
    if fresh and previous.get("version") != version:
        current, _ = read_history(parts)
        if current.active != active_at_read:
            edit_issue = current.active
            if subject == active_at_read:
                subject = current.active
            active_at_read = current.active
        save("refresh")
    if event == BEFORE and fresh:
        if editing(data):
            book, _ = read_history(parts)
            why = decision_needed(book, mode, origin, token)
            if why:
                return deny(why)
            why = review_needed(root, edit_issue)
            if why:
                return deny(why)
        return {}
    if event == STOP and fresh:
        project = Project(root)
        require(project.version == version, "History changed during inspection")
        issues = inspect_answer(
            project,
            data.get("last_assistant_message"),
            mode,
            needed,
            directed=chosen,
            issue=subject,
            turn=token,
        )
        if issues:
            save("unresolved" if data.get("stop_hook_active") else "revise")
            return again(
                data,
                "Correct the last response without repeating executed actions. Disclose missing verification.\n"
                + "\n".join(issues[:5]),
            )
        # 'checked' means only that this hook ran. It never grants acceptance.
        order = []
        if project.book.asking and token and project.book.asking.get("turn") == token:
            order = guidance.option_order(
                request_text(data["last_assistant_message"]), project.book.asking["options"]
            )
        save("checked" if data.get("last_assistant_message") else "no_message", order)
        return {}
    book, all_cards = read_history(parts)
    text = summary(book, all_cards, "", turn=token)
    if not previous:
        origin = subject = edit_issue = book.active
    else:
        if active_at_read != book.active:
            if subject == active_at_read:
                subject = book.active
            edit_issue = book.active
        needed = [k for k in needed if k in all_cards or k in book.issues]
        if mode == "compare" and previous.get("needed"):
            required = anchors(book, relevant(book, all_cards, edit_issue, ""), edit_issue)
            # A replacement must be checked even when the other required citation
            # is still valid. Preserve unrelated prompt-specific matches.
            held = {all_cards[k].kind for k in needed if k in all_cards}
            for ref in reversed(required):
                kind = all_cards[ref].kind
                if kind in ("design", "test") and kind not in held:
                    needed.append(ref)
                    held.add(kind)
        if mode == "handoff" and not needed:
            needed = [book.active] if book.active else []
    active_at_read = book.active
    if event == STOP:
        save("unresolved" if data.get("stop_hook_active") else "refresh")
        return again(
            data,
            "Current history check missing. Read memory.py show and check the response without repeating actions.",
        )
    save("refresh")
    return deny("Tool skipped. Review missing or updated history before retrying.\n" + text)


def run():
    data = {}
    try:
        data = parse(sys.stdin.read())
        result = handle(Path(sys.argv[1]).resolve(), data)
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
        OverflowError,
    ):
        data = data if isinstance(data, dict) else {}
        result = fail(data.get("hook_event_name"), data)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    run()
