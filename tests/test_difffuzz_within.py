"""tools/difffuzz_within.py's own logic: instruments of one type are set
against each other, a departure the law explains is pinned to its known
answer, and every entry names an instrument that exists. The L4 is not run
here; `make fuzz-gate` runs it."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import difffuzz as D  # noqa: E402
import difffuzz_expected as E  # noqa: E402
import difffuzz_questions as Q  # noqa: E402
import difffuzz_within as W  # noqa: E402


class Entries(unittest.TestCase):
    def test_every_entry_names_an_instrument_beside_others_of_its_type(self):
        qs = {q.key: q for q in Q.all_questions()}
        self.assertTrue(W.entries())
        for e in W.entries():
            with self.subTest(question=e.question, source=e.source):
                q = qs[e.question]
                side = next(s for s in q.sources if e.source in {m.key for m in s.members})
                self.assertGreater(len(side.members), 1)
                self.assertIn(e.kind, W.KINDS)
                self.assertTrue(e.reason and e.cites)
                fields = {f.name for f in q.fields}
                self.assertLessEqual(set(E.names(e.answer)) | set(e.when), fields)
                E.evaluate(e.answer, E.facts(q.simplest()))

    def test_no_type_is_all_departures(self):
        """Somebody has to give the type's common answer."""
        for q in Q.all_questions():
            for s in q.sources:
                if len(s.members) > 1:
                    listed = {e.source for e in W.entries() if e.question == q.key and not e.when}
                    self.assertTrue({m.key for m in s.members} - listed, (q.key, s.key))


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.q = next(q for q in Q.all_questions() if q.key == "recuperation-days")
        self.side = next(s for s in self.q.sources if s.key == "circular")
        self.keys = [m.key for m in self.side.members]

    def verdicts(self, table=(), q=None, case=None, **answers):
        q = q or self.q
        vs = W.verdicts(q, case or q.simplest(), {k: D.Answer(v) for k, v in answers.items()}, tuple(table))
        return {v.member.key: v.verdict for v in vs}

    def entry(self, **over):
        return W.Departure(**{"question": self.q.key, "source": self.keys[1], "kind": "replaced", "answer": "8",
                              "reason": "r", "cites": ("c",), **over})

    def test_an_older_instrument_behind_the_latest_is_seen(self):
        got = self.verdicts(**{k: "7" for k in self.keys} | {self.keys[-1]: "8"})
        self.assertEqual(got.pop(self.keys[-1]), "differs")
        self.assertEqual(set(got.values()), {"agrees"})

    def test_a_silent_instrument_has_no_verdict(self):
        got = self.verdicts(**{k: "7" for k in self.keys} | {self.keys[0]: "NOTHING"})
        self.assertNotIn(self.keys[0], got)
        self.assertEqual(set(got.values()), {"agrees"})

    def test_a_listed_departure_is_held_to_its_known_answer(self):
        same = {k: "7" for k in self.keys}
        self.assertEqual(self.verdicts([self.entry()], **same | {self.keys[1]: "8"})[self.keys[1]], "departs")
        self.assertEqual(self.verdicts([self.entry()], **same | {self.keys[1]: "9"})[self.keys[1]], "drifts")
        # and an entry limited to other facts does not cover this case
        far = self.entry(when={"year of seniority": [30, 31]})
        self.assertEqual(self.verdicts([far], **same | {self.keys[1]: "8"})[self.keys[1]], "differs")

    def test_a_departing_instrument_is_never_the_common_answer(self):
        first = self.entry(source=self.keys[0])
        got = self.verdicts([first], **{k: "7" for k in self.keys} | {self.keys[0]: "8"})
        self.assertEqual(got.pop(self.keys[0]), "departs")
        self.assertEqual(set(got.values()), {"agrees"})

    def test_types_are_not_mixed(self):
        """An agreement and a circular that differ are the diff fuzz's."""
        others = {m.key: "9" for s in self.q.sources if s is not self.side for m in s.members}
        got = self.verdicts(**others, **{k: "7" for k in self.keys})
        self.assertEqual(set(got.values()), {"agrees"})

    def test_an_error_is_bad(self):
        vs = W.verdicts(self.q, self.q.simplest(), {self.keys[0]: D.Answer(None, "boom")}, ())
        self.assertEqual([(v.verdict, v.bad) for v in vs], [("error", True)])


class Same(unittest.TestCase):
    def test_a_fraction_l4_prints_as_a_double(self):
        F = E.Fraction
        self.assertTrue(E.same(F("4.333333333333333"), F(26, 6)))
        self.assertFalse(E.same(F("4.33"), F(26, 6)))
        self.assertFalse(E.same(F("5.2000000000000001"), F(26, 5)))  # a finite decimal is exact


if __name__ == "__main__":
    unittest.main()
