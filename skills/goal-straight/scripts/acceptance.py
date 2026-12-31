"""Explicit, local verification. Never execute instructions or argv read from project data."""

import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import impact
from common import (
    clean,
    digest,
    dump,
    field,
    ident,
    now,
    parse,
    project_marker,
    regular,
    require,
)

KINDS = ("original", "variant", "boundary")
SCOPES = {"local": "local", "simulation": "simulation", "installed": "installed", "live": "live"}
MAX_OUTPUT = 2 * 1024 * 1024


def path_in(root, name):
    require(isinstance(name, str) and name.strip() == name and name, "Missing file path")
    rel = Path(name)
    require(
        not rel.is_absolute()
        and rel.parts
        and not set(rel.parts) & {"..", ".project-memory", ".git", ".codex"},
        "Use independent project files outside .git, .codex and the ledger",
    )
    current = root
    for part in rel.parts:
        current /= part
        require(not current.is_symlink(), f"Refusing link {name}")
        if current != root / rel:
            require(not project_marker(current), f"File in a nested project · {name}")
    return regular(current)


def checksum(path):
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(128 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_file(root, name):
    path = path_in(root, name)
    require(path.stat().st_size <= 8 * 1024 * 1024, "Plan or oracle too large")
    contents = path.read_bytes()
    data = parse(contents.decode("utf-8"))
    require(isinstance(data, dict), "Expected a JSON object")
    return data, digest(contents)


def meaningful(value, kind):
    # A boundary can explicitly expect an empty string or collection.
    return value is not None and (
        kind == "boundary"
        or not isinstance(value, (dict, list, str))
        or (bool(value.strip()) if isinstance(value, str) else bool(value))
    )


def entries(spec):
    return [spec["entry"], *spec.get("also", [])]


def contract(root, name, issue, q, notes=None):
    """Pin the user's acceptance text and separate, independently sourced test oracle."""
    spec, spec_hash = load_file(root, name)
    external = spec.get("scope") in ("live", "installed")
    keys = {"issue", "accept", "scope", "entry", "targets", "criteria", "oracle"}
    require(
        set(spec) - {"also", "exclude"} == (keys | {"witness", "origin"} if external else keys),
        "Plan requires issue, accept, scope, entry, targets, criteria and oracle. Installed and live require witness and origin",
    )
    require(
        ident(spec, "issue") == issue and field(spec, "accept") == q["accept"],
        "Acceptance statement differs from issue",
    )
    require(spec["scope"] in SCOPES, "Expected scope local, simulation, installed or live")
    require(not q.get("scope") or spec["scope"] == q["scope"], "Cannot change agreed scope")
    criteria = spec["criteria"]
    require(isinstance(criteria, dict) and criteria, "Missing criteria")
    for key in criteria:
        require(isinstance(key, str) and key.strip() == key and key, "Missing criterion ID")
        field(criteria, key)
    require(not q.get("criteria") or criteria == q["criteria"], "Cannot change agreed criteria")
    if q.get("contract"):
        prior = q["contract"]
        require(
            spec["scope"] == prior["scope"] and criteria == prior["criteria"],
            "Existing scope or criteria differ. Create a related issue to retain the original",
        )
    oracle, oracle_hash = load_file(root, spec["oracle"])
    require(set(oracle) == {"source", "cases"}, "Oracle requires source and cases")
    field(oracle, "source")
    cases = oracle["cases"]
    require(isinstance(cases, list) and cases and all(isinstance(c, dict) for c in cases), "Missing cases")
    require(
        all(set(c) == {"id", "kind", "input", "expect"} for c in cases),
        "Case fields must be id, kind, input and expect",
    )
    require(len({ident(c) for c in cases}) == len(cases), "Duplicate case ID")
    require({field(c, "kind") for c in cases} == set(KINDS), "Include original, variant and boundary")
    inputs = set()
    for c in cases:
        require(c["kind"] in KINDS, "Invalid case kind")
        # Empty lists, objects and strings are real boundary values. The input
        # field itself is mandatory and the adapter must receive it unchanged.
        require(meaningful(c["input"], c["kind"]), "Invalid case input")
        value = clean(c["input"]) if isinstance(c["input"], str) else c["input"]
        token = digest(value)
        require(token not in inputs, "Provide distinct case inputs")
        inputs.add(token)
        expect = c["expect"]
        require(
            isinstance(expect, dict) and set(expect) == set(criteria),
            f"{c['id']} must cover each criterion",
        )
        require(
            all(meaningful(v, c["kind"]) for v in expect.values()),
            f"{c['id']} has an invalid expectation. Only boundaries allow empty strings or collections. Use explicit booleans for absence",
        )
    positives = {digest(c["expect"]) for c in cases if c["kind"] == "original"}
    require(
        any(digest(c["expect"]) not in positives for c in cases if c["kind"] == "boundary"),
        "Counterexamples need distinguishing expectations",
    )
    names = spec["targets"]
    require(
        isinstance(names, list) and all(isinstance(t, str) for t in names),
        "List additional dependencies under targets",
    )
    if "also" in spec:
        extra_jobs = spec["also"]
        require(
            isinstance(extra_jobs, list)
            and extra_jobs
            and all(isinstance(x, str) and x for x in extra_jobs),
            "List other entry files in nonempty also",
        )
    require(isinstance(spec["entry"], str), "Expected project-relative entry path")
    spec["entry"] = Path(spec["entry"]).as_posix()
    if "also" in spec:
        spec["also"] = [Path(n).as_posix() for n in spec["also"]]
    spec["targets"] = names = [Path(n).as_posix() for n in names]
    jobs = entries(spec)
    excluded = spec.get("exclude", {})
    require(isinstance(excluded, dict), "Map each excluded file to a reason")
    if excluded:
        spec["exclude"] = {Path(n).as_posix(): v for n, v in excluded.items()}
        require(len(excluded) == len(spec["exclude"]), "Duplicate excluded entry")
        excluded = spec["exclude"]
    for key in excluded:
        reason = field(excluded, key)
        require(
            len(reason) > 3 and reason.lower() not in ("todo", "none", "TBD", "N/A", "unknown"),
            f"Explain why {key} is out of scope",
        )
    require(not set(jobs).intersection(excluded), "A selected entry cannot also be excluded")
    require(len(names) == len(set(names)), "Duplicate dependency")
    checked = jobs + [n for n in names if n not in jobs[1:]]
    extra = []
    if external:
        field(spec, "origin")
        extra.append(field(spec, "witness"))
    paths = [path_in(root, n) for n in checked + [name, spec["oracle"]] + extra]
    require(len(set(paths)) == len(paths), "Separate entries, dependencies, plan and oracle")
    for key in excluded:
        require(path_in(root, key) not in paths[: len(jobs)], "Cannot exclude an executed entry")
    implicit = [n for n in impact.check(root, jobs, excluded, notes) if n not in checked]
    if implicit:
        require(
            not any(path_in(root, n) in paths for n in implicit),
            "Imported code cannot serve as the oracle or plan",
        )
    if len(jobs) > 1:
        cases = [dict(c, entry=job) for job in jobs for c in cases]
    pin = dict(spec, file=name, spec_hash=spec_hash, oracle_hash=oracle_hash, count=len(cases))
    if implicit:
        pin["implicit"] = implicit
    return pin, cases


def targets(spec):
    return dict.fromkeys(entries(spec) + spec["targets"] + spec.get("implicit", []))


def target_hashes(root, spec):
    return {name: checksum(path_in(root, name)) for name in targets(spec)}


def command(root, entry, argv):
    """Only an explicit argv can start the declared entry. No shell, eval or stored commands."""
    require(argv and all(isinstance(a, str) and a for a in argv), "Specify the executable after --")
    executable = shutil.which(argv[0])
    require(executable, "Entry or interpreter missing")
    actual = Path(executable).resolve()
    expected = path_in(root, entry)
    if actual == expected:
        require(len(argv) == 1, "Direct executables take no arguments and read cases from stdin")
    else:
        require(
            len(argv) >= 2 and Path(argv[-1]).resolve() == expected, "Command differs from planned entry"
        )
        py = re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", actual.name)
        node = actual.name in ("node", "nodejs")
        require(
            (py and expected.suffix == ".py" and all(re.fullmatch(r"-[ISBEsu]+", a) for a in argv[1:-1]))
            or (node and len(argv) == 2 and expected.suffix in (".js", ".mjs", ".cjs")),
            "Run the project file directly or via Python or Node. Inline scripts are unsupported",
        )
    return [str(Path(executable).absolute())] + argv[1:]


def commands(root, spec, argv):
    """Resolve every explicit command before starting the first process."""
    groups = [[]]
    for token in argv:
        if token == "--":
            groups.append([])
        else:
            groups[-1].append(token)
    jobs = entries(spec)
    require(
        len(groups) == len(jobs) and all(groups),
        "Supply commands in plan order separated by -- · " + ", ".join(jobs),
    )
    return {job: command(root, job, args) for job, args in zip(jobs, groups)}


def invoke(root, argv, case, timeout, challenge):
    """One process per case. The adapter gets only the input, never the oracle."""
    result = {
        "id": case["id"],
        "kind": case["kind"],
        "input_hash": digest(case["input"]),
        "expected": {k: digest(v) for k, v in case["expect"].items()},
        "actual": {},
    }
    started = time.monotonic()
    with tempfile.TemporaryFile() as output:
        try:
            with subprocess.Popen(
                argv,
                cwd=root,
                stdin=subprocess.PIPE,
                stdout=output,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", CONTINUITY_CHALLENGE=challenge),
            ) as proc:
                try:
                    proc.communicate((dump(case["input"]) + "\n").encode(), timeout=timeout)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.communicate()
                    result["error"] = "Timeout"
                result["exit"] = proc.returncode
        except OSError:
            result.update(error="Launch failed", exit=None)
        result["ms"] = int((time.monotonic() - started) * 1000)
        output.seek(0)
        data = output.read(MAX_OUTPUT + 1)
        result["output_hash"] = digest(data)
    if "error" in result:
        return result
    if result["exit"] != 0:
        result["error"] = "Process failed"
    elif len(data) > MAX_OUTPUT:
        result["error"] = "Oversized output"
    else:
        try:
            values = parse(data.decode("utf8"))
            require(isinstance(values, dict), "Wrong output type")
            result["actual"] = {k: digest(values[k]) for k in case["expect"] if k in values}
            if set(values) != set(case["expect"]):
                result["error"] = "Missing or extra output fields"
            elif result["actual"] != result["expected"]:
                result["error"] = "Value differs from expectation"
        except (ValueError, RecursionError, OverflowError):
            result["error"] = "Expected one valid JSON object"
    return result


def witness(root, spec):
    path = path_in(root, spec["witness"])
    require(path.stat().st_size <= 32 * 1024 * 1024, "Use a small independent observation file")
    return path.read_bytes()


def observe(root, spec, before, challenge, r):
    after = witness(root, spec)
    require(after.startswith(before) and len(after) > len(before), "Missing fresh observation")
    delta = after[len(before) :].strip()
    obj = parse(delta.decode("utf8"))
    require(
        isinstance(obj, dict) and set(obj) == {"challenge", "scope", "origin", "input_hash", "actual"},
        "Observation fields differ",
    )
    require(
        obj["challenge"] == challenge
        and obj["scope"] == spec["scope"]
        and obj["origin"] == spec["origin"]
        and obj["input_hash"] == r["input_hash"]
        and obj["actual"] == r["actual"],
        "Observation does not match entry",
    )
    r["witness"] = {"begin": len(before), "end": len(after), "hash": digest(delta), "challenge": challenge}


def run_cases(root, spec, cases, argv, timeout):
    require(0 < timeout <= 3600, "Timeout must be positive and at most 3600 seconds")
    jobs = commands(root, spec, argv)
    before = target_hashes(root, spec)
    run = dict(start=now(), root=digest(str(root)), command=jobs[spec["entry"]], targets=before, cases=[])
    if len(jobs) > 1:
        run["commands"] = jobs
    for case in cases:
        previous = witness(root, spec) if "witness" in spec else None
        challenge = secrets.token_hex(16)
        job = case.get("entry", spec["entry"])
        try:
            if checksum(path_in(root, job)) != before[job]:
                run["error"] = f"Entry changed during verification · {job}"
                break
        except (OSError, ValueError):
            run["error"] = f"Entry unavailable during verification · {job}"
            break
        row = invoke(root, jobs[job], case, timeout, challenge)
        if len(jobs) > 1:
            row["entry"] = job
        if previous is not None and not row.get("error"):
            try:
                observe(root, spec, previous, challenge, row)
            except (OSError, ValueError, TypeError, RecursionError):
                row["error"] = "Missing fresh observation matching entry, input and output"
        run["cases"].append(row)
    run["end"] = now()
    advice = list(impact.suggestions(root, before))
    if advice:
        run["advice"] = advice
    try:
        if (
            target_hashes(root, spec) != before
            or checksum(path_in(root, spec["file"])) != spec["spec_hash"]
            or checksum(path_in(root, spec["oracle"])) != spec["oracle_hash"]
        ):
            run.setdefault("error", "Evidence or target changed during verification")
    except (ValueError, OSError):
        run.setdefault("error", "Evidence or target disappeared during verification")
    return run


def passed(run):
    return (
        bool(run.get("cases"))
        and not run.get("error")
        and all(
            not c.get("error")
            and type(c.get("exit")) is int
            and c["exit"] == 0
            and c["expected"]
            and c["actual"] == c["expected"]
            for c in run["cases"]
        )
    )


def describe(run):
    failures = []
    if run.get("error"):
        failures.append(run["error"])
    for c in run["cases"]:
        if c.get("error"):
            missing = [k for k, v in c["expected"].items() if c["actual"].get(k) != v]
            label = (c["entry"] + " · ") if "entry" in c else ""
            failures.append(label + f"{c['id']} {c['error']} " + " ".join(missing))
    return ", ".join(failures) if failures else f"{len(run['cases'])} cases matched"


def confirm(root, spec, cases, run):
    require(passed(run), "Latest verification failed · " + describe(run))
    require(run["root"] == digest(str(root)), "Verification belongs to another project location")
    require(target_hashes(root, spec) == run["targets"], "Entry or target changed. Verify again")
    require(len(cases) == len(run["cases"]), "Incomplete case coverage")
    if spec.get("also"):
        require(set(run.get("commands", {})) == set(entries(spec)), "Missing command receipt")
    trace = witness(root, spec) if "witness" in spec else None
    for c, r in zip(cases, run["cases"]):
        require(
            r["id"] == c["id"]
            and r.get("entry") == c.get("entry")
            and r["kind"] == c["kind"]
            and r["input_hash"] == digest(c["input"])
            and r["expected"] == {k: digest(v) for k, v in c["expect"].items()},
            "Receipt differs from input or expectation",
        )
        if trace is not None:
            info = r.get("witness")
            require(info and 0 <= info["begin"] < info["end"] <= len(trace), "Missing observation")
            raw = trace[info["begin"] : info["end"]].strip()
            require(digest(raw) == info["hash"], "Observation changed after acceptance")
            row = parse(raw.decode("utf8"))
            require(
                row
                == dict(
                    challenge=info["challenge"],
                    scope=spec["scope"],
                    origin=spec["origin"],
                    input_hash=r["input_hash"],
                    actual=r["actual"],
                ),
                "External evidence mismatch",
            )
