"""Shared file and JSON invariants. No subprocess or network access."""

import hashlib
import json
import math
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def clean(value):
    return " ".join(value.split())


def field(e, key):
    value = e.get(key)
    require(isinstance(value, str) and value.strip(), f"Invalid or missing {key}")
    return clean(value)


def ident(e, key="id"):
    value = field(e, key)
    require(
        re.fullmatch(r"[A-Za-z0-9_-]{1,48}", value) and value == e[key],
        f"{key} must be a short identifier using letters, numbers, _ or -",
    )
    return value


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "Duplicate JSON key")
        result[k] = v
    return result


def finite(value):
    number = float(value)
    require(math.isfinite(number), "Invalid JSON number")
    return number


def parse(data):
    return json.loads(data, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)


def dump(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else dump(data).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def regular(path):
    require(not path.is_symlink() and path.is_file(), f"Expected a regular project file named {path.name}")
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"Refusing linked file {path.name}")
    return path


def project_marker(directory):
    config = directory / ".codex"
    return config.is_symlink() or any(
        marker.is_symlink() or marker.exists()
        for marker in (directory / ".project-memory", directory / ".git", config / "hooks.json")
    )


def project_root(start=None):
    """Use the closest project marker, including broken links and Git worktrees.

    A malformed marker must never make a child fall back to an ancestor's ledger.
    Without any marker, initialize exactly where the user invoked the command.
    """
    here = Path(start or Path.cwd()).resolve()
    home = Path.home().resolve()
    for directory in (here, *here.parents):
        # A host's global hooks directory must not turn the whole home into one project.
        if directory != here and (directory == home or directory.parent == directory):
            break
        if project_marker(directory):
            return directory
    return here


def replace_file(path, content):
    require(not path.is_symlink(), f"Refusing to overwrite linked file {path.name}")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


@contextmanager
def locked(folder):
    require(not folder.is_symlink(), "Use the project's own memory folder")
    folder.mkdir(exist_ok=True, mode=0o700)
    path = folder / ".lock"
    try:
        path.touch(exist_ok=False, mode=0o600)
    except FileExistsError:
        raise ValueError("Write in progress or interrupted. Inspect .lock and reload the ledger") from None
    try:
        yield
    finally:
        path.unlink()


def snapshot(folder, allow_new=False):
    require(not folder.is_symlink(), "Memory directory cannot be a symlink")
    if folder.exists():
        require(folder.is_dir(), "Invalid memory directory")
    parts = []
    for name in ("events.jsonl", "index.jsonl"):
        path = folder / name
        require(not path.is_symlink(), f"Linked memory file {name}")
        parts.append(regular(path).read_bytes() if path.exists() else b"")
    if (folder / "events.jsonl").exists() or not allow_new:
        require(parts[0].strip(), "No nonempty event ledger found")
    else:
        require(
            not any((folder / n).exists() for n in ("focus.md", "attempts.md", "index.jsonl", ".checks")),
            "Missing ledger. Restore a trusted copy",
        )
    return digest(b"\x00".join(parts)), parts


def rows(raw):
    for i, line in enumerate(raw.decode("utf-8").split("\n"), 1):
        if line.strip():
            try:
                value = parse(line)
                require(isinstance(value, dict), "Expected a JSON object")
                yield value
            except ValueError as exc:
                raise ValueError(f"Line {i} failed · {exc}") from exc
