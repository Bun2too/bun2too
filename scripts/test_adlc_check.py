"""Tests for scripts/adlc_check.py. Run: python3 -m unittest discover -s scripts -p 'test_adlc_check.py'"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import adlc_check  # noqa: E402

HEAD = "a1b2c3d" + "0" * 33
NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)


def repo(comments=(), base="main", refs=(), reviews=(), **more):
    pr = {"number": 1, "title": "t", "baseRefName": base, "headRefOid": HEAD, "mergeable": "MERGEABLE", "updatedAt": "2026-12-31T11:00:00Z",
          "author": {"login": "x"}, "labels": {"nodes": []}, "comments": {"nodes": [{"body": b, "createdAt": f"2026-12-31T08:0{i}:00Z"} for i, b in enumerate(comments)]},
          "reviews": {"nodes": [{"body": b, "createdAt": "2026-12-31T08:30:00Z"} for b in reviews]}}
    return {"name": "r", "defaultBranchRef": {"name": "main"}, "pullRequests": {"nodes": [{**pr, **more}]}, "refs": {"nodes": list(refs)}}


def ref(name, oid="b" * 40, merged=None):
    return {"name": name, "target": {"oid": oid}, "associatedPullRequests": {"nodes": [{"headRefOid": merged}] if merged else []}}


class Leftovers(unittest.TestCase):
    def found(self, *args, **more):
        return " ".join(adlc_check.leftovers(repo(*args, **more), NOW))

    def test_active_pull_request_is_not_a_leftover(self):
        self.assertEqual(self.found(), "")

    def test_pass_must_be_the_newest_verdict_on_this_version(self):
        ok = f"Reviewed commit: {HEAD}\n\nCROSS-REVIEW (codex): PASS"
        self.assertIn("not merged", self.found([ok]))
        self.assertIn("not merged", self.found([f"PASS, reviewed `{HEAD}`."]))
        self.assertEqual(self.found([ok, ok.replace("PASS", "FAIL")]), "")
        self.assertEqual(self.found([ok, f"Reviewed commit: {HEAD} with findings\n\n1. Required"]), "")
        self.assertIn("not merged", self.found([ok, f"Merging {HEAD} next."]))
        self.assertEqual(self.found(["Reviewed commit: 9999999\nCROSS-REVIEW (codex): PASS"]), "")
        self.assertEqual(self.found([f"{HEAD}: this will not PASS yet"]), "")

    def test_every_documented_verdict_format_counts(self):
        for verdict in ("VERDICT: PASS", "CROSS-REVIEW: PASS", "CROSS-REVIEW (codex): PASS", "**PASS**"):
            self.assertIn("not merged", self.found([f"Reviewed commit: {HEAD}\n{verdict}"]), verdict)
        ok = f"Reviewed commit: {HEAD}\nPASS"
        self.assertIn("not merged", self.found(reviews=[ok]))
        self.assertEqual(self.found([ok], reviews=[ok.replace("PASS", "FAIL")]), "")

    def test_owner_decisions_are_listed_apart(self):
        labels = {"nodes": [{"name": "owner-decision"}]}
        idle = repo(updatedAt="2026-12-01T00:00:00Z", labels=labels)
        self.assertEqual(adlc_check.leftovers(idle, NOW), [])
        self.assertEqual(adlc_check.waiting(idle), ["r #1: t"])
        self.assertEqual(adlc_check.waiting(repo()), [])

    def test_stacked_conflicting_and_idle(self):
        self.assertIn("stacked on feature", self.found(base="feature", refs=[ref("feature")]))
        self.assertEqual(self.found(base="dev", refs=[ref("dev")]), "")
        self.assertIn("conflicts", self.found(mergeable="CONFLICTING"))
        self.assertIn("no activity since 2026-12-20", self.found(updatedAt="2026-12-20T00:00:00Z"))

    def test_only_fully_merged_branches_are_listed(self):
        self.assertIn("old", self.found(refs=[ref("old", "c" * 40, "c" * 40)]))
        self.assertEqual(self.found(refs=[ref("moved", "c" * 40, "d" * 40), ref("main", "c" * 40, "c" * 40)]), "")


if __name__ == "__main__":
    unittest.main()
