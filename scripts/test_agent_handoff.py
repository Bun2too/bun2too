"""Tests for scripts/agent_handoff.py against a temporary hub; agent-tell.sh is replaced by a stub.

Run: python3 -m unittest discover -s scripts -p 'test_agent_handoff.py'
"""

from __future__ import annotations

import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_handoff  # noqa: E402

QUEUE = """# Global Agent Task Queue

## Agent Rules
- Pick the top unchecked `[ ]` task that does NOT have a `BLOCKED:` note.

## Queue

- [x] **BUN-65: Customer360 phase 2**
  - **Owner:** claude
  - **Repo:** `/repo/customer360`
  - DONE: claude 2026-12-14T01:44:09Z.

- [ ] **BUN-64: Customer360 phase 1**
  - **Owner:** codex
  - **Repo:** `/repo/customer360`
  - **Verify:** `make check`

- [ ] **

- [ ] **BUN-66: Customer360 phase 3**
  - **Owner:** claude
  - **Repo:** `/repo/customer360`
  - BLOCKED: BUN-64 (BUN-65 done 2026-12-14; PLAN approved).

- [ ] **BUN-68: Customer360 phase 5**
  - **Owner:** codex
  - BLOCKED: BUN-66 (PLAN approved).

- [ ] **BUN-28: qa and prod plans**
  - **Owner:** claude
  - BLOCKED: BUN-24 (AWS accounts are placeholders) and BUN-64.

- [ ] **BUN-31: Authority records**
  - **Owner:** claude
  - BLOCKED: owner decision on option 2.
"""

TELL = """#!/bin/sh
printf '%s|%s\\n' "$1" "$2" >> "$TELL_LOG"
exit "${TELL_EXIT:-0}"
"""


class HandoffTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.tasks = root / "TASKS.md"
        self.tasks.write_text(QUEUE, encoding="utf-8")
        self.log = root / "tell.log"
        stub = root / "agent-tell.sh"
        stub.write_text(TELL, encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        self.env = {"AGENT_HUB": str(root), "AGENT_TELL": str(stub), "TELL_LOG": str(self.log)}
        self.saved = {k: os.environ.get(k) for k in [*self.env, "TELL_EXIT"]}
        os.environ.update(self.env)
        os.environ.pop("TELL_EXIT", None)

    def tearDown(self) -> None:
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.dir.cleanup()

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = agent_handoff.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def pushes(self) -> list[tuple[str, str]]:
        if not self.log.exists():
            return []
        return [tuple(line.split("|", 1)) for line in self.log.read_text().splitlines()]  # type: ignore[misc]

    def block(self, key: str) -> list[str]:
        lines = self.tasks.read_text().splitlines()
        task = agent_handoff.parse(lines)[key]
        return lines[task.start : task.end]

    def test_the_bun64_idle_case_reaches_claude_and_closes(self) -> None:
        # 2026-12-14: Codex waited on Claude for the Jira start, and the wait lived only in its pane.
        code, _ = self.run_cli("ask", "codex", "claude", "BUN-64", "Jira: 8 points, active sprint, In Progress")
        self.assertEqual(code, 0)
        self.assertRegex(self.block("BUN-64")[-1], r"^  - NEEDS: claude from codex \S+Z: Jira: 8 points, active sprint, In Progress$")
        self.assertEqual(self.pushes()[0][0], "claude")
        self.assertIn("agent_handoff.py done claude BUN-64", self.pushes()[0][1])

        code, out = self.run_cli("inbox", "claude")
        self.assertEqual(code, 0)
        self.assertIn("NEEDS BUN-64 from codex", out)

        code, _ = self.run_cli("done", "claude", "BUN-64", "comment 10134; In Progress in BUN Sprint 1")
        self.assertEqual(code, 0)
        self.assertRegex(self.block("BUN-64")[-1], r"^  - HANDED: claude \S+Z for codex \(asked \S+Z\): Jira: .* -> comment 10134;")
        self.assertEqual(self.pushes()[-1][0], "codex")
        self.assertIn("nothing waiting on claude", self.run_cli("inbox", "claude")[1])

    def test_a_repeated_ask_reminds_without_a_second_record(self) -> None:
        self.run_cli("ask", "codex", "claude", "BUN-64", "review PR #5")
        code, out = self.run_cli("ask", "codex", "claude", "BUN-64", "review  PR #5")
        self.assertEqual(code, 0)
        self.assertIn("already open since", out)
        self.assertEqual(sum("NEEDS:" in line for line in self.block("BUN-64")), 1)
        self.assertEqual(len(self.pushes()), 2)

    def test_a_failed_push_keeps_the_record_and_exits_4(self) -> None:
        os.environ["TELL_EXIT"] = "1"
        code, _ = self.run_cli("ask", "claude", "codex", "BUN-64", "rebase on f54467c")
        self.assertEqual(code, 4)
        self.assertIn("NEEDS: codex from claude", self.block("BUN-64")[-1])
        self.assertIn("NEEDS BUN-64 from claude", self.run_cli("inbox", "codex")[1])

    def test_the_rest_of_the_queue_is_untouched(self) -> None:
        self.run_cli("ask", "codex", "claude", "BUN-64", "Jira start")
        after = self.tasks.read_text().splitlines()
        self.assertEqual([line for line in after if "NEEDS:" not in line], QUEUE.splitlines())

    def test_unknown_tasks_people_and_empty_requests_change_nothing(self) -> None:
        self.assertEqual(self.run_cli("ask", "codex", "claude", "BUN-99", "anything")[0], 1)
        self.assertEqual(self.run_cli("ask", "codex", "codex", "BUN-64", "anything")[0], 2)
        self.assertEqual(self.run_cli("ask", "gemini", "claude", "BUN-64", "anything")[0], 2)
        self.assertEqual(self.run_cli("ask", "codex", "claude", "BUN-64", "   ")[0], 2)
        self.assertEqual(self.run_cli("done", "claude", "BUN-64", "nothing was asked")[0], 1)
        self.assertEqual(self.run_cli("inbox")[0], 2)
        self.assertEqual(self.tasks.read_text(), QUEUE)
        self.assertEqual(self.pushes(), [])

    def test_a_handoff_to_the_owner_is_recorded_and_not_pushed(self) -> None:
        code, out = self.run_cli("ask", "claude", "owner", "BUN-31", "decide option 2 on relay-press PR #16")
        self.assertEqual(code, 0)
        self.assertIn("say it in your reply", out)
        self.assertEqual(self.pushes(), [])
        self.assertIn("NEEDS BUN-31 from claude", self.run_cli("inbox", "owner")[1])

    def test_agy_is_antigravity(self) -> None:
        self.run_cli("ask", "claude", "agy", "BUN-64", "quality pass on PR #5")
        self.assertIn("NEEDS: antigravity from claude", self.block("BUN-64")[-1])
        self.assertIn("NEEDS BUN-64", self.run_cli("inbox", "antigravity")[1])

    def test_released_hands_newly_unblocked_tasks_to_their_owners(self) -> None:
        self.assertEqual(self.run_cli("released", "codex", "BUN-64")[0], 1)  # not done yet
        self.tasks.write_text(QUEUE.replace("- [ ] **BUN-64", "- [x] **BUN-64"), encoding="utf-8")
        code, out = self.run_cli("released", "codex", "BUN-64")
        self.assertEqual(code, 0)
        self.assertIn("NEEDS: claude from codex", self.block("BUN-66")[-1])  # its only blocker is done
        self.assertIn("BUN-28 still waits on BUN-24", out)  # BUN-24 is not a done task in the queue
        self.assertNotIn("NEEDS", "\n".join(self.block("BUN-28")))
        self.assertEqual([to for to, _ in self.pushes()], ["claude"])

    def test_inbox_shows_a_task_whose_blockers_are_all_done(self) -> None:
        self.tasks.write_text(QUEUE.replace("- [ ] **BUN-64", "- [x] **BUN-64"), encoding="utf-8")
        out = self.run_cli("inbox", "claude")[1]
        self.assertIn("UNBLOCKED BUN-66: BUN-64, BUN-65 done", out)
        self.assertNotIn("BUN-28", out)  # still blocked by BUN-24
        self.assertNotIn("BUN-31", out)  # an owner decision names no task

    def test_released_tells_you_when_the_unblocked_task_is_yours(self) -> None:
        self.tasks.write_text(QUEUE.replace("- [ ] **BUN-66", "- [x] **BUN-66"), encoding="utf-8")
        code, out = self.run_cli("released", "codex", "BUN-66")
        self.assertEqual(code, 0)
        self.assertIn("BUN-68 is yours and unblocked", out)
        self.assertEqual(self.pushes(), [])

    @unittest.skipIf(os.geteuid() == 0, "root ignores file modes")
    def test_a_read_only_queue_still_shows_the_inbox_and_refuses_writes_clearly(self) -> None:
        # 2026-12-14: Codex's sandbox can't write ~/.agent-hub, and inbox failed on the lock file.
        self.assertEqual(self.run_cli("ask", "claude", "codex", "BUN-64", "cross-review PR #6")[0], 0)
        root, lock = Path(self.dir.name), Path(self.dir.name) / ".tasks.lock"
        before = self.tasks.read_text()
        lock.chmod(0o444)
        root.chmod(0o555)
        try:
            code, out = self.run_cli("inbox", "codex")
            self.assertEqual(code, 0)
            self.assertIn("NEEDS BUN-64 from claude", out)

            code, out = self.run_cli("done", "codex", "BUN-64", "PASS")
            self.assertEqual(code, 3)
            self.assertIn("Nothing recorded: post it on the PR or in your reply", out)
            self.assertEqual(self.tasks.read_text(), before)
        finally:
            root.chmod(0o755)
            lock.chmod(0o644)


if __name__ == "__main__":
    unittest.main()
