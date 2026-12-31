"""Generate or install the project hooks without granting trust."""

import argparse
import json
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import project_root, snapshot
from history_hook import recall


def configuration(root, script, executable):
    command = shlex.join([str(executable), "-I", "-S", "-B", str(script), str(root)])
    group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
    return {
        "hooks": {
            name: [dict(group, **({"matcher": "compact"} if name == "SessionStart" else {}))]
            for name in ("UserPromptSubmit", "PreToolUse", "Stop", "SessionStart")
        }
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true")
    opts = parser.parse_args()
    root = project_root()
    hook = Path(__file__).resolve().with_name("history_hook.py")
    recall(snapshot(root / ".project-memory")[1], "")
    entry = configuration(root, hook, sys.executable)
    contents = json.dumps(entry, ensure_ascii=False, indent=2) + "\n"
    if not opts.install:
        print(contents, end="")
        return
    folder = root / ".codex"
    if folder.is_symlink():
        sys.exit("Use the project's own .codex directory.")
    folder.mkdir(exist_ok=True)
    path = folder / "hooks.json"
    if path.is_symlink() or (path.exists() and json.loads(path.read_text(encoding="utf8")) != entry):
        sys.exit(
            "Preserved existing hooks.json. Preview the configuration and merge distinct events manually."
        )
    if not path.exists():
        with path.open("x", encoding="utf8") as f:
            f.write(contents)
    print(f"Configured {path}. Review the commands in Codex Hooks settings.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        sys.exit(f"Configuration unchanged · {exc}")
