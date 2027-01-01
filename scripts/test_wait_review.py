"""python3 -m unittest scripts/test_wait_review.py   Needs jq. Uses a pretend gh, never the network."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("wait-review.sh")
SHA = "a" * 40
# Serves head.json and comments.json. While a file named "down" holds a number above 0, it fails and counts down.
GH = r"""#!/usr/bin/env bash
cd "$(dirname "$0")"
n=$(cat down); if [ "$n" -gt 0 ]; then echo $((n - 1)) > down; exit 1; fi
case "$*" in *pulls*) f=head.json ;; *) f=comments.json ;; esac
while [ "$1" != --jq ]; do shift; done
jq -r "$2" $f
"""


def comment(login, text):
    return {"user": {"login": login}, "html_url": "https://x/1", "body": text}


def review(who="codex", verdict="PASS", sha=SHA, after="\n\nLooks right."):
    return f"Reviewed commit: {sha}\nCROSS-REVIEW ({who}): {verdict}{after}"


@unittest.skipUnless(shutil.which("jq"), "needs jq")
class WaitReview(unittest.TestCase):
    def go(self, *comments, head=SHA, down=0, sha=SHA, seconds=3):
        with tempfile.TemporaryDirectory() as folder:
            at = Path(folder)
            (at / "gh").write_text(GH)
            (at / "gh").chmod(0o755)
            (at / "down").write_text(str(down))
            (at / "head.json").write_text(json.dumps({"head": {"sha": head}, "user": {"login": "bun2too-claude[bot]"}}))
            (at / "comments.json").write_text(json.dumps(comments))
            try:
                done = subprocess.run([SCRIPT, "7", sha, "0.05"], capture_output=True, text=True, timeout=seconds,
                                      env={**os.environ, "PATH": f"{folder}:{os.environ['PATH']}"})
            except subprocess.TimeoutExpired:
                return "waiting"
            return done.returncode

    def test_verdicts(self):
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review())), 0)
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review(after=""))), 0)
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review(verdict="FAIL"))), 1)
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review(verdict="FAIL")), comment("bun2too-codex[bot]", review())), 0)

    def test_moved_head_and_wrong_use(self):
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review()), head="b" * 40), 3)
        self.assertEqual(self.go(sha="abc"), 2)

    def test_a_short_outage_is_retried_and_a_long_one_is_not_a_fail(self):
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review()), down=4), 0)
        self.assertEqual(self.go(comment("bun2too-codex[bot]", review()), down=99), 4)

    def test_these_never_count(self):
        self.assertEqual(self.go(
            comment("bun2too-claude[bot]", review()),               # the author quotes a verdict
            comment("bun2too-claude[bot]", review(who="claude")),   # the author reviews its own work
            comment("bun2too-claude[bot]", "Relayed for codex:\n" + "\n".join("> " + line for line in review().split("\n"))),
            comment("someone", review()),                           # a stranger
            comment("bun2too-antigravity[bot]", review()),          # one agent speaks for another
            comment("bun2too-codex[bot]", review(sha="b" * 40)),    # another commit
            comment("bun2too-codex[bot]", review(after="\nCROSS-REVIEW (codex): FAIL")),  # two verdicts
            comment("bun2too-codex[bot]", f"Reviewed commit: {SHA}\nI will write CROSS-REVIEW (codex): PASS later"),
            seconds=1), "waiting")


if __name__ == "__main__":
    unittest.main()
