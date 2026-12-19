"""tools/mutfuzz.py's own logic: which lines a question reaches in its
instrument and what changes are made there. The L4 is not run here; `make
mutfuzz` runs it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mutfuzz as M  # noqa: E402

TEXT = """IMPORT prelude

-- a comment with 99 in it
GIVEN n IS A NUMBER
GIVETH A NUMBER
DECIDE `the days for` n IS
    IF n AT LEAST 25 THEN `the long service days`
    ELSE 12

`the long service days` MEANS 13

GIVEN n IS A NUMBER
GIVETH A NUMBER
DECIDE `something the question never asks` n IS
    n PLUS 7
"""


class Reach(unittest.TestCase):
    def test_only_what_the_expression_reaches(self):
        names = [d.name for d in M.reached(TEXT, "`the days for` 30")]
        self.assertEqual(names, ["the days for", "the long service days"])

    def test_the_changes(self):
        changes = {(before, after) for _, _, _, before, after in M.sites(TEXT, M.reached(TEXT, "`the days for` 3"))}
        self.assertEqual(changes, {("AT LEAST", "GREATER THAN"), ("25", "26"), ("12", "13"), ("13", "14")})

    def test_names_comments_and_strings_are_left_alone(self):
        text = 'DECIDE `the 2011 rate` IS\n    "5 days" EQUALS "x" -- 99\n'
        self.assertEqual(M.sites(text, M.reached(text, "`the 2011 rate`")), [])

    def test_a_change_is_one_edit(self):
        site = next(s for s in M.sites(TEXT, M.reached(TEXT, "`the days for` 3")) if s[3] == "25")
        changed = M.apply(TEXT, site)
        self.assertIn("AT LEAST 26 THEN", changed)
        self.assertEqual(sum(a != b for a, b in zip(TEXT.splitlines(), changed.splitlines())), 1)

    def test_a_decimal_grows_by_a_tenth(self):
        text = "DECIDE `rate` IS\n    0.5\n"
        self.assertEqual(M.sites(text, M.reached(text, "`rate`"))[0][4], "0.55")


class Report(unittest.TestCase):
    def test_plain_outcomes(self):
        ms = [M.Mutant("daycare", "s", "agreement 10.10.2011", "m", 3, "1", "2", outcome="missed", detail="x"),
              M.Mutant("daycare", "s", "agreement 10.10.2011", "m", 4, "2", "3", outcome="caught by both"),
              M.Mutant("daycare", "s", "agreement 10.10.2011", "m", 5, "2", "3", outcome="broken")]
        md = M.markdown(ms, 7)
        self.assertIn("2 changes, one at a time: 1 caught, 1 missed", md)
        self.assertIn("1 did not compile, not counted", md)
        self.assertIn("## missed (1)", md)


if __name__ == "__main__":
    unittest.main()
