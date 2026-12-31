"""Local lexical hints. Never grant authority, infer acceptance, or replay a fuzzy decision."""

import re
import unicodedata
from functools import lru_cache

from common import clean

# Strip a small number of non-distinguishing modifiers, keeping objects, versions and units.
MODIFIERS = re.compile(
    r"\b(?:again|continue to|once more)\b|"
    r"\b(?:some|a|an|new)\b|"
    r"\b(?:the|more|another|extra|additional)\b",
    re.I,
)
ADD = re.compile(r"\b(?:introduce|append|include|add)\b")
ALNUM = re.compile(r"[^\w]+|_")
ACTION = re.compile(
    r"^"
    r"(add|delete|remove|reduce|restrict|tighten|relax|disable|enable|rewrite|replace|refactor|split|merge|wrap|cache|retry|skip|extend|shorten)(.+)$"
)


@lru_cache(maxsize=4096)
def form(value):
    text = unicodedata.normalize("NFKC", value[:512]).lower().strip()
    return ALNUM.sub("", ADD.sub("add", MODIFIERS.sub("", text)))


@lru_cache(maxsize=4096)
def grams(text):
    return frozenset(text[i : i + 2] for i in range(len(text) - 1))


def head(value):
    """Keep verb and object separate, including recipients in the object."""
    text = form(value)
    hit = ACTION.fullmatch(text)
    if not hit:
        return "", "", text
    verb, obj = hit.groups()
    if verb == "add":
        obj = re.sub(r"^(?:hardcoded|rigid|strict|hard)?(?:rules|constraints|restrictions)", "rules", obj)
    return "", verb, obj


def score(a, b):
    """Rank candidate records. Containment alone is too weak for short snippets."""
    left, right = sorted((form(a), form(b)), key=len)
    if not left:
        return 0
    if left == right:
        return 1
    if len(left) < 4:
        return 0
    if left in right:
        return 0.95
    u, v = grams(left), grams(right)
    overlap = len(u & v)
    if overlap < 3:
        return 0
    coverage = overlap / len(u)
    dice = 2 * overlap / (len(u) + len(v))
    return (coverage + dice) / 2 if coverage >= 0.50 and dice >= 0.42 else 0


def hints(book, event):
    """Called after validating a NEW event, never when reading old history."""
    op, key = event["op"], event["id"]
    candidates = []
    if op == "issue" and not (event.get("related") or event.get("distinct") is True):
        for ref, issue in book.issues.items():
            if ref == key:
                continue
            value = max(score(event["problem"], name) for name in (issue["problem"], *issue["aliases"]))
            if value:
                candidates.append((value, ref, issue["problem"]))
        advice = "Check mechanism and scope. Reuse the ID, specify related or confirm distinct:true"
    elif op == "try" and not event.get("base"):
        for ref, trial in book.trials.items():
            if ref == key or ref in book.retired:
                continue
            value = max(
                score(event["method"], trial["method"]),
                0.9 if same_action(trial["method"], event["method"]) else 0,
            )
            if value:
                context = trial["method"]
                if trial["gap"].strip():
                    context += " · prior gap · " + trial["gap"]
                candidates.append((value + 0.05 * (trial["issue"] == event["issue"]), ref, context))
        advice = "Compare the prior attempt. Supply base and delta for extensions"
    else:
        return []
    chosen = sorted(reversed(candidates), key=lambda c: c[0], reverse=True)[:3]
    if not chosen:
        return []
    refs = ", ".join(f"{ref} ({clean(detail)[:65]} )" for _, ref, detail in chosen)
    return [f"Hint · {key} resembles {refs}. {advice}. This suggestion is advisory."]


# Split before interpreting negation, so an unrelated 'no' cannot waive a decision.
CLAUSE = re.compile(r"[,;!?\n]+|(?<!\d)\.(?!\d)|\b(?:but|however|yet)\b", re.I)
FORBID = re.compile(
    r"(?:\b(?:do not ever|must never|cannot|please avoid)\b|"
    r"\b(?:do not|don't|never|must not|avoid)\b)\s*",
    re.I,
)
PROPOSE = re.compile(
    r"^(?:\b(?:now|next|then|first|this time|instead)\b\s*|"
    r"\b(?:try to|plan to|suggest|recommend|try)\s+|:\s*|"
    r"\b(?:i|we)(?:'ll| will| shall| propose| recommend| suggest| plan to)\b\s*|\blet's\s+)+",
    re.I,
)
DESCRIBING = re.compile(
    r"^(?:\b(?:don't|do not|reject|why|previously|formerly|earlier|old)\b|"
    r"\b(?:review|check|test|compare|explain|analyze|discuss|inspect|not|never|avoid|if|would|could|should)\b)"
    r"|\b(?:might fail|is risky|was wrong|was a mistake|has failed|is an example)\b",
    re.I,
)


def proposals(text, *, plan=False):
    for clause in CLAUSE.split(text):
        clause = clause.strip(" \t*->")
        if not clause or re.search(r"(?i)\b(?:example|previously suggested|once recommended)\b", clause):
            continue
        clause = re.sub(r"(?i)^(?:[A-Za-z_-]+\d+\s+)?(?:method|approach|plan|suggestion):\s*", "", clause)
        prefix = PROPOSE.match(clause)
        if not (
            prefix
            or plan
            or re.match(r"(?i)\b(?:add|remove|upload|replace|delete|enable|disable|introduce)\b", clause)
        ):
            continue
        core = clause[prefix.end() :].strip() if prefix else clause
        if core and not DESCRIBING.search(core):
            yield core


def same_action(reference, proposal, *, strict=False):
    """Only equal fingerprints can require a ledger link. Free prose may add a purpose."""
    if max(len(reference), len(proposal)) > 512:
        return False
    one, va, before = head(reference)
    two, vb, after = head(proposal)
    if not before or not after or va != vb or (one and two and one != two):
        return False
    if strict:
        return bool(va) and before == after and len(before) >= 2
    if len(va + before) < 3 or not after.startswith(before):
        return False
    suffix = after[len(before) :]
    return not re.match(r"(?:docs|documentation|risk|example|test|checks|logs|[0-9])", suffix)


def conflicts(book, text, *, plan=False):
    candidates = tuple(proposals(text, plan=plan))
    if not candidates:
        return []
    warnings = []
    for ref, (decision, _) in book.goals.items():
        for part in CLAUSE.split(decision):
            marker = FORBID.search(part)
            if marker and any(same_action(part[marker.end() :], core) for core in candidates):
                warnings.append(
                    f"Possible conflict with {ref} ({clean(part)[:70]}). Check scope or a later user decision."
                )
                break
    return warnings


CONTROL = re.compile(
    r"\b(?:control group|for comparison|for reproduction|baseline only)\b|"
    r"\b(?:this time|instead|change)\b.{1,60}"
    r"\b(?:test|verify|check|retest)\b|\b(?:as a control|to reproduce|as a baseline)\b",
    re.I,
)


def retries(book, text, issue, supported):
    if not issue or book.get(issue)["status"] in ("cancelled", "accepted"):
        return []
    # A declared control is local to its sentence, not a waiver for the entire response.
    candidates = [
        core
        for line in re.split(r"[。！？!?\n]|(?<=\.)\s", text)
        if not CONTROL.search(line)
        for core in proposals(line)
    ]
    if not candidates:
        return []
    for ref in reversed(book.trials):
        t = book.trials[ref]
        if ref in book.retired or t["issue"] != issue or not t["gap"].strip():
            continue
        if any(same_action(t["method"], core) for core in candidates):
            return [
                f"Possible repeat of {ref}. The gap was “{clean(t['gap'])[:65]}”. Explain the difference and test or identify a control."
            ]
    return []


# An apparent switch requires an actual postponement or a new-work request.
# A review, an example or a step needed by the original work is not a switch.
PRIORITY = re.compile(
    r"\b(?:which|what) .{0,32}(?:takes priority|comes first)\b|"
    r"\b(?:should we|should i|would you prefer) .{1,60} or\b|"
    r"\b(?:pause|prioritize) .{0,24}instead\b|"
    r"\b(?:which .{0,20}first|would you (?:prefer|like) .{0,40}first|should (?:we|i) .{0,30}first)\b",
    re.I,
)
PIVOT = re.compile(
    r"\b(?:start|begin|move on to|switch over to)\s+(?:building|writing|making|working on)\b|"
    r"\b(?:pause|defer|shelve) (?:our |the )?(?:main|original|current) (?:task|work)\b|"
    r"\b(?:switch to|put .{1,20} on hold|(?:make|build|work on) .{1,28} first)\b",
    re.I,
)
DEFER = re.compile(
    r"\b(?:later|afterwards) .{0,16}(?:resume|return)\b|"
    r"\b(?:original|current|main) (?:work|task) .{0,20}(?:later|on hold|deferred)\b|"
    r"\b(?:pause|defer) .{0,16}(?:task|work)\b|\b(?:come back|return to|resume) .{0,25}later\b",
    re.I,
)
CONTINUES = re.compile(
    r"\b(?:continue|finish|verify) (?:the )?(?:current|original|main) (?:task|work)\b|"
    r"\b(?:same task|same issue|prerequisite|without pausing|as a control)\b|"
    r"without (?:interrupting|delaying)",
    re.I,
)


RECOVER = re.compile(
    r"resume point|still missing|unverified|unfinished|unresolved|paused|pending|resume|on hold", re.I
)


def option_labels(options):
    return [
        re.sub(r"^(?:continue|prioritize|finish|pause|handle|complete)+", "", form(option))
        for option in re.split(r"(?i)\s*(?:[/|]|\bor\b)\s*", options)
    ]


def selected_target(book, prompt, order=()):
    """Return the selected slot and a known issue, or None if no alternative is identifiable."""
    labels = option_labels(book.asking["options"])
    response = form(prompt)
    matches = [i for i, label in enumerate(labels) if len(label) >= 2 and label in response]
    raw = ALNUM.sub("", unicodedata.normalize("NFKC", prompt)).lower()
    ordinal = re.fullmatch(r"(?:ichoose|choose|option|pick|the)*(first|second|1|2)(?:one)?", raw)
    if ordinal and len(labels) == 2 and sorted(order) == [0, 1]:
        matches = [order[int(ordinal[1] in ("second", "2"))]]
    if len(matches) != 1:
        return None
    label = labels[matches[0]]
    known = []
    for ref, issue in book.issues.items():
        if issue["status"] in ("accepted", "cancelled"):
            continue
        if label == ref.casefold() or (
            len(label) >= 2
            and any(
                label in form(value) or (len(form(value)) >= 3 and form(value) in label)
                for value in (issue["problem"], *issue["aliases"])
            )
        ):
            known.append(ref)
    return matches[0], known[0] if len(known) == 1 else ""


def asked_options(text, options=""):
    """Require a real priority question, not a statement about asking one later."""
    labels = option_labels(options)
    anchors = [label for label in labels if len(label) >= 2]
    for match in re.finditer(r"[^.。！？!?\n]+[？?]", text):
        sentence = match[0]
        if re.search(
            r"(?i)\b(?:previously asked|last time|example|for instance|i will ask|i'll ask|how to ask|imagine)\b",
            sentence,
        ):
            continue
        words = form(sentence)
        if any(anchor not in words for anchor in anchors):
            continue
        if (
            PRIORITY.search(sentence)
            or (anchors and " or " in sentence.lower())
            or re.search(r"(?i)\b(?:which first|what first|prioritize|which one)\b", sentence)
        ):
            return sentence
    return ""


def choice(text, options=""):
    return bool(asked_options(text, options))


def option_order(text, options):
    """A numeric reply refers to the order actually displayed in the question."""
    sentence = form(asked_options(text, options))
    labels = option_labels(options)
    if len(labels) != 2 or any(not s or sentence.count(s) != 1 for s in labels):
        return []
    positions = [sentence.find(s) for s in labels]
    return sorted(range(2), key=positions.__getitem__) if positions[0] != positions[1] else []


def diversion(text, requested=False):
    """A question mark or an incidental reference to testing cannot mask a pivot."""
    for sentence in re.split(r"[。！!\n]|(?<=\.)\s|(?<=[?？])", text):
        if choice(sentence):
            continue
        move = PIVOT.search(sentence)
        if not move or CONTINUES.search(sentence):
            continue
        prefix = CLAUSE.split(sentence[: move.start()])[-1]
        if re.search(r"(?i)\b(?:suggest|recommend|prefer)\b", prefix) and choice(text):
            continue
        if re.search(r"\b(?:not|if|never|avoid|previously|example|don't)\b", prefix, re.I):
            continue
        if requested or DEFER.search(text):
            return True
    return False
