"""tools/difffuzz.py's own logic: how an answer is read, when a case
disagrees, and that every question's sources are well formed. The L4 is not
run here; `make fuzz` runs it."""
import random
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import difffuzz as D  # noqa: E402
import difffuzz_questions as Q  # noqa: E402


class Answers(unittest.TestCase):
    def test_values(self):
        self.assertEqual(D.Answer("JUST OF 500").key, 500)
        self.assertEqual(D.Answer("15/2").key, Fraction(15, 2))
        self.assertEqual(D.Answer("136.4").key, Fraction("136.4"))
        self.assertIs(D.Answer("TRUE").key, True)
        self.assertFalse(D.Answer("NOTHING").answered)
        self.assertFalse(D.Answer(None, "boom").answered)
        self.assertEqual(D.Answer("JUST OF 1234").show(), "1,234")

    def test_by_line(self):
        out = '{"ok":true,"results":[{"kind":"value","range":"x.l4:9:1-20","value":"JUST OF 3"}]}'
        self.assertEqual(D.by_line(out, "", ""), {"9": "JUST OF 3"})
        self.assertIn("__fatal__", D.by_line("not json", "boom", ""))


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.q = Q.recuperation_days

    def row(self, values):
        r = D.Row("#0", self.q.simplest())
        for s, v in zip(self.q.sources, values):
            r.answers[s.key] = D.Answer(v)
        return r

    def test_agree_and_disagree(self):
        n = len(self.q.sources)
        self.assertEqual(self.row(["7"] * n).verdict(self.q), "agree")
        bad = self.row(["7"] * (n - 1) + ["8"])
        self.assertEqual(bad.verdict(self.q), "disagree")
        self.assertIsNotNone(bad.disagreeing_pair(self.q))
        self.assertEqual(bad.majority(self.q), 7)

    def test_nothing_is_not_a_disagreement(self):
        n = len(self.q.sources)
        self.assertEqual(self.row(["7"] * (n - 1) + ["NOTHING"]).verdict(self.q), "agree")

    def test_pending(self):
        self.assertEqual(D.Row("#0", {}).verdict(self.q), "pending")

    def test_the_weighed_answer_is_never_counted(self):
        q = next(q for q in Q.salary_questions() if q.key.startswith("monthly"))
        r = D.Row("#0", {})
        for s in q.sources:
            r.answers[s.key] = D.Answer("9" if s.governs else "8")
        self.assertEqual(r.verdict(q), "agree")


class Questions(unittest.TestCase):
    def test_every_source_renders_on_a_drawn_case(self):
        rng = random.Random(1)
        for q in Q.all_questions():
            self.assertTrue(q.sources, q.key)
            keys = [s.key for s in q.sources]
            self.assertEqual(len(keys), len(set(keys)), q.key)
            for _ in range(5):
                case = q.draw(rng)
                for s in q.sources:
                    defs, expr = D.render(s, case, "t")
                    self.assertNotIn("@", expr, (q.key, s.key))
                    self.assertNotIn("\n", expr, (q.key, s.key))

    def test_modules_exist(self):
        modules = Path(__file__).resolve().parent.parent / "l4" / "modules"
        for q in Q.all_questions():
            for s in q.sources:
                for m in (s.module, *s.extra):
                    self.assertTrue((modules / f"{m}.l4").exists(), (q.key, m))

    def test_salary_cases_use_one_file(self):
        run = D.Run(3, 2, "salary")
        jobs = run.plan()
        self.assertEqual(len(jobs), 1)
        text, tags = jobs[0][0].text()
        self.assertEqual(len(tags), 2 * sum(len(q.sources) for q in run.shared))
        self.assertNotIn("{k}", text)


if __name__ == "__main__":
    unittest.main()
