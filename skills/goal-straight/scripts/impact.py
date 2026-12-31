"""Bounded, read-only Python call-site search. No imports of project code."""

import ast
import os
from pathlib import Path

from common import project_marker, regular, require

# Keep inspection out of generated trees. Report incomplete analysis explicitly.
OMIT = {"venv", "env", "__pycache__", "node_modules", "build", "dist", "site-packages"}
MAX_FILES, MAX_SOURCE, MAX_BYTES = 600, 512 * 1024, 6 * 1024 * 1024


def tree(path):
    if regular(path).stat().st_size > MAX_SOURCE:
        raise ValueError("File too large for static analysis")
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=path.name)


PARSE_ERRORS = (ValueError, SyntaxError, RecursionError, OverflowError, OSError)


def sources(root, skipped):
    names = set()
    budget = MAX_BYTES
    for count, (directory, children, files) in enumerate(
        os.walk(root, onerror=lambda _: skipped.append("Unreadable directory"))
    ):
        if count >= 1200:
            skipped.append("Directory limit reached")
            break
        base = Path(directory)
        children[:] = sorted(
            d
            for d in children
            if not d.startswith(".")
            and d not in OMIT
            and not (base / d).is_symlink()
            and not project_marker(base / d)
        )
        for file in sorted(files):
            if not file.endswith(".py") or file.startswith("."):
                continue
            path = base / file
            name = path.relative_to(root).as_posix()
            try:
                size = regular(path).stat().st_size
            except PARSE_ERRORS:
                skipped.append(name)
                continue
            if size > MAX_SOURCE:
                skipped.append(name)
                continue
            budget -= size
            if len(names) >= MAX_FILES or budget < 0:
                skipped.append("File or byte limit reached")
                return names
            names.add(name)
    return names


def resolve(name, level, parts, names):
    # Handle sibling modules, root imports, a conventional src/ layout and packages.
    folder = Path(name).parent
    if level:
        if level > len(folder.parts) + 1:
            return None
        bases = [folder.parents[level - 2] if level > 1 else folder]
    else:
        bases = (folder, Path(), Path("src"))
    for base in bases:
        module = base.joinpath(*parts)
        for key in (module.as_posix() + ".py", (module / "__init__.py").as_posix()):
            if key in names:
                return key
    return None


def calls(name, node, names):
    imports = {}
    for item in ast.walk(node):
        if isinstance(item, ast.ImportFrom):
            prefix = item.module.split(".") if item.module else []
            for alias in item.names:
                imports[alias.asname or alias.name] = (item.level, [*prefix, alias.name])
        elif isinstance(item, ast.Import):
            for alias in item.names:
                first = alias.name.split(".")[0]
                imports[alias.asname or first] = (0, alias.name.split(".") if alias.asname else [first])
    for item in ast.walk(node):
        if not isinstance(item, ast.Call):
            continue
        func = item.func
        attrs = []
        while isinstance(func, ast.Attribute):
            attrs.append(func.attr)
            func = func.value
        if isinstance(func, ast.Name) and func.id in imports:
            level, base = imports[func.id]
            parts = [*base, *reversed(attrs)]
            if len(parts) < 2:
                continue
            path = resolve(name, level, parts[:-1], names)
            if path and path != name:
                yield (path, parts[-1], item.lineno)


def executable(node):
    for item in node.body:
        if isinstance(item, ast.If) and isinstance(item.test, ast.Compare):
            operands = [item.test.left, *item.test.comparators]
            if (
                any(isinstance(x, ast.Name) and x.id == "__name__" for x in operands)
                and any(isinstance(x, ast.Constant) and x.value == "__main__" for x in operands)
                and any(isinstance(op, ast.Eq) for op in item.test.ops)
            ):
                return True
        if isinstance(item, (ast.Expr, ast.Assign)):
            for sub in ast.walk(item):
                if (
                    isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id in ("print", "input")
                ):
                    return True
                if (
                    isinstance(sub, ast.Attribute)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == "sys"
                    and sub.attr in ("stdin", "stdout", "argv")
                ):
                    return True
    return False


def index(root, skipped, names):
    graph = {}
    commands = set()
    for name in sorted(names):
        try:
            node = tree(root / name)
            graph[name] = list(calls(name, node, names))
            if executable(node):
                commands.add(name)
        except PARSE_ERRORS:
            skipped.append(name)
    return graph, commands


def advice(name, node):
    """Point out trivial single-product factories. Do not veto an architectural choice."""
    classes = {c.name: c for c in node.body if isinstance(c, ast.ClassDef)}
    for cls in classes.values():
        methods = [m for m in cls.body if not isinstance(m, ast.Expr)]
        if (
            len(methods) != 1
            or not isinstance(methods[0], ast.FunctionDef)
            or cls.bases
            or cls.decorator_list
        ):
            continue
        method = methods[0]
        if not (cls.name.lower().endswith("factory") or method.name in ("create", "build", "make")):
            continue
        if len(method.body) != 1 or not isinstance(method.body[0], ast.Return):
            continue
        value = method.body[0].value
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id in classes
            and value.func.id != cls.name
        ):
            yield f"{name}:{cls.lineno} · {cls.name} only constructs {value.func.id}. Consider direct construction if interfaces and configuration allow."


def inspect(root, name):
    require(name.endswith(".py"), "Select a Python source file in this project")
    try:
        node = tree(root / name)
    except PARSE_ERRORS as exc:
        raise ValueError("File too large or invalid. Check callers manually") from exc
    skipped = []
    graph, commands = index(root, skipped, sources(root, skipped))
    reached = {name}
    found = []
    while True:
        prior = set(reached)
        for caller, edges in graph.items():
            if caller in reached:
                continue
            matches = [
                dict(file=caller, line=line, via=src, symbol=s) for src, s, line in edges if src in prior
            ]
            if matches:
                found.extend(matches)
                reached.add(caller)
        if reached == prior:
            break
    return dict(
        file=name,
        definitions={
            x.name: x.lineno
            for x in node.body
            if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        },
        uses=[dict(file=src, symbol=s, line=line) for src, s, line in graph.get(name, [])],
        callers=found,
        entries=sorted(reached & commands),
        advice=list(advice(name, node)),
        skipped=skipped,
        note="Static candidates only. Check shared implementations, dynamic calls, branches and unscanned entry points.",
    )


def check(root, entries, excluded, notes):
    """Only a shared, statically identifiable call from runnable files needs a decision."""
    jobs = [name for name in entries if name.endswith(".py")]
    if not jobs:
        return []
    skipped = []
    names = sources(root, skipped)
    wanted = set()
    for name in jobs:
        try:
            wanted.update((src, s) for src, s, _ in calls(name, tree(root / name), names))
        except PARSE_ERRORS:
            skipped.append(name)
    if wanted:
        graph, commands = index(root, skipped, names)
        missing = []
        for other in sorted(commands):
            for src, s, line in graph[other]:
                if (src, s) not in wanted:
                    continue
                if other not in entries and other not in excluded:
                    missing.append(f"{other}:{line} calls {s} from {src}")
                    break
        require(
            not missing,
            "Unchecked entry points sharing logic · "
            + ", ".join(missing[:8])
            + ". Include them in also or give individual reasons in exclude.",
        )
    if skipped and notes is not None:
        notes.append(
            f"Static analysis skipped {len(set(skipped))} items. Run impact and check other entry points manually."
        )
    return sorted({src for src, _ in wanted})


def suggestions(root, names):
    for name in names:
        if name.endswith(".py"):
            try:
                yield from advice(name, tree(root / name))
            except PARSE_ERRORS:
                yield f"Check {name} manually. No structural analysis available."
