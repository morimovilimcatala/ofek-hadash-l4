"""tools/graphs.py: one graph per collection, and the rules two of them share.

What the pairs show against data/graph-pairs.json is held by `make graphs`
in its own workflow (.github/workflows/graphs.yml), not here: this suite
runs before a deploy, and a pair to read must not hold the site. Here are
the data's shape, and that the check sees what it is for: a new difference,
one that changed or went away, and a rule that is gone.
"""
import copy
import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import graph_pairs  # noqa: E402
import graph_rules  # noqa: E402
import graphs  # noqa: E402

DATA = graphs.load()


class ThePairs(unittest.TestCase):
    def test_each_has_one_name(self):
        ids = [p["id"] for p in DATA["pairs"]]
        self.assertEqual(sorted(set(ids)), sorted(ids))

    def test_a_difference_has_a_verdict_and_says_why(self):
        """And a pair with no difference has neither: a verdict that outlived
        its difference is a record of something that is not there."""
        for p in DATA["pairs"]:
            with self.subTest(pair=p["id"]):
                self.assertEqual(bool(p["differs"]), p["verdict"] is not None)
                self.assertEqual(bool(p["verdict"]), bool(p["why"]))
                self.assertIn(p["verdict"], [None, *graphs.VERDICTS])

    def test_both_sides_speak_of_the_same_acts(self):
        for p in DATA["pairs"]:
            with self.subTest(pair=p["id"]):
                self.assertIn(p["clock"]["unit"], graph_pairs.CLOCKS)
                for s in ("a", "b"):
                    self.assertEqual(set(p[s]["acts"]), set(p["actor"]))
                    done = {p["actor"][act] for act, own in p[s]["acts"].items() if own}
                    self.assertLessEqual(done, set(p[s]["party"]))
                self.assertLessEqual(set(p["samples"]), set(p["actor"]))

    def test_the_file_is_as_the_tool_writes_it(self):
        before = graphs.DATA.read_text(encoding="utf-8")
        where, graphs.DATA = graphs.DATA, Path(self.enterContext(Scratch())) / "pairs.json"
        try:
            graphs.save(DATA)
            self.assertEqual(graphs.DATA.read_text(encoding="utf-8"), before)
        finally:
            graphs.DATA = where


class Scratch:
    def __enter__(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        return self.dir

    def __exit__(self, *exc):
        shutil.rmtree(self.dir)


CIRCULAR = """DECLARE `circular party` IS ONE OF
    `the owner`

DECLARE `circular act` IS ONE OF
    `send the notice` HAS `days named` IS A NUMBER
    `deduct the sum`

GIVEN `notice days` IS A NUMBER
GIVETH A DEONTIC `circular party` `circular act`
DECIDE `the circular's rule` `notice days` IS
    PARTY `the owner`
    MUST  `send the notice` n PROVIDED n AT LEAST `notice days`
    WITHIN 30
    HENCE (PARTY `the owner` MAY `deduct the sum`)
    LEST  BREACH BY `the owner`
"""
AGREEMENT = CIRCULAR
for circulars, agreements in (("circular", "agreement"), ("the owner", "the employer"),
                              ("send the notice", "give notice"), ("deduct the sum", "deduct it")):
    AGREEMENT = AGREEMENT.replace(circulars, agreements)


def pair() -> dict:
    def side(module, rule, party, notice, deduct):
        return {"module": module, "rule": rule, "party": {"employer": party}, "acts": {"give notice": notice, "deduct": deduct}}

    given = {"enough": {"a": "30", "b": "30"}, "too few days": {"a": "29", "b": "29"}}
    return {"id": "small", "topic": "Notice", "a": side("small-circular", "`the circular's rule` 30", "the owner", "send the notice", "deduct the sum"),
            "b": side("small-agreement", "`the agreement's rule` 30", "the employer", "give notice", "deduct it"),
            "actor": {"give notice": "employer", "deduct": "employer"}, "samples": {"give notice": given},
            "clock": {"unit": "day"}, "depth": 2, "verdict": None, "why": "", "differs": []}


@unittest.skipUnless(os.environ.get("L4") or shutil.which("l4"), "l4 is not installed")
class AMistakeIsSeen(unittest.TestCase):
    """Two small documents that say one thing, and then one of them changed."""

    def compare(self, agreement: str) -> dict:
        return graph_pairs.compare(pair(), {"small-circular": CIRCULAR, "small-agreement": agreement})

    def test_the_same_rule_twice_is_the_same_graph(self):
        r = self.compare(AGREEMENT)
        self.assertEqual(r["differs"], [])
        self.assertGreater(len(r["positions"]), 5)
        self.assertEqual({k for p in r["positions"] for k in p["kind"]}, {"open", "breached", "fulfilled"})

    def test_a_deadline_moved_by_a_day(self):
        r = self.compare(AGREEMENT.replace("WITHIN 30", "WITHIN 31"))
        self.assertEqual(r["differs"], [{"after": "the start", "a": "employer MUST give notice (by day 30)",
                                         "b": "employer MUST give notice (by day 31)"}])

    def test_an_obligation_made_a_permission(self):
        r = self.compare(AGREEMENT.replace("MAY", "MUST"))
        self.assertTrue(r["differs"])
        self.assertTrue(all("give notice" in d["after"] for d in r["differs"]), r["differs"])


class TheCheck(unittest.TestCase):
    KNOWN = {("small-circular", "`the circular's rule`"), ("small-agreement", "`the agreement's rule`")}
    D = [{"after": "the start", "a": "x", "b": "y"}]

    def what(self, recorded, verdict, now, known=None):
        p = {**pair(), "differs": recorded, "verdict": verdict}
        return graphs.problem(p, {"differs": now}, self.KNOWN if known is None else known)

    def test_what_is_recorded_passes(self):
        self.assertIsNone(self.what([], None, []))
        self.assertIsNone(self.what(self.D, "the texts differ", copy.deepcopy(self.D)))

    def test_what_is_new_fails(self):
        self.assertIn("no verdict", self.what([], None, self.D))
        self.assertIn("is gone", self.what(self.D, "the texts differ", []))
        self.assertIn("not the one recorded", self.what(self.D, "the texts differ", [{**self.D[0], "b": "z"}]))
        self.assertIn("no longer in small-agreement", self.what([], None, [], {("small-circular", "`the circular's rule`")}))

    def test_a_side_that_gives_no_answer_fails(self):
        self.assertIn("could not be explored", graphs.problem(pair(), {"error": "a type error", "differs": []}, self.KNOWN))


class TheRules(unittest.TestCase):
    def test_every_collection_has_rules_and_is_on_the_page(self):
        rules = graph_rules.collect()
        self.assertEqual(list(rules), list(graphs.TITLES))
        self.assertTrue(all(rules.values()))

    def test_a_rule_that_takes_inputs_is_given_some(self):
        none = [f"{r['file']}:{r['line']}" for rs in graph_rules.collect().values() for r in rs if not r["starts"]]
        self.assertEqual(none, [])


if __name__ == "__main__":
    unittest.main()
