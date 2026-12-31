"""Check attributable claims in the outgoing message. No semantic truth oracle."""

import re
import unicodedata

import guidance
from common import clean
from history import HISTORY, OPEN_ITEM, request_text

CITATION = re.compile(r"〔([a-zA-Z0-9_-]{1,60})〕")
NUMBER = re.compile(r"(?<![a-zA-Z0-9_])\d+(?:\.\d+)?(?:\s*/\s*\d+)?%?")
SUCCESS = re.compile(
    r"\b(?:fully resolved|successfully completed|everything works|shipped successfully)\b"
    r"|\b(?:tests?|checks?|verification|regressions?) (?:have |all )?(?:passed|succeeded)\b"
    r"|\b(?:passed (?:all |final )?acceptance|verified successfully)\b"
    r"|\b(?:[a-z_-]+\d+|issue|task) (?:is |was |has been )?(?:complete|completed|fixed|resolved|closed|verified)\b"
    r"|^(?:all clear|complete|completed|ready to deploy)[.!\s]*$"
    r"|\b(?:all (?:tests |checks )?(?:passed|green|done)|(?:bug|issue|problem) (?:is |was )?(?:fixed|resolved|closed)|"
    r"verified (?:the )?fix|ready (?:to ship|for release)|(?:fixed|resolved|done)(?=[.!\s]*$)|acceptance (?:passed|complete))\b",
    re.I,
)
NEGATIVE = re.compile(
    r"\b(?:not|never|isn.t|cannot|no|hasn.t|if|failed|without|wasn't|haven't|neither)\b",
    re.I,
)
BROAD = re.compile(r"\b(?:whole project|every feature|everything|all issues|all scenarios)\b", re.I)
REMOTE = re.compile(r"\b(?:live|production|online service)\b", re.I)
INSTALLED = re.compile(r"\b(?:installed|desktop build)\b", re.I)
LOCAL = re.compile(r"\blocal(?:ly)?\b", re.I)
SIMULATION = re.compile(r"simulat", re.I)
SCOPES = {"simulation": SIMULATION, "local": LOCAL, "installed": INSTALLED, "live": REMOTE}
EXCERPT_LABEL = re.compile(
    r"(?i)^(?:original |previous )?(?:response|conversation|message|answer|source) excerpt\s+"
)
LIMITED = re.compile(
    r"insufficient evidence|unknown|cannot verify|no record|data missing|uncertain",
    re.I,
)


def mentions(value):
    value = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", unicodedata.normalize("NFKC", value))
    for hit in NUMBER.finditer(value):
        if len(hit[0]) > 1:
            # The following word or measure is a hint for adjacent sentences only.
            following = re.match(r"\s*([a-zA-Z]+|[\u3400-\u9fff])", value[hit.end() : hit.end() + 24])
            yield re.sub(r"\s+", "", hit[0]), following[1].casefold() if following else ""


def numbers(value):
    return {v for v, _ in mentions(value)}


def explanation(value):
    """Filter blank fields and explicit placeholders. Semantic fit still needs review."""
    text = re.sub(r"[\W_]+", "", value.casefold())
    return len(text) > 1 and text not in {
        "ok",
        "na",
        "todo",
        "done",
        "tbd",
        "read",
        "understood",
        "okay",
        "pending",
        "later",
        "ditto",
        "whatever",
        "seeabove",
    }


def completion(text):
    value = re.sub(r"[*~\x60]|(?<!\w)_{1,2}|_{1,2}(?!\w)", "", text)
    for clause in re.split(r"[。！；\n，,;!]|(?<=\.)\s+", value):
        for hit in SUCCESS.finditer(clause):
            prefix = clause[: hit.start()]
            if (
                "?" in clause
                or "？" in clause
                or NEGATIVE.search(re.split(r"\b(?:but|however|yet)\b", prefix, flags=re.I)[-1][-16:])
                or re.search(
                    r"(?i)^\s+(?:if|by)\b",
                    clause[hit.end() : hit.end() + 4],
                )
            ):
                continue
            yield clause


def exact(card, text):
    """Only whole source fields or a complete, rendered record count."""
    return (
        text == card.line()
        or full_excerpt(card, text)
        or text in card.fields
        or text in card.excerpts()
        or text == " · ".join(card.fields[1:])
    )


def full_excerpt(card, text):
    # Imported records may carry a presentation label. Never strip a scope, source
    # qualifier or any other text. This shortcut requires the entire remaining body.
    return len(card.fields) == 1 and text == EXCERPT_LABEL.sub("", card.line(), count=1)


HANDOFF = re.compile(
    r"\b(?:continue|remaining|still|current|previous|resume|follow up|pending)\b",
    re.I,
)


def carryover(cards, line):
    """Warn about silently adding an older qualifier to a newer, incomplete pending item.

    Only in a handoff claim. This is a prompt to disambiguate, never a fact inferred
    from proximity. Quoting each dated observation separately remains possible.
    """
    if not HANDOFF.search(line) or LIMITED.search(line):
        return None
    timeline = [c for c in cards.values() if c.ref.startswith("H-")]
    if len(timeline) < 2:
        return None
    recent = timeline[-1]
    new = recent.line().casefold()
    if not OPEN_ITEM.search(new):
        return None

    # Old and new accounts must share a phrase, not just a letter or one number.
    def units(text):
        return re.findall(r"[\u3400-\u9fff]|[a-z0-9]+", text.casefold())

    def phrases(text):
        for segment in re.split(r"[^\w\s]", text):
            items = units(segment)
            for count in (3, 4, 5, 6):
                for pos in range(len(items) - count + 1):
                    yield items[pos : pos + count]

    current = " ".join(units(new))
    candidates = []
    for phrase in phrases(line):
        if len("".join(phrase)) < 5:
            continue
        full = " ".join(phrase)
        if full in current:
            continue
        for side in (phrase[2:], phrase[:-2], phrase[1:], phrase[:-1]):
            if len("".join(side)) >= 3 and " ".join(side) in current:
                candidates.append(full)
                break
    if candidates:
        for old in reversed(timeline[:-1]):
            if old.issue and recent.issue and old.issue != recent.issue:
                continue
            if old.topic and recent.topic and old.topic != recent.topic:
                continue
            older = " ".join(units(old.line()))
            if any(phrase in older for phrase in candidates):
                return (
                    f"Handoff may transfer a qualifier from {old.ref} to {recent.ref}. Check both sources. "
                    "If identity is uncertain, retain only the latest explicit evidence"
                )
    return None


def needs_number_citation(text, known, mode):
    """A separate sentence about the history tool does not turn a source line count into old data."""
    text = re.sub(r"^\d+(?:[) )、]|\.(?!\d))\s*", "", text)
    if mode != "normal":
        values = numbers(text)
        return bool(values and (values.intersection(known) or HISTORY.search(text)))
    historical = HISTORY.search(text)
    for sentence in re.split(r"[。！？!?]|(?<=\.)\s+", text):
        for value, following in mentions(sentence):
            if value not in known:
                continue
            if historical and (HISTORY.search(sentence) or not following or following in known[value]):
                return True
            if (
                "/" in value
                or "%" in value
                or len(value) >= 5
                or following in ("dollars", "euros", "gbp", "cents", "minutes", "usd", "cny", "eur", "rmb")
            ):
                return True
    return False


def inspect_answer(project, message, mode, needed, *, directed=False, issue=None, asked=False, turn=""):
    """Return a list of failures. Never return the prompt or model response in a receipt."""
    book, cards = project.book, project.cards
    transition = mode in ("handoff", "switch") and needed
    pending = needed[0] if transition else book.active
    decision = book.decision(turn, pending)
    if turn:
        change = next(
            (
                e
                for e in reversed(book.events)
                if e.get("turn") == turn and e.get("previous") and e.get("consent") == "linked"
            ),
            None,
        )
        if change:
            pending, decision = change["previous"], change
    op = decision["op"] if decision else ""
    asked = asked or bool(book.asking and turn and book.asking.get("turn") == turn)
    if not isinstance(message, str) or not message.strip():
        return ["An ask event needs a visible choice question."] if asked else []
    errors, supported, uncited = [], set(), []
    issue_keys = set(book.issues)
    prefixes = {re.sub(r"\d+$", "", k) for k in issue_keys if re.search(r"\D\d+$", k)}
    audits = {}
    historical_numbers = {}
    for c in cards.values():
        for value, following in mentions(c.line()):
            historical_numbers.setdefault(value, set()).add(following)
    for original in message.splitlines():
        line = clean(re.sub(r"^\s*(?:[-*>]\s+)+", "", original))
        if not line:
            continue
        citation = CITATION.match(line)
        if citation:
            ref = citation.group(1)
            body = clean(line[citation.end() :])
            if ref not in cards:
                errors.append(f"{ref} missing or superseded. Check original evidence")
            elif (
                not body
                or not exact(cards[ref], body)
                or (
                    re.search(r"\d", body)
                    and body != cards[ref].line()
                    and not full_excerpt(cards[ref], body)
                )
            ):
                errors.append(
                    f"Inexact citation for {ref}. Use memory.py cite {ref} on its own line and check subject, values and scope"
                )
            else:
                card = cards[ref]
                essential = (
                    card.fields[1] if card.kind == "test" and len(card.fields) > 1 else card.fields[0]
                )
                if (
                    ref not in needed
                    or essential in body
                    or body in card.excerpts()
                    or full_excerpt(card, body)
                ):
                    supported.add(ref)
                if mode == "compare" and body == card.line():
                    supported.update(k for k in needed if k in cards and card.extends(cards[k]))
            continue
        if CITATION.search(line):
            errors.append("Put each 〔ID〕 citation on a separate line. Keep inference separate")
        # Markdown destinations may contain dates, local identifiers and version numbers.
        # Keep the visible text for claim checks, including any numbers in the label.
        line = re.sub(r"\[([^\]\n]*)\]\((?:[^()\n]|\([^()\n]*\))*\)", r"\1", line)
        uncited.append(line)
        # The source and its subject, value, units and qualifiers must stay together.
        if needs_number_citation(line, historical_numbers, mode):
            errors.append(
                "Bind historical numbers to a complete cite record. Leave unspecified subjects unknown"
            )
    for line in uncited:
        drift = carryover(cards, line)
        if drift:
            errors.append(drift)
        for claim in completion(line):
            tokens = set(re.findall(r"[a-zA-Z0-9_-]+", claim))
            keys = issue_keys.intersection(tokens)
            unknown = any(
                re.sub(r"\d+$", "", token) in prefixes and re.search(r"\d+$", token)
                for token in tokens - issue_keys
            )
            if not keys or unknown or BROAD.search(claim):
                errors.append(
                    "Completion lacks an audited ID or exceeds scope. Run memory.py audit ID and report gaps"
                )
                continue
            for key in sorted(keys):
                try:
                    if key not in audits:
                        audits[key] = project.audit(key)
                    scope = audits[key]["scope"]
                    for path in audits[key].get("excluded", {}):
                        if path in claim or re.search(
                            r"all (?:entries|paths|endpoints|entry points)", claim, re.I
                        ):
                            errors.append(f"{key} excludes {path}. Report it as unverified")
                    if (
                        not SCOPES[scope].search(claim)
                        or (scope != "installed" and INSTALLED.search(claim))
                        or (scope != "live" and REMOTE.search(claim))
                        or (scope != "simulation" and SIMULATION.search(claim))
                    ):
                        errors.append(f"{key} cannot support that scope. Report {scope} as audited")
                except (ValueError, OSError, KeyError, TypeError) as exc:
                    errors.append(f"{key} lacks current evidence · {exc}")
    prose = "\n".join(uncited)
    errors.extend(guidance.conflicts(book, prose))
    errors.extend(guidance.retries(book, prose, issue or book.active, supported))
    question = guidance.choice(
        request_text(message), book.asking["options"] if asked and book.asking else ""
    )
    if asked and not question:
        errors.append("An ask event requires an actual priority question. Ask and wait for the answer.")
    switched = op in ("focus", "pause", "cancel") and (op != "focus" or decision["id"] != pending)
    if switched:
        if op != "cancel" and not guidance.RECOVER.search(prose):
            errors.append(f"Explain the remaining gap and resume point for {pending}.")
    elif pending and guidance.diversion(prose, bool(transition) or asked or bool(book.asking)):
        errors.append(
            f"{pending} is unfinished. Before displacing it, explain where to resume, recommend a priority and ask. "
            "Explain how any prerequisite or control supports the current task."
        )
    elif transition and op not in ("stay", "focus"):
        if mode == "switch" and not question and not guidance.CONTINUES.search(prose):
            errors.append(
                f"Record pause with a resume point for {pending} or explain why the work continues."
            )
        elif not (
            question or guidance.CONTINUES.search(prose) or (LIMITED.search(prose) and len(prose) < 50)
        ):
            errors.append(
                f"{pending} remains open. Explain how to resume and ask for priority before interrupting it."
            )
        if question and turn and pending in book.issues and not (asked or book.asking):
            errors.append(f"Record ask with options and turn ID for {pending} before asking.")
    if mode == "compare" and needed:
        unbound = [ref for ref in needed if ref not in supported]
        if not unbound and not any(explanation(s) for s in uncited):
            errors.append(
                "Evidence alone is insufficient. Explain what to use or exclude and how to distinguish earlier failures"
            )
        if unbound and not (not supported and LIMITED.search(message) and not numbers(message)):
            errors.append(
                "Compare design and measurements. Missing · "
                + ", ".join(unbound)
                + ". Use memory.py cite, then explain the change, test or reason for exclusion"
            )
    return list(dict.fromkeys(errors))
