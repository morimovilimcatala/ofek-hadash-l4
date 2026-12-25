"""Boolean rules over a list that no rule applies (MMS-777, tools/unapplied.py).

data/unapplied-predicates.toml names every one and says why it is left so.
The record and the sweep are held equal both ways: a rule the sweep finds and
the record does not name is a limit nobody looked at, and a row the sweep no
longer finds is a record gone stale. The count of each kind is exact, so a
fix that applies a limit lowers LIMITS in the same commit.
"""
from __future__ import annotations

import collections
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import unapplied  # noqa: E402

# What raising one of these would mean: a new rule over a list that no rule
# applies. LIMITS above all: a limit on what a case holds, left unapplied.
LIMITS = 0
ANSWERS = 27
INVARIANTS = 33


class TheRecordIsTheSweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = unapplied.unapplied()
        cls.rows = unapplied.record()

    def test_every_rule_the_sweep_finds_is_recorded(self):
        self.assertEqual(sorted(set(self.found) - set(self.rows)), [],
                         "add a row to data/unapplied-predicates.toml, or apply the rule")

    def test_every_row_is_still_found(self):
        self.assertEqual(sorted(set(self.rows) - set(self.found)), [],
                         "the rule is applied or gone: remove its row")

    def test_each_row_names_its_file(self):
        for name, row in self.rows.items():
            with self.subTest(name=name):
                if name in self.found:
                    self.assertEqual(row["file"], str(self.found[name][0].relative_to(ROOT)))

    def test_each_row_says_what_it_is_and_why(self):
        for name, row in self.rows.items():
            with self.subTest(name=name):
                self.assertIn(row.get("kind"), unapplied.KINDS)
                self.assertTrue(row.get("why", "").strip())
                if row["kind"] == "limit":
                    self.assertRegex(row.get("issue", ""), r"^MMS-\d+$")
                else:
                    self.assertNotIn("issue", row)

    def test_the_counts_are_exact(self):
        kinds = collections.Counter(r["kind"] for r in self.rows.values())
        self.assertEqual((kinds["limit"], kinds["answer"], kinds["invariant"]),
                         (LIMITS, ANSWERS, INVARIANTS))


class TheSweepFindsTheClass(unittest.TestCase):
    """takanon §1.12's not-both rule, as it stood before MMS-777 applied it."""

    def test_an_unapplied_limit_is_found_and_an_applied_one_is_not(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "l4/takanon").mkdir(parents=True)
            (root / "l4/roots").mkdir(parents=True)
            rule = ("GIVEN held IS A LIST OF `role allowance`\nGIVETH A BOOLEAN\n"
                    "DECIDE `not held together` held IF\n    NOT (elem `a` held AND elem `b` held)\n\n"
                    "#ASSERT `not held together` (LIST `a`)\n")
            (root / "l4/takanon/1.12.l4").write_text(rule, encoding="utf-8")
            root_file = root / "l4/roots/salary-root.l4"
            root_file.write_text("GIVEN xs IS A LIST OF NUMBER\nGIVETH A NUMBER\nDECIDE `sum of` xs IS sum xs\n",
                                 encoding="utf-8")
            saved = unapplied.L4
            try:
                unapplied.L4 = root / "l4"
                self.assertIn("not held together", unapplied.unapplied())
                root_file.write_text(root_file.read_text() + "-- `not held together` in a comment\n",
                                     encoding="utf-8")
                self.assertIn("not held together", unapplied.unapplied())
                root_file.write_text(root_file.read_text()
                                     + "\nGIVEN xs IS A LIST OF `role allowance`\nGIVETH A BOOLEAN\n"
                                       "DECIDE `paid` xs IF `not held together` xs\n", encoding="utf-8")
                self.assertNotIn("not held together", unapplied.unapplied())
            finally:
                unapplied.L4 = saved


if __name__ == "__main__":
    unittest.main()
