"""Additional black-box checks using synthetic host events and temporary repositories."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/goal-straight/scripts"


class HookTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="goal-straight-hooks-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        (self.root / ".git").mkdir()
        self.memory = self.root / ".project-memory"
        self.cli(
            "memory",
            "record",
            data=[
                dict(op="agree", id="G1", text="Preserve original filenames", source="Sample user"),
                dict(
                    op="issue",
                    id="Q1",
                    path="Export/Names",
                    problem="Lost file suffix",
                    accept="Retain extensions after export",
                    source="Sample report",
                ),
                dict(op="focus", id="Q1"),
            ],
        )

    def cli(self, name, *args, data=None, ok=True):
        proc = subprocess.run(
            [sys.executable, "-ISB", str(SCRIPTS / (name + ".py")), *args],
            cwd=self.root,
            text=True,
            input=json.dumps(data),
            timeout=10,
            capture_output=True,
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stderr or proc.stdout)
        return proc.stdout if ok else proc.stderr

    def event(self, event, **fields):
        obj = dict(
            hook_event_name=event, cwd=str(self.root), session_id="fixture", turn_id="test", **fields
        )
        return json.loads(self.cli("history_hook", self.root, data=obj)).get("hookSpecificOutput", {})

    def test_repeated_edits_and_read(self):
        context = self.event("UserPromptSubmit", prompt="Also build an installer")["additionalContext"]
        turn = re.search(r"Turn ID · ([a-f0-9]{8})", context)[1]
        for tool, payload in [
            ("Edit", {"file_path": "a.py"}),
            ("Write", {"path": "b.py"}),
            ("apply_patch", {"input": "*** Begin Patch\n*** Add File: c.py\n+x\n*** End Patch"}),
        ]:
            for _ in range(2):
                reply = self.event("PreToolUse", tool_name=tool, tool_input=payload)
                self.assertEqual(reply["permissionDecision"], "deny")
                self.assertIn(turn, reply["permissionDecisionReason"])
        self.assertEqual(self.event("PreToolUse", tool_name="Read", tool_input={"path": "a.py"}), {})
        self.cli(
            "memory",
            "record",
            data=dict(op="stay", id="Q1", turn=turn, why="The installer reproduces suffix loss on export"),
        )
        self.assertEqual(self.event("PreToolUse", tool_name="Write", tool_input={"path": "b.py"}), {})

    def test_long_index(self):
        self.cli(
            "memory",
            "record",
            data=dict(
                op="try",
                id="T1",
                issue="Q1",
                method="Rename output",
                gap="Archive strips suffix",
                result="Partial",
                next="Inspect archive",
                source="Fixture",
            ),
        )
        (self.memory / "index.jsonl").write_text(
            "".join(
                json.dumps(
                    dict(id=f"noise{i}", source="Synthetic", text=f"Unrelated details about sorting {i}")
                )
                + "\n"
                for i in range(600)
            )
        )
        for event, fields in [
            ("UserPromptSubmit", {"prompt": "Progress?"}),
            ("SessionStart", {"source": "compact"}),
        ]:
            summary = self.event(event, **fields)["additionalContext"]
            self.assertLessEqual(len(summary), 2150)
            for text in ("Goal G1", "Focus Q1", "Archive strips suffix", "Inspect archive"):
                self.assertIn(text, summary)

    def test_config_preserves_other_hooks(self):
        directory = self.root / ".codex"
        directory.mkdir()
        path = directory / "hooks.json"
        original = '{"hooks":{}}'
        path.write_text(original)
        self.assertIn("Preserved", self.cli("configure", "--install", ok=False))
        self.assertEqual(path.read_text(), original)

    def test_install_in_scratch_project(self):
        preview = json.loads(self.cli("configure"))
        self.cli("configure", "--install")
        self.cli("configure", "--install")
        self.assertEqual(preview, json.loads((self.root / ".codex/hooks.json").read_text()))
        self.assertEqual(set(preview["hooks"]), {"UserPromptSubmit", "SessionStart", "PreToolUse", "Stop"})

    def test_memory_link_is_rejected(self):
        target = self.root / "other"
        target.write_text("ignored")
        (self.memory / "index.jsonl").symlink_to(target)
        self.assertIn("Linked memory file", self.cli("memory", "show", ok=False))

    def test_quoted_work_does_not_switch(self):
        summary = self.event("UserPromptSubmit", prompt='Explain the phrase "pause the current task".')[
            "additionalContext"
        ]
        self.assertNotIn("directed to switch", summary)


if __name__ == "__main__":
    unittest.main(verbosity=2)
