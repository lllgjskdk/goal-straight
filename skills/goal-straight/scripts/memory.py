"""Local, append-only project decisions and trials. Run anywhere in a project."""

import argparse
import os
import re
import sys
import time
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acceptance
import answer
import guidance
import history
import impact
from common import (
    digest,
    dump,
    field,
    ident,
    locked,
    now,
    parse,
    project_root,
    regular,
    replace_file,
    require,
    rows,
    snapshot,
)

TURN = re.compile(r"[a-f0-9]{8}")
KEY = re.compile(r"[a-f0-9]{64}")
CHOICES = ("ask", "stay", "focus", "pause", "cancel")


def turn_log(folder):
    """User submissions only. An absent log supports offline use, a damaged log does not."""
    path = folder / ".turns.jsonl"
    require(not path.is_symlink(), "Turn log cannot be linked")
    if not path.exists():
        return []
    items = list(rows(regular(path).read_bytes()))
    require(items, "Empty turn log. Check records")
    seen, events = set(), set()
    for t in items:
        legacy = set(t) == {"id", "scope", "event", "at"}
        require(
            legacy or set(t) == {"id", "scope", "event", "at", "owner", "reply_to"}, "Malformed turn log"
        )
        require(
            TURN.fullmatch(ident(t))
            and all(isinstance(t[k], str) and KEY.fullmatch(t[k]) for k in ("scope", "event")),
            "Invalid turn ID",
        )
        if not legacy:
            require(isinstance(t["owner"], str) and KEY.fullmatch(t["owner"]), "Invalid turn origin")
            require(t["reply_to"] == "" or t["reply_to"] in seen, "Invalid pending turn order")
        field(t, "at")
        require(t["id"] not in seen and t["event"] not in events, "Duplicate turn record")
        seen.add(t["id"])
        events.add(t["event"])
    return items


def log_turn(folder, event, scope, owner, reply_to=""):
    """Serialize with event writers, preserve old questions, deduplicate host retries."""
    require(KEY.fullmatch(event) and KEY.fullmatch(scope) and KEY.fullmatch(owner), "Invalid turn origin")
    until = time.monotonic() + 1.0
    while True:
        try:
            with locked(folder):
                items = turn_log(folder)
                ids = set()
                for item in items:
                    if item["event"] == event:
                        require(item["scope"] == scope, "Inconsistent turn origin")
                        return item["id"]
                    ids.add(item["id"])
                short = event[:8]
                counter = 0
                while short in ids:
                    counter += 1
                    short = digest([event, counter])[:8]
                require(not reply_to or reply_to in ids, "Missing pending turn")
                items.append(
                    dict(id=short, scope=scope, event=event, at=now(), owner=owner, reply_to=reply_to)
                )
                replace_file(folder / ".turns.jsonl", "".join(dump(t) + "\n" for t in items))
                return short
        except ValueError:
            if time.monotonic() >= until or not (folder / ".lock").is_file():
                raise
            time.sleep(0.02)


def receipt_for(folder, item):
    checks = folder / ".checks"
    require(not checks.is_symlink(), "Invalid receipt directory")
    path = checks / (item["event"] + ".json")
    if not path.exists() and not path.is_symlink():
        return {}
    value = parse(regular(path).read_text(encoding="utf8"))
    require(isinstance(value, dict) and value.get("turn") == item["id"], "Receipt differs from turn")
    return value


def category(value):
    parts = [p.strip() for p in value.split("/")]
    require(len(parts) >= 2 and all(parts), "Use category/subcategory")
    return " / ".join(parts)


def normalize(value):
    return re.sub(r"[\W_]+", "", value.casefold())


class Ledger:
    def __init__(self, turns=()):
        self.goals, self.issues, self.trials = {}, {}, {}
        self.active = None
        self.identifiers, self.retired = set(), {}
        self.plans, self.runs, self.pending = {}, {}, {}
        self.events = []
        self.by_method, self.by_topic = {}, {}
        self.turns = {t["id"]: t for t in turns}
        self.latest = {t["scope"]: t["id"] for t in self.turns.values()}
        self.asking = None

    def bind(self, e, *, confirm=False):
        """Validate provenance and order only. The caller still checks the user's actual words."""
        op = e["op"]
        if confirm:
            token = field(e, "confirmed")
            require(e.get("turn", token) == token, "Turn differs from confirmed")
        else:
            token = e.get("turn")
            if op == "stay" and token is None and len(self.latest) == 1:
                token = next(iter(self.latest.values()))
        if not self.turns:
            require(
                not any(x.get("consent") == "linked" for x in self.events),
                "Missing turn log. Restore it first",
            )
            e["consent"] = "unverified"
            if token is not None:
                e["turn"] = field(e, "confirmed" if confirm else "turn")
            return
        key = "confirmed" if confirm else "turn"
        require(
            isinstance(token, str) and token in self.turns, f"{key} requires the turn ID in the summary"
        )
        require(e.get(key, token) == token, f"{key} cannot contain whitespace")
        scope = self.turns[token]["scope"]
        require(self.latest[scope] == token, f"Stale {key}. Check the current user turn")
        if self.asking and (confirm or op == "ask"):
            asked = self.asking.get("turn")
            if self.asking.get("consent") == "linked":
                require(asked in self.turns, "Missing pending turn record")
                reply = self.turns[token]
                original = self.turns[asked]
                require(
                    scope == original["scope"]
                    or (reply.get("owner") and reply["owner"] == original.get("owner")),
                    "Another agent cannot set confirmed for this choice",
                )
                if confirm:
                    require(
                        reply.get("reply_to") == asked,
                        "Use the reply turn for confirmed after the question. A side question cannot settle a choice",
                    )
                    latest = next(
                        t
                        for t in reversed(self.turns.values())
                        if t.get("reply_to") == asked and t.get("owner") == reply.get("owner")
                    )
                    require(
                        latest["id"] == token,
                        "Newer cross-session reply available. Check the original message",
                    )
                else:
                    require(
                        token != asked and list(self.turns).index(token) > list(self.turns).index(asked),
                        "Ask again on a later turn",
                    )
        e.update(turn=token, consent="linked")

    def decision(self, turn, key):
        """A retry, a decision on another issue or an old ask cannot unlock this turn."""
        if not turn or not key:
            return None
        for event in reversed(self.events):
            if event["op"] not in CHOICES or event.get("turn") != turn or event.get("consent") != "linked":
                continue
            if event.get("previous", event["id"]) == key:
                return event
        return None

    def relatives(self, issue):
        return {
            i for i, q in self.issues.items() if q["related"] == issue or self.get(issue)["related"] == i
        }

    def apply(self, e, *, replay=False, internal=False):
        op, key = field(e, "op"), ident(e)
        require(op == e["op"], "Operation names cannot contain whitespace")
        if op in ("review", "start", "run", "accept"):
            require(replay or internal, "Only review, verify and close can generate receipts")
            q = self.get(key)
            if op == "review":
                require(
                    q["status"] not in ("accepted", "cancelled", "paused"),
                    "Resume or reopen the issue first",
                )
                self.plans[key] = e
                if e.get("spec"):
                    q["contract"] = e["spec"]
                self.runs.pop(key, None)
                self.pending.pop(key, None)
            elif op == "start":
                require(
                    key in self.plans and digest(self.plans[key]) == e["plan"], "Missing verification plan"
                )
                self.pending[key] = e
                self.runs.pop(key, None)
            elif op == "run":
                require(
                    key in self.pending and digest(self.pending[key]) == e["start_id"],
                    "Receipt does not match current run",
                )
                self.runs[key] = e
                del self.pending[key]
            else:
                run = self.runs.get(key)
                require(not self.asking or key != self.asking["id"], "Resolve the pending choice first")
                require(
                    run and digest(run) == e["proof"] and acceptance.passed(run),
                    "Missing successful verification",
                )
                require(q["status"] not in ("accepted", "cancelled", "paused"), "State prevents closure")
                q.update(status="accepted", verified=e["proof"], note=field(e, "note"))
                if self.active == key:
                    self.active = None
        else:
            self._ordinary(e, replay)
        self.events.append(e)

    def _ordinary(self, e, replay):
        require(isinstance(e, dict), "Expected JSON objects")
        op, key = field(e, "op"), field(e, "id")
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,48}", key), "Use letters, numbers, _ or - in IDs")
        if op in ("agree", "issue", "try"):
            require(
                key not in self.identifiers and not key.startswith("H-"),
                f"ID {key} already exists. Inspect history first",
            )
            self.identifiers.add(key)
            source = field(e, "source")
        if not replay:
            require(
                "consent" not in e and "previous" not in e,
                "Turn verification metadata is generated internally",
            )
            if "distinct" in e:
                require(type(e["distinct"]) is bool, "Expected boolean distinct")
        if op == "agree":
            text = field(e, "text")
            if "replaces" in e:
                old = field(e, "replaces")
                require(old in self.goals, "Replaced agreement missing or inactive")
                self.retired[old] = key
                del self.goals[old]
            self.goals[key] = (text, source)
            return
        if op == "try":
            issue = field(e, "issue")
            q = self.get(issue)
            # Logging an observation is not permission to resume work.
            require(q["status"] not in ("accepted", "cancelled"), "Reopen this issue first")
            for k in ("method", "result"):
                field(e, k)
            require(isinstance(e.get("next"), str), "Specify next")
            if e.get("gap"):
                field(e, "next")
            if "kind" in e:
                require(e["kind"] in history.KINDS, "Invalid kind")
            if "topic" in e:
                field(e, "topic")
            require(e["issue"] == issue, "Issue ID cannot contain whitespace")
            require(isinstance(e.get("gap"), str), "Record gap. Use an empty string only if no gap remains")
            method_key = (issue, normalize(e["method"]))
            topic_key = (issue, e.get("topic"))
            previous = [
                i
                for i in self.by_method.get(method_key, []) + self.by_topic.get(topic_key, [])
                if i not in self.retired
            ]
            if previous and not e.get("base"):
                raise ValueError(
                    f"Method already recorded in {previous[-1]}. Reuse it or specify base and delta"
                )
            if not replay and not previous and not e.get("distinct"):
                near = [
                    i
                    for i, t in self.trials.items()
                    if i not in self.retired
                    and t["issue"] == issue
                    and guidance.same_action(t["method"], e["method"], strict=True)
                ]
                if near and e.get("base") not in near:
                    raise ValueError(
                        f"Same action as {near[-1]}. Explain with base and delta or use distinct:true for an independent experiment"
                    )
            if "base" in e or "delta" in e:
                require(ident(e, "base") in self.trials, "Original attempt missing")
                field(e, "delta")
                if not replay:
                    require(e["base"] not in self.retired, "Attempt superseded")
                    require(not previous or e["base"] in previous, "Reference the matching attempt")
            if "replaces" in e:
                old = ident(e, "replaces")
                require(
                    old == e.get("base")
                    and old in self.trials
                    and old not in self.retired
                    and self.trials[old]["issue"] == issue,
                    "Corrections require a valid base for the same issue",
                )
                self.retired[old] = key
            self.by_method.setdefault(method_key, []).append(key)
            if e.get("topic"):
                self.by_topic.setdefault(topic_key, []).append(key)
            self.trials[key] = e
            q["last"] = key
            if q["status"] == "open":
                q["status"] = "in progress"
            return
        if op == "issue":
            related = e.get("related")
            problem = field(e, "problem")
            if related is not None:
                self.get(ident(e, "related"))
            elif not replay and not e.get("distinct"):
                near = [
                    ref
                    for ref, other in self.issues.items()
                    if any(
                        guidance.score(problem, text) >= 0.75
                        for text in (other["problem"], *other["aliases"])
                    )
                ]
                if near:
                    raise ValueError(
                        f"Similar to {', '.join(near[:3])}. Reuse the ID, provide related or confirm independence with distinct:true"
                    )
            if "scope" in e:
                require(e["scope"] in acceptance.SCOPES, "Invalid scope")
            if "criteria" in e:
                require(isinstance(e["criteria"], dict) and e["criteria"], "List acceptance criteria")
                for k in e["criteria"]:
                    field(e["criteria"], k)
            self.issues[key] = dict(
                scope=e.get("scope"),
                criteria=e.get("criteria"),
                problem=problem,
                accept=field(e, "accept"),
                status="open",
                source=source,
                aliases=[],
                last=None,
                related=related,
                note="",
                path=category(field(e, "path")),
            )
        q = self.get(key)
        if op in ("issue", "classify"):
            aliases = e.get("aliases", [])
            require(
                isinstance(aliases, list) and all(isinstance(a, str) and a.strip() for a in aliases),
                "Expected aliases as a list of nonempty strings",
            )
            if op == "classify":
                field(e, "source")
                require(aliases or "path" in e, "Provide aliases or path")
                if "path" in e:
                    path = category(field(e, "path"))
                    if path != q["path"]:
                        q["aliases"].append(q["path"])
                    q["path"] = path
            q["aliases"] = list(dict.fromkeys(q["aliases"] + [" ".join(a.split()) for a in aliases]))
            return
        if op == "reopen":
            require(q["status"] in ("accepted", "cancelled"), "Issue still open")
            self.plans.pop(key, None)
            self.runs.pop(key, None)
            self.pending.pop(key, None)
            q.pop("verified", None)
            q.update(
                status="open", last=None, note=f"Reopened · {field(e, 'reason')} · {field(e, 'source')}"
            )
            return
        require(q["status"] not in ("accepted", "cancelled"), "Consider reopen first")
        if op in ("ask", "stay"):
            require(key == self.active, "Use ask or stay on the unfinished active issue")
            detail = field(e, "options" if op == "ask" else "why")
            if not replay:
                require(answer.explanation(detail), "Provide actual options or a reason to continue")
                if self.asking:
                    require(
                        op == "ask" and detail == field(self.asking, "options"),
                        "Pending choice. Record focus or pause after checking the user's reply",
                    )
                self.bind(e)
            if op == "ask":
                self.asking = e
            return
        if op == "focus":
            switching = self.active and self.active != key
            if not replay and (self.active or q["status"] == "paused" or self.turns or "confirmed" in e):
                self.bind(e, confirm=True)
                if self.active:
                    e["previous"] = self.active
            if switching:
                current = self.issues[self.active]
                require(
                    e.get("confirmed"),
                    f"Confirm switching away from unfinished {self.active} · {current['problem']}",
                )
                current.update(status="paused", note=f"{field(e, 'resume')} · {field(e, 'confirmed')}")
            self.active = key
            q.update(status="active", note="")
            self.asking = None
            return
        if op in ("pause", "cancel") and not replay:
            self.bind(e, confirm=True)
            if self.active == key:
                e["previous"] = key
        if op == "pause":
            q.update(status="paused", note=f"{field(e, 'resume')} · {field(e, 'confirmed')}")
        elif op == "cancel":
            q.update(status="cancelled", note=field(e, "confirmed"))
        elif op == "close":
            require(
                q["last"] and not self.trials[q["last"]]["gap"].strip(),
                "Unverified legacy entry or unresolved gap",
            )
            require(q["status"] != "paused", "Resume the issue first")
            require(replay, "Text cannot establish closure. Run review, verify and memory.py close ID")
            evidence = [field(e, k) for k in ("original", "variant", "boundary", "proof")]
            require(normalize(evidence[0]) != normalize(evidence[1]), "Add an independent variant")
            q.update(
                status="accepted", note="Legacy note without current verification · " + " · ".join(evidence)
            )
        else:
            raise ValueError(f"Unknown operation {op}")
        if key == self.active:
            self.active = None
            self.asking = None

    def get(self, key):
        require(key in self.issues, f"Unknown issue {key}")
        return self.issues[key]

    def summary(self, only=None):
        lines = [
            "# Agreements and issues",
            "",
            "Generated from the local events.jsonl ledger.",
            "",
            "## Active agreements",
            "",
        ]
        for i, (g, s) in self.goals.items():
            lines.append(f"- **{i}** {g} 〔{s}〕")
        if not self.goals:
            lines.append("No confirmed agreement recorded.")
        lines += ["", "## Focus", "", self.active or "Unset. Follow the current request."]
        if self.asking:
            lines += [
                "",
                "## Pending choices",
                "",
                f"{self.asking['id']} · {field(self.asking, 'options')}",
            ]
        unverified = dict.fromkeys(e["id"] for e in self.events if e.get("consent") == "unverified")
        if unverified:
            lines += [
                "",
                "## Unverified turns",
                "",
                ", ".join(unverified) + " · consent: unverified. No hook turn evidence.",
            ]
        if only:
            self.get(only)
        for i in sorted(self.issues, key=lambda x: (x != self.active, self.issues[x]["path"], x)):
            if only and only != i:
                continue
            q = self.issues[i]
            lines.extend(
                [
                    "",
                    f"### {i} · {history.label(q)} · {q['path']}",
                    "",
                    f"{q['problem']} 〔{q['source']}〕",
                    "",
                    f"- Acceptance · {q['accept']}",
                ]
            )
            if q["aliases"]:
                lines.append("- Related terms · " + ", ".join(q["aliases"]))
            if q["related"]:
                lines.append("- Related issues · " + q["related"])
            if q["note"]:
                lines.append("- Status evidence · " + q["note"])
            if i in self.plans:
                p = self.plans[i]
                lines.append(f"- Decision · {p['method']} · {p['delta']} · {p['check']}")
                if p.get("spec"):
                    spec = p["spec"]
                    lines.append("- Entries · " + ", ".join(acceptance.entries(spec)))
                    for path, reason in spec.get("exclude", {}).items():
                        lines.append(f"- Excluded · {path} · {reason}")
            if i in self.pending:
                lines.append("- Incomplete receipt prevents closure")
            elif i in self.runs:
                lines.append(
                    "- Last verification · "
                    + acceptance.describe(self.runs[i])
                    + ". Run audit to check freshness"
                )
            if q["last"]:
                t = self.trials[q["last"]]
                lines.append(f"- Latest attempt · {q['last']} · {field(t, 'result')}")
                if t["gap"].strip() and q["status"] not in ("cancelled", "accepted"):
                    lines += ["- Gap · " + field(t, "gap"), "- Next · " + field(t, "next")]
        return "\n".join(lines) + "\n"

    def methods(self, only=None):
        lines = ["# Approaches and evidence", "", "Chronological record including corrected results."]
        for i, t in self.trials.items():
            if only and t["issue"] != only:
                continue
            lines.extend(["", f"## {i} · {t['issue']} · {field(t, 'method')}", ""])
            if i in self.retired:
                lines.append(f"- Corrected by {self.retired[i]}. Retained for provenance")
            if t.get("base"):
                lines.append(f"- Extends {t['base']} · {field(t, 'delta')}")
            lines.extend(
                [
                    "- Result · " + field(t, "result"),
                    "- Open gap · " + (field(t, "gap") if t["gap"].strip() else "None found in scope"),
                    "- Next · " + (field(t, "next") if t["next"].strip() else "None"),
                    "- Source · " + field(t, "source"),
                ]
            )
        for e in self.events:
            if only and e["id"] != only:
                continue
            if e["op"] == "review":
                lines.extend(["", f"## {e['id']} · Review · {e['recorded']}", ""])
                for use in e["use"]:
                    lines.append(f"- {use['ref']} · {use['action']} · {use['quote']} · {use['why']}")
                lines.append(
                    f"- Approach, difference and test · {e['method']} · {e['delta']} · {e['check']}"
                )
                if e.get("change"):
                    lines.append("- Baseline change · " + e["change"])
            if e["op"] in ("ask", "stay"):
                detail = field(e, "options" if e["op"] == "ask" else "why")
                lines.append(f"- {e.get('turn', 'offline')} · {e['op']} · {e['id']} · {detail}")
            if e["op"] == "run":
                lines.extend(
                    ["", f"- {e['id']} · {e['end']} · {acceptance.describe(e)} · {digest(e)[:12]}"]
                )
        return "\n".join(lines) + "\n"


class Project:
    def __init__(self, root, new=False):
        self.root = Path(root).resolve()
        self.folder = self.root / ".project-memory"
        self.version, self.parts = snapshot(self.folder, allow_new=new)
        self.turns = turn_log(self.folder)
        self.book, self.cards = read_history(self.parts, self.turns)
        require(
            all(e.get("turn") in self.book.turns for e in self.book.events if e.get("consent") == "linked"),
            "Missing referenced turn. Restore the turn log",
        )

    def confirmation(self, event):
        key = event.get("confirmed")
        if event.get("op") not in ("focus", "pause", "cancel") or key not in self.book.turns:
            return
        receipt = receipt_for(self.folder, self.book.turns[key])
        require(receipt, "No submission receipt for confirmed")
        asked = self.book.turns[key].get("reply_to")
        if asked and event["op"] == "cancel":
            require(
                receipt.get("cancel_requested"),
                "Turn order alone cannot support cancellation. Pause with a resume point if needed",
            )
        if asked and not self.book.asking:
            following_pause = (
                not self.book.active
                and event["op"] == "focus"
                and any(e["op"] == "pause" and e.get("turn") == key for e in self.book.events)
            )
            require(following_pause, "This choice was already handled. Check the current decision")
        if not self.book.asking and self.book.active:
            require(receipt.get("mode") != "handoff", "Priority undecided. Record ask or stay first")
        selected = receipt.get("choice_issue")
        if selected:
            if event["op"] == "focus":
                require(event["id"] == selected, f"Confirmation conflicts with selected {selected}")
            else:
                require(event["id"] != selected, f"User chose to continue {selected}. Check their words")

    def store(self, changes, internal=False, preview=False):
        hints = []
        for event in changes:
            require(isinstance(event, dict), "Each item must be a JSON object")
            event["recorded"] = now()
            if not internal:
                self.confirmation(event)
            self.book.apply(event, internal=internal)
            if not internal and event["op"] in ("issue", "try"):
                if len(hints) < 12:
                    hints.extend(guidance.hints(self.book, event))
                elif len(hints) == 12:
                    hints.append(
                        "Showing twelve similarity hints. Run check in smaller batches for more. Exact checks still apply to every event."
                    )
        history.cards(self.book, self.parts[1])
        # Finish validating all event-derived views before the source of truth is
        # committed. A malformed view target must not leave a failed command recorded.
        focus = self.book.summary()
        methods = self.book.methods()
        for name in (".gitignore", "focus.md", "attempts.md"):
            view = self.folder / name
            if view.exists() or view.is_symlink():
                regular(view)
        if preview:
            return hints
        base = self.parts[0].decode()
        log = (
            base
            + ("\n" if base and not base.endswith("\n") else "")
            + "".join(dump(e) + "\n" for e in changes)
        )
        ignored = self.folder / ".gitignore"
        if not ignored.exists():
            replace_file(ignored, "*\n")
        require(
            snapshot(self.folder, allow_new=True)[0] == self.version, "History changed before save. Reload"
        )
        if changes:
            replace_file(self.folder / "events.jsonl", log)
        replace_file(self.folder / "focus.md", focus)
        replace_file(self.folder / "attempts.md", methods)
        return hints

    def basis(self, key):
        # Preserve unrelated work. A changed goal, linked attempt, scope or index invalidates the decision.
        keys = {key} | self.book.relatives(key)
        items = [
            e
            for e in self.book.events
            if e["op"] == "agree"
            or (
                e["op"] in ("issue", "try", "classify", "reopen", "focus", "pause", "cancel", "ask")
                and (e.get("issue", e["id"]) in keys or e.get("previous") in keys)
            )
        ]
        return digest([items, digest(self.parts[1])])

    def brief(self, key):
        return history.brief(self.book, self.cards, key, "", self.version)

    def current_review(self, key):
        plan = self.book.plans.get(key)
        require(
            plan and plan["basis"] == self.basis(key),
            "Agreements, history or related issues changed. Repeat review",
        )
        # The author's optional selections can include evidence from outside the
        # issue graph. A corrected or withdrawn observation must not remain usable.
        for use in plan["use"]:
            ref = use["ref"]
            require(
                ref in self.cards and self.cards[ref].line() == use["quote"],
                f"Evidence {ref} invalid or superseded. Repeat review",
            )
        return plan

    def review(self, key, data, notes=None):
        require(isinstance(data, dict), "Supply one review object")
        q = self.book.get(key)
        allowed = {"version", "goals", "use", "method", "delta", "check", "contract", "change"}
        require(set(data) <= allowed, "Unknown review field. See brief and documentation")
        require(data.get("version") == self.version, "History changed. Refresh brief")
        require(
            isinstance(data.get("goals"), list) and sorted(data["goals"]) == sorted(self.book.goals),
            "Check all active agreement IDs",
        )
        use = data.get("use")
        require(
            isinstance(use, list) and all(isinstance(u, dict) for u in use),
            "List decisions and evidence under use",
        )
        refs = set()
        for u in use:
            ref = field(u, "ref")
            require(
                ref in self.cards and ref not in refs and ref not in self.book.goals,
                f"Missing, inactive or duplicate reference {ref}",
            )
            card = self.cards[ref]
            require(
                set(u) - {"covers"} == {"ref", "quote", "action", "why"},
                f"{ref} requires ref, quote, action and why",
            )
            require(
                u["action"] in ("reuse", "change", "exclude", "control"),
                "Use reuse, change, exclude or control as action",
            )
            require(
                field(u, "quote") == card.line(), f"Quote differs for {ref}. Copy quote from brief exactly"
            )
            why = field(u, "why")
            require(
                answer.explanation(why) and why != field(u, "quote"),
                f"Explain how {ref} informs the decision",
            )
            require(
                not (answer.numbers(why) & answer.numbers(card.line())),
                f"Keep numbers in the original quote for {ref}. Explain the decision separately",
            )
            refs.add(ref)
        missing = set(self.brief(key)["required"]) - refs
        require(not missing, "Missing history · " + ", ".join(sorted(missing)))
        method = field(data, "method")
        for i, t in self.book.trials.items():
            if (
                t["issue"] == key
                and i not in self.book.retired
                and normalize(t["method"]) == normalize(method)
            ):
                require(i in refs, f"Explain how to distinguish this from {i}")
        plan = dict(
            op="review",
            id=key,
            version=self.version,
            basis=self.basis(key),
            goals=data["goals"],
            use=use,
            method=method,
            delta=field(data, "delta"),
            check=field(data, "check"),
        )
        details = [plan[k] for k in ("method", "delta", "check")]
        require(all(map(answer.explanation, details)), "Describe the method, change and test")
        require(len(set(map(normalize, details))) == 3, "Method, change and test must differ")
        if "contract" in data:
            plan["spec"], _ = acceptance.contract(self.root, data["contract"], key, q, notes)
            for u in use:
                trial = self.book.trials.get(u["ref"])
                if (
                    trial
                    and trial["gap"].strip()
                    and trial["issue"] == key
                    and (u["action"] != "exclude" or u["ref"] == q["last"])
                ):
                    covers = u.get("covers")
                    require(
                        isinstance(covers, list)
                        and covers
                        and set(covers) <= set(plan["spec"]["criteria"]),
                        f"Link the gap in {u['ref']} to acceptance criteria using covers",
                    )
            if q.get("contract") and plan["spec"] != q["contract"]:
                plan["change"] = field(data, "change")
                require(answer.explanation(plan["change"]), "Explain why the baseline changed")
        self.store([plan], internal=True)
        return plan

    def plan(self, key, notes=None):
        q = self.book.get(key)
        require(q["status"] not in ("paused", "cancelled"), f"{key} paused or cancelled")
        plan = self.current_review(key)
        require(plan.get("spec"), "No reviewed plan. Run brief and review")
        spec, cases = acceptance.contract(self.root, plan["spec"]["file"], key, q, notes)
        require(spec == plan["spec"], "Oracle or plan changed. Repeat review with change")
        return plan, spec, cases

    def check_run(self, key, notes=None):
        plan, spec, cases = self.plan(key, notes)
        run = self.book.runs.get(key)
        require(
            run and run["plan"] == digest(plan) and key not in self.book.pending,
            "Missing current receipt. Run verify",
        )
        acceptance.confirm(self.root, spec, cases, run)
        return run, spec

    def close(self, key):
        q = self.book.get(key)
        require(q["status"] not in ("accepted", "cancelled", "paused"), "Check the current issue state")
        run, spec = self.check_run(key)
        note = (
            acceptance.SCOPES[spec["scope"]]
            + " · "
            + acceptance.describe(run)
            + " · "
            + ", ".join(acceptance.entries(spec))
            + " · "
            + digest(run)[:12]
        )
        self.store([dict(op="accept", id=key, proof=digest(run), note=note)], internal=True)
        return note

    def audit(self, key):
        q = self.book.get(key)
        require(
            q["status"] == "accepted" and q.get("verified"),
            f"{key} lacks current executable acceptance. State {q['status']}. Legacy notes cannot establish verification",
        )
        limits = []
        run, spec = self.check_run(key, limits)
        require(digest(run) == q["verified"], "Closure differs from latest receipt")
        require(snapshot(self.folder)[0] == self.version, "History changed during audit. Retry")
        receipt = dict(
            issue=key,
            scope=spec["scope"],
            entry=spec["entry"],
            proof=q["verified"],
            cases=[{k: c[k] for k in ("id", "kind", "entry") if k in c} for c in run["cases"]],
            criteria=spec["criteria"],
            tested=run["end"],
            targets=run["targets"],
        )
        if limits:
            receipt["limits"] = limits
        if spec.get("also") or spec.get("exclude"):
            receipt["entries"] = acceptance.entries(spec)
        if spec.get("exclude"):
            receipt["excluded"] = spec["exclude"]
        if run.get("advice"):
            receipt["advice"] = run["advice"]
        return receipt


def read_history(parts, turns=()):
    book = Ledger(turns)
    for obj in rows(parts[0]):
        book.apply(obj, replay=True)
    return book, history.cards(book, parts[1])


def verify(root, key, argv, timeout):
    # Invalidate any earlier green run before launching. Do not hold a lock while the adapter runs.
    folder = root / ".project-memory"
    with locked(folder):
        project = Project(root)
        status = project.book.get(key)["status"]
        require(status != "accepted", "Reopen a closed issue before retesting")
        require(status not in ("paused", "cancelled"), "Resume or reopen this issue first")
        require(key in project.book.plans, "Run brief and review with a plan first")
        start = dict(op="start", id=key, plan=digest(project.book.plans[key]))
        project.store([start], internal=True)
        version = snapshot(folder)[0]
        plan, spec, cases = project.plan(key)
    result = acceptance.run_cases(root, spec, cases, argv, timeout)
    with locked(folder):
        current = Project(root)
        require(
            current.book.pending.get(key) == start,
            "New attempt during verification. Discarding stale result",
        )
        if current.version != version:
            result["error"] = "History changed during verification. Recheck"
        result.update(op="run", id=key, plan=digest(plan), start_id=digest(start))
        current.store([result], internal=True)
    for note in result.get("advice", []):
        print("Suggestion · " + note)
    require(acceptance.passed(result), "Verification failed · " + acceptance.describe(result))
    print(
        f"{key} · {acceptance.SCOPES[spec['scope']]} · {acceptance.describe(result)}. Pending close and audit"
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    actions = p.add_subparsers(dest="action", required=True)
    show = actions.add_parser("show")
    show.add_argument("issue", nargs="?")
    show.add_argument("--all", action="store_true")
    scan = actions.add_parser("impact", help="Find Python definitions, callers and affected entry points")
    scan.add_argument("file")
    for name in ("check", "record", "render"):
        actions.add_parser(name)
    for name in ("brief", "review", "close", "audit", "verify"):
        cmd = actions.add_parser(name)
        cmd.add_argument("issue")
        if name == "brief":
            cmd.add_argument("--template", action="store_true")
        if name == "verify":
            cmd.add_argument("--timeout", type=float, default=30)
    answer_cmd = actions.add_parser("answer", help="Check a draft from stdin without saving it")
    answer_cmd.add_argument("issue", nargs="?")
    answer_cmd.add_argument("--compare", action="store_true")
    answer_cmd.add_argument(
        "--turn",
        action="store_true",
        help="Read prompt and draft from stdin and select evidence for this turn",
    )
    find = actions.add_parser("find")
    find.add_argument("query")
    find.add_argument("--issue")
    find.add_argument("--limit", type=int, default=10)
    cite = actions.add_parser("cite")
    cite.add_argument("refs", nargs="+")
    cite.add_argument("--short", action="store_true")
    arguments = sys.argv[1:]
    argv = []
    if arguments[:1] == ["verify"] and "--" in arguments:
        idx = arguments.index("--")
        arguments, argv = arguments[:idx], arguments[idx + 1 :]
    args = p.parse_args(arguments)
    action = args.action
    root = project_root()
    folder = root / ".project-memory"
    if action == "impact":
        source = acceptance.path_in(root, args.file)
        print(dump(impact.inspect(root, source.relative_to(root).as_posix())))
        return
    if action == "verify":
        # The adapter and its allowlisted argv must resolve paths from the same place.
        os.chdir(root)
        verify(root, args.issue, argv, args.timeout)
        return
    writing = action in ("record", "render", "review", "close")
    data = parse(sys.stdin.read()) if action in ("review", "record", "check") else None
    with locked(folder) if writing else nullcontext():
        project = Project(root, new=action in ("record", "check", "show"))
        book = project.book
        if action == "show":
            print(book.summary(args.issue), end="")
            if args.all or args.issue:
                print(book.methods(args.issue), end="")
            for key, q in book.issues.items():
                if q.get("verified") and (not args.issue or args.issue == key):
                    try:
                        project.audit(key)
                    except (ValueError, OSError) as exc:
                        print(f"Warning · {key} verification expired · {exc}. Reopen")
        elif action == "brief":
            info = project.brief(args.issue)
            if args.template:
                info = dict(
                    version=info["version"],
                    goals=list(info["goals"]),
                    method="",
                    delta="",
                    check="",
                    use=[
                        dict(ref=k, quote=v["quote"], action="", why="", covers=[])
                        for k, v in info["evidence"].items()
                    ],
                )
            print(dump(info))
        elif action == "answer":
            needed = []
            chosen = False
            token = ""
            issue = args.issue
            mode = "compare" if args.compare else "history"
            message = sys.stdin.read()
            if args.turn:
                require(not args.issue and not args.compare, "Use --turn without IDs or --compare")
                turn = parse(message)
                require(
                    isinstance(turn, dict) and set(turn) - {"turn"} == {"prompt", "draft"},
                    "Provide prompt and draft with optional turn",
                )
                field(turn, "prompt")
                field(turn, "draft")
                _, mode, needed, issue, chosen = history.prepare_turn(book, project.cards, turn["prompt"])
                if "turn" in turn:
                    token = field(turn, "turn")
                    require(token in book.turns, "Unknown turn. Use the ID from the summary")
                elif len(book.latest) == 1:
                    token = next(iter(book.latest.values()))
                message = turn["draft"]
            if args.issue:
                book.get(args.issue)
            if args.compare:
                key = args.issue or book.active
                selection = history.anchors(book, history.relevant(book, project.cards, key, ""), key)
                by_kind = {project.cards[i].kind: i for i in selection}
                needed = [by_kind[k] for k in ("design", "test") if k in by_kind]
            require(message.strip(), "Provide a draft")
            problems = answer.inspect_answer(
                project, message, mode, needed, directed=chosen, issue=issue, turn=token
            )
            require(not problems, "\n".join(problems))
            require(
                snapshot(project.folder)[0] == project.version, "History changed during inspection. Retry"
            )
            print(
                "No detectable conflicts in checked evidence, choices or acceptance claims. Check meaning and scope manually"
            )
        elif action == "find":
            if args.issue:
                book.get(args.issue)
            require(args.limit > 0, "Limit must be positive")
            ordered = history.ranked(list(project.cards.values()), args.query, args.issue)
            for card in ordered[: args.limit]:
                print(f"{card.cite()}\n  Source {card.source} · {card.kind} · {card.issue}")
        elif action == "cite":
            for ref in args.refs:
                require(ref in project.cards, f"Missing or superseded {ref}. Check original source")
                print(project.cards[ref].short_cite() if args.short else project.cards[ref].cite())
        elif action == "review":
            notes = []
            result = project.review(args.issue, data, notes)
            for note in notes:
                print("Scope hint · " + note)
            if result.get("spec"):
                spec = result["spec"]
                for suggestion in impact.suggestions(root, acceptance.targets(spec)):
                    print("Suggestion · " + suggestion)
                print("Entries · " + ", ".join(acceptance.entries(spec)))
                if spec.get("implicit"):
                    print("Additional local dependencies · " + ", ".join(spec["implicit"]))
                for path, why in spec.get("exclude", {}).items():
                    print(f"Excluded · {path} · {why}")
            for warning in guidance.conflicts(book, result["method"], plan=True):
                print("Review hint · " + warning)
            print(
                "Review recorded. "
                + ("Acceptance plan pinned" if result.get("spec") else "No plan. Closure unavailable")
            )
        elif action == "close":
            print(project.close(args.issue))
        elif action == "audit":
            print(dump(project.audit(args.issue)))
        else:
            changes = [] if action == "render" else data if isinstance(data, list) else [data]
            require(changes or action == "render", "Missing events")
            for hint in project.store(changes, preview=action == "check"):
                print(hint)
            print(f"{action} OK · {len(changes)} changes · focus {book.active or 'none'}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError, OverflowError) as exc:
        sys.exit(f"Failed · {exc}")
