"""tools/invfuzz.py's own logic: which cases a probe asks, when a check
holds, fails or is excepted, and that the plan names questions that exist.
The L4 is not run here; `make invfuzz` runs it."""
import random
import sys
import tempfile
import unittest
from datetime import date
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import difffuzz as D  # noqa: E402
import invfuzz as I  # noqa: E402


def answers(**by_label):
    """label -> {source key -> Answer} from label -> {source key -> raw}."""
    return {label: {k: D.Answer(v) for k, v in got.items()} for label, got in by_label.items()}


class Plan(unittest.TestCase):
    def test_every_planned_question_exists(self):
        qs = I.questions()
        for inv, qkey in I.salary_plan() + I.rights_plan():
            self.assertIn(qkey, qs, f"{inv.key} names {qkey}")

    def test_every_moved_fact_is_a_field(self):
        qs = I.questions()
        for qkey, facts in I.MONOTONE.items():
            if qkey not in qs:
                continue
            for name, _ in facts:
                I.field_of(qs[qkey], name)
        for qkey, (name, _, _) in I.PRORATA.items():
            I.field_of(qs[qkey], name)

    def test_a_run_plans_probes_without_asking(self):
        run = I.Run(seed=3, n=2, only="rights", bounds=False, exceptions=())
        self.assertTrue(run.probes)
        self.assertEqual({p.inv.key for p in run.probes} - {"seniority", "position", "nonneg"}, set())
        again = I.Run(seed=3, n=2, only="rights", bounds=False, exceptions=())
        self.assertEqual([(p.pid, p.base, p.param) for p in run.probes],
                         [(p.pid, p.base, p.param) for p in again.probes])

    def test_only_one_invariant(self):
        run = I.Run(seed=3, n=1, only="nonneg", bounds=False, exceptions=())
        self.assertEqual({p.inv.key for p in run.probes}, {"nonneg"})


class Asks(unittest.TestCase):
    def probe(self, inv, qkey, base, param):
        return I.Probe(inv, qkey, "#0", base, param)

    def test_seniority_steps_the_fact_and_stays_in_range(self):
        q = I.questions()["recuperation-days"]
        f = I.field_of(q, "year of seniority")
        case = dict(q.simplest(), **{"year of seniority": f.hi})
        asks = self.probe(I.SENIORITY, "recuperation-days", case, ("year of seniority", 2)).asks()
        less, more = asks["less"][1]["year of seniority"], asks["more"][1]["year of seniority"]
        self.assertEqual(more - less, 2)
        self.assertLessEqual(more, f.hi)

    def test_a_later_month_never_passes_the_last(self):
        q = I.questions()["monthly-salary"]
        case = dict(q.simplest(), **{"the salary month": date(2026, 9, 1)})
        asks = self.probe(I.LATER, "monthly-salary", case, 12).asks()
        self.assertEqual(asks["later"][1]["the salary month"], I.LAST_MONTH)
        self.assertEqual(asks["earlier"][1]["the salary month"], date(2025, 12, 1))
        self.assertIs(asks["earlier gov"][0], I.ALL_TITLES)
        # the month is read before the reduction of 2025-2026, a drop the law sets
        self.assertIs(asks["later"][0], I.UNREDUCED)
        self.assertIn("later table", asks)

    def test_the_sum_asks_the_parts_on_the_same_case(self):
        q = I.questions()["monthly-salary"]
        asks = self.probe(I.SUM, "monthly-salary", q.simplest(), None).asks()
        self.assertEqual(asks["total"][1], asks["parts"][1])
        self.assertIs(asks["parts"][0], I.PARTS)

    def test_the_month_by_position_turns_the_roles_off(self):
        q = I.questions()["monthly-salary"]
        case = dict(q.simplest(), **{"is a deputy": True})
        asks = self.probe(I.POSITION, "monthly-salary", case, 0.5).asks()
        self.assertFalse(asks["p"][1]["is a deputy"])
        self.assertEqual(asks["p'"][1]["position fraction"], 0.5)

    def test_a_role_alone_and_beside_every_other(self):
        run = I.Run(seed=3, n=6, only="roles", bounds=False, exceptions=())
        self.assertEqual({p.qkey for p in run.probes}, set(I.ROLE_OF))
        for p in run.probes:
            role, (alone, beside) = I.ROLE_OF[p.qkey], (c for _, c in p.asks().values())
            self.assertEqual(alone[role], beside[role])
            self.assertTrue(alone[role])
            self.assertFalse(any(alone[f] for f in I.ROLES_HELD if f != role))
            others = {f for f in I.ROLES_HELD if f not in (role, I.NOT_BESIDE.get(role))}
            self.assertEqual({f for f in I.ROLES_HELD if beside[f]} - {role}, others)

    def test_one_more_role_or_intern(self):
        q = I.ROLE_TOTAL
        for param, before, after in (((I.MENTOR, 5), 4, 5), ((I.GRADE, True), False, True)):
            asks = self.probe(I.MORE_ROLES, q.key, q.simplest(), param).asks()
            self.assertEqual((asks["fewer"][1][param[0]], asks["one more"][1][param[0]]), (before, after))

    def test_mentors_have_up_to_six_interns(self):
        interns = I.field_of(I.questions()["monthly-salary"], I.MENTOR)
        self.assertEqual({interns.draw(random.Random(n)) for n in range(200)}, set(range(7)))
        self.assertEqual(max(I.ROLES_HELD[I.MENTOR]), 6)

    def test_add_months(self):
        self.assertEqual(I.add_months(date(2025, 11, 1), 3), date(2026, 2, 1))
        self.assertEqual(I.add_months(date(2025, 1, 1), -1), date(2024, 12, 1))


class Views(unittest.TestCase):
    def test_the_whole_month_is_the_weighed_answer(self):
        q = I.questions()["monthly-salary"]
        for inv in I.INVARIANTS:
            keys = [s.key for s in I.Probe(inv, q.key, "#0", q.simplest(), None).sources()]
            self.assertEqual(keys, [s.key for s in q.sources if s.governs])


class TheMonthsTable(unittest.TestCase):
    def test_a_step_off_the_tables_is_not_the_laws(self):
        q = I.questions()["monthly-salary"]
        p = I.Probe(I.SENIORITY, q.key, "#0", q.simplest(), ("the grade in the tables", 5))
        self.assertIn("more table", p.asks())
        got = answers(less={"all": "13089.58"}, more={"all": "8667.54"},
                      **{"less table": {"all": "19536.68"}, "more table": {"all": "NOTHING"}})
        self.assertEqual(I.check(p, "all", got).verdict, "silent")
        got["more table"] = {"all": D.Answer("21000")}
        self.assertEqual(I.check(p, "all", got).verdict, "fails")


class Checks(unittest.TestCase):
    def test_seniority(self):
        p = I.Probe(I.SENIORITY, "recuperation-days", "#0", {}, ("year of seniority", 1))
        self.assertEqual(I.check(p, "s", answers(less={"s": "9"}, more={"s": "10"})).verdict, "holds")
        self.assertEqual(I.check(p, "s", answers(less={"s": "10"}, more={"s": "9"})).verdict, "fails")
        self.assertEqual(I.check(p, "s", answers(less={"s": "NOTHING"}, more={"s": "9"})).verdict, "silent")
        self.assertEqual(I.check(p, "s", answers(less={"s": "9"}, more={})).verdict, "pending")

    def test_a_fact_that_only_takes(self):
        p = I.Probe(I.SENIORITY, "child-illness", "#0", {}, ("age of the child", -1))
        self.assertEqual(I.check(p, "s", answers(less={"s": "8"}, more={"s": "6"})).verdict, "holds")
        self.assertEqual(I.check(p, "s", answers(less={"s": "6"}, more={"s": "8"})).verdict, "fails")

    def test_position_is_pro_rata_within_rounding(self):
        p = I.Probe(I.POSITION, "daycare", "#0", {"position fraction": 0.5}, 1)
        ok = answers(p={"s": "150"}, **{"p'": {"s": "300"}})
        self.assertEqual(I.check(p, "s", ok).verdict, "holds")
        capped = answers(p={"s": "150"}, **{"p'": {"s": "250"}})
        self.assertEqual(I.check(p, "s", capped).verdict, "fails")
        rounded = answers(p={"s": "150.004"}, **{"p'": {"s": "300"}})
        self.assertEqual(I.check(p, "s", rounded).verdict, "holds")

    def test_day_care_scales_only_up_to_a_full_post(self):
        # past a full post the full-post amount stands, and nothing more
        past = I.Probe(I.POSITION, "daycare", "#0", {"position fraction": 0.5}, 1.25)
        self.assertEqual(I.check(past, "s", answers(p={"s": "150"}, **{"p'": {"s": "300"}})).verdict, "holds")
        self.assertEqual(I.check(past, "s", answers(p={"s": "150"}, **{"p'": {"s": "375"}})).verdict, "fails")
        above = I.Probe(I.POSITION, "daycare", "#1", {"position fraction": 1.4}, 1.25)
        self.assertEqual(I.check(above, "s", answers(p={"s": "300"}, **{"p'": {"s": "300"}})).verdict, "holds")
        down = I.Probe(I.POSITION, "daycare", "#2", {"position fraction": 1.4}, 0.5)
        self.assertEqual(I.check(down, "s", answers(p={"s": "300"}, **{"p'": {"s": "150"}})).verdict, "holds")

    def test_sum(self):
        p = I.Probe(I.SUM, "monthly-salary", "#0", {}, None)
        self.assertEqual(I.check(p, "all", answers(total={"all": "100"}, parts={"all": "100"})).verdict, "holds")
        self.assertEqual(I.check(p, "all", answers(total={"all": "100"}, parts={"all": "99"})).verdict, "fails")

    def test_a_later_drop_fails_also_where_the_governing_instrument_changes(self):
        p = I.Probe(I.LATER, "monthly-salary", "#0", {}, 1)
        same = answers(earlier={"all": "100"}, later={"all": "90"},
                       **{"earlier gov": {"all": '["a"]'}, "later gov": {"all": '["a"]'}})
        moved = answers(earlier={"all": "100"}, later={"all": "90"},
                        **{"earlier gov": {"all": '["a"]'}, "later gov": {"all": '["b"]'}})
        rose = answers(earlier={"all": "90"}, later={"all": "100"},
                       **{"earlier gov": {"all": '["a"]'}, "later gov": {"all": '["a"]'}})
        self.assertEqual(I.check(p, "all", same).verdict, "fails")
        # a change of instrument excuses nothing: only an exception does,
        # and the failure names both instruments
        self.assertEqual(I.check(p, "all", moved).verdict, "fails")
        self.assertIn("as the governing instrument changes", I.check(p, "all", moved).detail)
        self.assertEqual(I.check(p, "all", rose).verdict, "holds")

    def test_nonneg(self):
        p = I.Probe(I.NONNEG, "notice", "#0", {}, None)
        self.assertEqual(I.check(p, "s", answers(case={"s": "-1"})).verdict, "fails")
        self.assertEqual(I.check(p, "s", answers(case={"s": "0"})).verdict, "holds")
        self.assertEqual(I.check(p, "s", answers(case={"s": "NOTHING"})).verdict, "silent")

    def test_a_role_beside_others(self):
        q = I.questions()[I.ROLE_QUESTIONS[I.MENTOR].key]
        p = I.Probe(I.ROLES, q.key, "#0", q.simplest(), ((I.COORDINATOR, True),))
        k = p.sources()[0].key
        for alone, beside, want in (("100", "100", "holds"), ("100", "0", "fails"), ("0", "100", "fails"),
                                    ("NOTHING", "NOTHING", "silent"), ("100", "NOTHING", "fails")):
            got = answers(alone={k: alone}, beside={k: beside})
            self.assertEqual(I.check(p, k, got).verdict, want, (alone, beside))

    def test_one_more_role_never_lowers_the_total(self):
        q = I.ROLE_TOTAL
        p = I.Probe(I.MORE_ROLES, q.key, "#0", q.simplest(), (I.MENTOR, 6))
        k = p.sources()[0].key
        for fewer, more, want in (("100", "100", "holds"), ("100", "150", "holds"), ("100", "99", "fails")):
            self.assertEqual(I.check(p, k, answers(fewer={k: fewer}, **{"one more": {k: more}})).verdict, want)

    def test_an_error_is_reported(self):
        p = I.Probe(I.NONNEG, "notice", "#0", {}, None)
        got = {"case": {"s": D.Answer(None, "type error")}}
        self.assertEqual(I.check(p, "s", got).verdict, "error")


class Exceptions(unittest.TestCase):
    def test_every_entry_is_well_formed(self):
        qs = I.questions()
        for e in I.load_exceptions():
            self.assertIn(e.invariant, I.INV)
            self.assertIn(e.question, qs)
            keys = {s.key for s in qs[e.question].sources} | {m.key for s in qs[e.question].sources
                                                               for m in s.members}
            self.assertTrue(e.sources <= keys, f"{e.question}: {set(e.sources) - keys}")
            self.assertTrue(e.reason and e.cites, f"{e.question} needs a reason and a provision")
            names = {f.name for f in qs[e.question].fields}
            self.assertTrue(set(e.when) <= names, f"{e.question}: {set(e.when) - names}")

    def fill(self, run, probe, by_label):
        """Every instrument of the probe's question answers by_label[label]."""
        for label, (q, case) in probe.asks().items():
            run.answers[(q.key, I.digest(case))] = {m.key: D.Answer(by_label[label]) for m in q.asked()}

    def test_an_exception_covers_a_step_into_its_range(self):
        # 400 past a full post fails even with day care's cap at a full post
        exc = I.Exception_("position", "daycare", frozenset(), "cap", when={"position fraction": [1.0001, 10]})
        run = I.Run(seed=1, n=1, only="daycare", bounds=False, exceptions=(exc,))
        p = I.Probe(I.POSITION, "daycare", "#x", {"children under five": 1, "position fraction": 0.5}, 1.25)
        self.fill(run, p, {"p": "150", "p'": "400"})
        self.assertEqual(run.checks(p)["law"].verdict, "excepted")
        inside = I.Probe(I.POSITION, "daycare", "#y", {"children under five": 1, "position fraction": 0.5}, 0.75)
        self.fill(run, inside, {"p": "150", "p'": "200"})
        self.assertEqual(run.checks(inside)["law"].verdict, "fails")

    def test_an_empty_file_excepts_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(I.load_exceptions(Path(d) / "none.toml"), ())


class OneAnswer(unittest.TestCase):
    """Only the law's answer is checked: the weighed answer for the
    salary, the answer precedence leaves standing for a right."""

    def test_one_source_a_probe(self):
        run = I.Run(seed=2, n=1, only="all", bounds=False, exceptions=())
        for p in run.probes:
            self.assertEqual(len(p.sources()), 1, (p.inv.key, p.qkey))

    def test_the_agreement_governs_a_right(self):
        run = I.Run(seed=2, n=1, only="recuperation-days", bounds=False, exceptions=())
        p = next(p for p in run.probes if p.inv is I.NONNEG)
        q, case = p.asks()["case"]
        run.answers[(q.key, I.digest(case))] = {
            m.key: D.Answer({"agreement": "12", "takanon": "13", "circular": "13"}[s.collection])
            for s in q.sources for m in s.members}
        self.assertEqual(run.got(p)["case"]["law"].key, 12)
        self.assertIn("agreement", run.governs(p))

    def test_pending_until_every_instrument_answers(self):
        run = I.Run(seed=2, n=1, only="recuperation-days", bounds=False, exceptions=())
        p = next(p for p in run.probes if p.inv is I.NONNEG)
        self.assertEqual(run.checks(p)["law"].verdict, "pending")


class Markdown(unittest.TestCase):
    def test_a_report_names_each_failure_with_its_provision(self):
        run = I.Run(seed=1, n=1, only="notice", bounds=False, exceptions=())
        p = next(p for p in run.probes if p.inv is I.NONNEG)
        q, case = p.asks()["case"]
        run.answers[(q.key, I.digest(case))] = {m.key: D.Answer("-3") for m in q.asked()}
        md = I.markdown(run)
        self.assertIn("never negative", md)
        self.assertIn("the law, from", md)
        self.assertIn("below 0", md)


if __name__ == "__main__":
    unittest.main()
