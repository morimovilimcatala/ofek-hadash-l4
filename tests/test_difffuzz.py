"""tools/difffuzz.py's own logic: how an answer is read, when a case
disagrees, and that every question's sources are well formed. The L4 is not
run here; `make fuzz` runs it."""
import datetime
import json
import random
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import difffuzz as D  # noqa: E402
import difffuzz_questions as Q  # noqa: E402
import difffuzz_mcp as M  # noqa: E402
import difffuzz_bounds as B  # noqa: E402


import difffuzz_expected as E  # noqa: E402


class Answers(unittest.TestCase):
    def test_values(self):
        self.assertEqual(D.Answer("JUST OF 500").key, 500)
        self.assertEqual(D.Answer("15/2").key, Fraction(15, 2))
        self.assertEqual(D.Answer("136.4").key, Fraction("136.4"))
        self.assertIs(D.Answer("TRUE").key, True)
        self.assertFalse(D.Answer("NOTHING").answered)
        self.assertFalse(D.Answer(None, "boom").answered)
        self.assertEqual(D.Answer("JUST OF 1234").show(), "1,234")

    def test_report_cells_render(self):
        """No standing's cell is "[]…[/]": an agreeing or governing cell
        (style "") once was, and rich refused the whole report."""
        for style in set(D.STANDING_STYLE.values()):
            self.assertNotIn("[]", D.markup(style, "500"))
        self.assertEqual(D.markup("", "500"), "500")
        self.assertEqual(D.markup("dim", "500"), "[dim]500[/]")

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


class Precedence(unittest.TestCase):
    """The explorer reads each type against the one that governs, never
    the majority: an agreement outvoted by the takanon and a circular is
    still the answer the others are read against."""

    def setUp(self):
        self.q = next(q for q in Q.all_questions() if q.key == "recuperation-days")

    def row(self, **by_type):
        r = D.Row("b13", self.q.simplest())
        for s in self.q.sources:
            r.answers[s.key] = D.Answer(by_type.get(s.collection, "NOTHING"))
        return r

    def test_the_agreement_governs_when_outvoted(self):
        r = self.row(agreement="12", takanon="13", circular="13")
        self.assertEqual(r.reference(self.q)[1], "agreement")
        st = {s.collection: r.standing(self.q, s.key) for s in self.q.sources}
        self.assertEqual(st, {"agreement": "governs", "takanon": "yields", "circular": "above"})

    def test_a_circular_below_the_agreement_yields(self):
        r = self.row(agreement="13", takanon="13", circular="12")
        st = {s.collection: r.standing(self.q, s.key) for s in self.q.sources}
        self.assertEqual(st, {"agreement": "governs", "takanon": "agrees", "circular": "yields"})

    def test_without_an_agreement_the_takanon_yields_to_the_circular(self):
        r = self.row(takanon="13", circular="12")
        self.assertEqual(r.reference(self.q)[1], "circular")
        self.assertEqual(r.standing(self.q, "takanon"), "yields")

    def test_the_weighed_answer_is_the_reference_where_there_is_one(self):
        q = next(q for q in Q.salary_questions() if q.key.startswith("monthly"))
        r = D.Row("#0", {})
        for s in q.sources:
            r.answers[s.key] = D.Answer("9" if s.governs else "8")
        root = next(s.key for s in q.sources if s.governs)
        self.assertEqual(r.reference(q)[1], root)


class OneSidePerType(unittest.TestCase):
    """Instruments of one document type are never set against each other
    (the client, 2026-12-17): each type is one side."""

    def setUp(self):
        self.q = Q.by_type(Q.recuperation_days)

    def test_the_sides_are_the_types(self):
        self.assertEqual([s.key for s in self.q.sources], ["agreement", "takanon", "circular"])
        for q in Q.all_questions():
            if q.area != "salary":
                colls = [s.collection for s in q.sources]
                self.assertEqual(len(colls), len(set(colls)), q.key)
                # the root's weighed answer stands beside the types, not in one
                self.assertTrue(all(s.members or s.governs for s in q.sources), q.key)

    def test_the_later_circular_answers_for_its_type(self):
        circ = next(s for s in self.q.sources if s.key == "circular")
        dates = [Q.module_date(m.module) for m in circ.members]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_two_circulars_apart_are_not_a_disagreement(self):
        r = D.Row("#0", self.q.simplest())
        for s in self.q.asked():
            r.answers[s.key] = D.Answer("8" if s.key == "tashad7" else "7")
        D.by_type(self.q, r.answers, r.chosen)
        self.assertEqual(r.verdict(self.q), "agree")
        self.assertEqual(r.chosen["circular"], "circular tashpo/7")

    def test_a_silent_latest_gives_way_to_the_next(self):
        r = D.Row("#0", self.q.simplest())
        for s in self.q.asked():
            r.answers[s.key] = D.Answer("NOTHING" if s.key == "tashpo7" else "9" if s.collection == "circular" else "7")
        D.by_type(self.q, r.answers, r.chosen)
        self.assertEqual(r.verdict(self.q), "disagree")
        self.assertEqual(r.chosen["circular"], "circular tashpah/11")


class TheRootAlone(unittest.TestCase):
    """The root chooses among the types' answers, so where they agree and it
    gives another, the root is wrong (MMS-944)."""

    def verdict(self, **answers):
        q = next(q for q in Q.all_questions() if q.key == "severance")
        r = D.Row("#0", q.simplest())
        for k, v in answers.items():
            r.answers[k] = D.Answer(v)
        return r.verdict(q)

    def test_a_root_that_says_what_no_type_says(self):
        self.assertEqual(self.verdict(root="JUST OF 0", statute="0", takanon="0"), "agree")
        self.assertEqual(self.verdict(root="JUST OF 1", statute="0", takanon="0"), "disagree")
        self.assertEqual(self.verdict(root="JUST OF 1", statute="0", takanon="NOTHING"), "disagree")
        self.assertEqual(self.verdict(statute="0", takanon="0"), "agree")  # the root not asked yet


class FoldedBundle(unittest.TestCase):
    """For a teacher paid by the Ofek Hadash tables, the 3%, 2008 and 2011
    supplements are compared together (the client, 18.12.2026): one figure
    per side, the sum of its answers, and the three questions leave those
    cases to it."""

    def setUp(self):
        self.qs = {q.key: q for q in Q.all_questions()}
        self.b = self.qs["bundle:folded-supplements"]
        self.parts = [self.qs[k] for k in self.b.parts]

    def case(self, folded):
        return dict(self.b.simplest(), **{"paid by the Ofek Hadash tables": folded})

    def part_rows(self, case, answers):
        """answers: one {view: raw} per part, in the bundle's order."""
        rows = []
        for q, a in zip(self.parts, answers):
            r = D.Row("#0", case)
            r.answers = {s.key: D.Answer(a.get(s.key, "NOTHING")) for s in q.sources}
            rows.append(r)
        return rows

    def test_the_parts_are_the_three_supplements(self):
        self.assertEqual([q.title for q in self.parts], list(Q.FOLDED))
        self.assertTrue(all(q.shared and not q.derived for q in self.parts))
        self.assertFalse(self.b.shared or self.b.derived or self.b.asked())

    def test_each_side_is_the_sum_of_its_answers(self):
        rows = self.part_rows(self.case(True), [
            {"all": "0", "agr": "0", "tak": "300"},
            {"all": "0", "agr": "0", "tak": "1030/2"},
            {"all": "0", "agr": "0", "tak": "432", "cir": "0"}])
        got = D.bundle(self.b, rows)
        self.assertEqual(got["tak"].key, Fraction(300) + Fraction(515) + Fraction(432))
        self.assertEqual(got["agr"].key, 0)
        self.assertEqual(got["cir"].key, 0)  # it answers one part
        self.assertTrue(got["sta"].nothing)  # it answers none

    def test_a_part_not_yet_answered_leaves_the_side_pending(self):
        rows = self.part_rows(self.case(True), [{"tak": "1"}] * 3)
        del rows[1].answers["tak"]
        self.assertNotIn("tak", D.bundle(self.b, rows))
        rows[1].answers["tak"] = D.Answer(None, "boom")
        self.assertEqual(D.bundle(self.b, rows)["tak"].error, "boom")

    def test_who_compares_which_case(self):
        for q in self.parts:
            self.assertEqual(D.Row("#0", self.case(True)).verdict(q), "elsewhere")
            self.assertEqual(D.Row("#0", self.case(False)).verdict(q), "pending")
        self.assertEqual(D.Row("#0", self.case(False)).verdict(self.b), "elsewhere")
        self.assertEqual(D.Row("#0", self.case(True)).verdict(self.b), "pending")

    def test_a_run_adds_up_its_parts(self):
        run = D.Run(3, 2, "all")
        self.assertIn(self.b.key, [q.key for q in run.questions])
        self.assertNotIn(self.b.key, [q.key for q in run.shared])
        self.assertLessEqual({q.key for q in self.parts}, {q.key for q in run.shared})
        answers = {(k, s.key, cid): D.Answer("7" if s.key == "tak" else "0")
                   for k in self.b.parts for s in self.qs[k].sources for cid, _ in
                   [(r.cid, None) for r in run.rows[k]]}
        run.fill(answers)
        for r in run.rows[self.b.key]:
            self.assertEqual(r.answers["tak"].key, 21)
            self.assertEqual(r.answers["agr"].key, 0)

    def test_a_bundle_is_not_asked_of_a_deployment(self):
        target = M.McpTarget("http://127.0.0.1:1/mcp", "root", cache=Path(tempfile.mkdtemp()))
        run = D.Run(3, 2, "all", mcp=target)
        self.assertIn(self.b.key, [q.key for q in run.questions])
        self.assertNotIn(self.b.key, [q.key for q in run.shared])


class FakeMcp(BaseHTTPRequestHandler):
    """An L4 MCP server's two tools, answering the takanon alone with 5
    and every other view with 3 (an event-stream reply, as servers send)."""
    def log_message(self, *a):
        pass

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in msg:
            self.send_response(202)
            self.end_headers()
            return
        p = msg.get("params", {})
        if msg["method"] == "initialize":
            res = {"protocolVersion": p["protocolVersion"], "capabilities": {}}
        elif p.get("name") == "get_schema":
            res = {"content": [{"type": "text", "text": json.dumps(
                {"functions": [{"name": "pay item amount",
                                "parameters": {"properties": {"item": {}, "case": {}}}}]})}]}
        else:
            a = p["arguments"]["arguments"]
            v = 5 if a["case"]["the instruments asked"] == "the takanon alone" else 3
            res = {"content": [{"type": "text", "text": json.dumps({"result": {"value": v}})}]}
        out = ("data: " + json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}) + "\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "s1")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class McpMode(unittest.TestCase):
    def test_answers_read_like_l4_run(self):
        self.assertEqual(M.as_raw({"result": {"value": None}}), "NOTHING")
        self.assertEqual(M.as_raw({"result": {"value": 3.5}}), "JUST OF 3.5")
        self.assertEqual(M.as_raw({"Just": 7}), "JUST OF 7")
        self.assertEqual(M.as_raw(True), "TRUE")
        self.assertEqual(M.as_raw("JUST OF 2"), "JUST OF 2")

    def test_a_run_asks_the_server_the_pay_items(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeMcp)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with tempfile.TemporaryDirectory() as tmp:
            target = M.McpTarget(f"http://127.0.0.1:{srv.server_port}/mcp", "root", cache=Path(tmp))
            run = D.Run(3, 2, "all", mcp=target)
            self.assertTrue(run.questions)
            self.assertTrue(all(q.area == "salary" and not q.derived for q in run.questions))
            run.execute(run.plan())
            q = run.questions[0]
            for r in run.rows[q.key]:
                self.assertEqual(r.answers["tak"].key, 5)
                self.assertEqual(r.answers["agr"].key, 3)
                # a folded supplement of an Ofek-table teacher is its bundle's
                folded = r.case["paid by the Ofek Hadash tables"]
                self.assertEqual(r.verdict(q), "elsewhere" if folded else "disagree")
            b = next(q for q in run.questions if q.parts)
            for r in run.rows[b.key]:
                if r.case["paid by the Ofek Hadash tables"]:
                    self.assertEqual((r.answers["tak"].key, r.answers["agr"].key), (15, 9))
            self.assertEqual(target._params, ["item", "case"])


class Boundaries(unittest.TestCase):
    """Coverage's witnesses become cases on the thresholds, inside each fact's range."""

    REPORT = {"decisions": [{"buckets": [
        {"witnesses": [{"inputs": {"age": "49", "an existing teacher": "TRUE"}},
                       {"inputs": {"age": "50", "an existing teacher": "FALSE"}}]},
        {"witnesses": [{"inputs": {"age": "51", "weeks": "3"}},
                       {"inputs": {"age": "0", "name": "`x`"}}]}]}]}

    def test_values_on_the_thresholds_in_range(self):
        q = next(q for q in Q.all_questions() if q.key == "age-hours")
        self.assertEqual(B.values_for(q, [self.REPORT]), {"age": [49, 50, 51]})

    def test_a_case_per_value_and_flip(self):
        q = next(q for q in Q.all_questions() if q.key == "age-hours")
        cases = B.cases_for(q, {"age": [49, 50]})
        self.assertEqual([cid for cid, _ in cases], ["b0", "b1", "b2", "b3"])
        flips = {(c["age"], c["existing teacher"]) for _, c in cases}
        self.assertEqual(flips, {(49, True), (50, True), (49, False), (50, False)})

    def test_every_alias_names_a_fact(self):
        names = {f.name for q in Q.all_questions() for f in q.fields}
        self.assertLessEqual(set(B.ALIASES), names)

    def test_cached_report_is_read_back(self):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d)
            key = __import__("hashlib").sha256("s\0v\0m".encode()).hexdigest()[:24]
            (cache / f"coverage-{key}.json").write_text(json.dumps(self.REPORT))
            self.assertEqual(B.coverage("m", cache, cache, "s", "v"), self.REPORT)


class ExpectedList(unittest.TestCase):
    """data/difffuzz-expected.toml (MMS-912): each entry names a real
    question, two of its document types and facts it asks; a case is
    expected only when every pair that differs is named, each side answers
    its instrument's known formula, and the calculator chose the governing
    answer."""

    def setUp(self):
        self.qs = {q.key: q for q in Q.all_questions()}
        self.entries = E.load()

    def test_every_entry_is_well_formed(self):
        self.assertTrue(self.entries)
        for e in self.entries:
            q = self.qs.get(e.question)
            self.assertIsNotNone(q, e.question)
            colls = {s.collection for s in q.sources if not s.governs}
            self.assertEqual(len(e.between), 2, e)
            self.assertLessEqual(e.between, colls, e)
            self.assertIn(e.governs, E.GOVERNS, e)
            if e.governs in E.TYPES:
                self.assertIn(e.governs, e.between, e)
            # weighed: a formula for the root's answer, and only there
            self.assertEqual(e.weighed is not None, e.governs == "weighed", e)
            if e.governs == "weighed":
                self.assertTrue(any(s.governs for s in q.sources), e)
            # every side that does not govern is pinned to its known formula
            self.assertLessEqual(set(e.amounts), set(e.between), e)
            self.assertLessEqual(e.losers(), set(e.amounts), e)
            fields = {f.name: f for f in q.fields}
            known = set(fields)
            try:
                known |= {name for name, _, _ in Q.case_facts(q.simplest(), "root")}
            except KeyError:
                pass
            for formula in [*e.amounts.values(), *([e.weighed] if e.weighed else [])]:
                self.assertLessEqual(set(E.names(formula)), known, (e.question, formula))
                E.evaluate(formula, E.facts(q.simplest()))  # it parses and runs
            for name, spec in e.when.items():
                self.assertIn(name, fields, (e.question, name))
                choices = getattr(fields[name], "choices", ())
                if choices:
                    self.assertLessEqual(set(spec), set(choices), (e.question, name))
            self.assertTrue(e.reason and e.cites, e)

    def row(self, key, facts, **answers):
        """A row of question `key`: its simplest case with `facts`, and each
        side's answer by side key ("NOTHING" where none is given)."""
        q = self.qs[key]
        kinds = {f.name: f.kind for f in q.fields}
        case = dict(q.simplest())
        for k, v in facts.items():
            kind = kinds[k]
            case[k] = (v == "True" if kind == "bool" else int(v) if kind == "int"
                       else float(v) if kind == "num" else datetime.date.fromisoformat(v) if kind == "date"
                       else v) if isinstance(v, str) else v
        r = D.Row("#0", case)
        for s in q.sources:
            r.answers[s.key] = D.Answer(answers.get(s.key, "NOTHING"))
        return q, r

    @staticmethod
    def name(e):
        return e.question, tuple(sorted(e.between)), e.governs, str(sorted(e.when.items()))

    def seed7(self):
        rows = json.loads((Path(__file__).resolve().parent / "difffuzz_seed7_expected.json").read_text())
        return rows["rows"]

    def seed7_row(self, key, cid, **changed):
        r = next(r for r in self.seed7() if r["question"] == key and r["case"] == cid)
        return self.row(key, r["facts"], **dict(r["answers"], **changed))

    def test_what_seed_7_found_stays_expected(self):
        rows = self.seed7()
        self.assertEqual(len(rows), 64)
        used = set()
        for r in rows:
            q, row = self.row(r["question"], r["facts"], **r["answers"])
            with self.subTest(question=r["question"], case=r["case"]):
                self.assertEqual(row.verdict(q), "expected", row.why_not_expected(q))
                used |= {self.name(e) for e in row.expected(q)}
        # every entry is exercised by a case the L4 really answered
        self.assertEqual(used, {self.name(e) for e in self.entries})

    # The two regressions of the review of 18.12.2026: a label must not hide
    # a wrong weighed answer, nor a losing side that left its formula.

    def test_a_wrong_weighed_answer_is_not_expected(self):
        key = "bundle:folded-supplements"
        q, row = self.seed7_row(key, "#0", all="999")
        self.assertEqual(row.verdict(q), "disagree")
        self.assertTrue(any("weighed" in why for why in row.why_not_expected(q)), row.why_not_expected(q))

    def test_a_losing_side_off_its_formula_is_not_expected(self):
        key = "pay:junior-division-head's-allow"
        q, row = self.seed7_row(key, "#10", cir="1")
        self.assertEqual(row.verdict(q), "disagree")
        self.assertTrue(any("circular" in why for why in row.why_not_expected(q)), row.why_not_expected(q))

    def test_the_two_checks_are_separate(self):
        """A source difference as known is not a right choice by the
        calculator, and the other way round."""
        key = "bundle:folded-supplements"
        _, r0 = self.seed7_row(key, "#0")
        q = self.qs[key]
        case, (by_type, weighed) = r0.case, r0._typed(q)
        e = next(e for e in self.entries if e.question == key and e.governs == "weighed")
        self.assertIsNone(e.source_problem(case, by_type))
        self.assertIsNone(e.calculator_problem(case, by_type, weighed))
        self.assertIsNone(e.source_problem(case, by_type))  # unchanged by the root's answer
        self.assertIsNotNone(e.calculator_problem(case, by_type, Fraction(999)))
        self.assertIsNotNone(e.source_problem(case, dict(by_type, takanon=Fraction(1))))
        self.assertIsNone(e.calculator_problem(case, dict(by_type, takanon=Fraction(1)), weighed))
        self.assertIsNotNone(e.calculator_problem(case, by_type, None))

    def test_the_folded_total_off_its_formula_is_not_expected(self):
        """The bundle still checks the amounts: a takanon total that left
        its 12.32%, or agreements paying beside the table, is a disagreement."""
        key = "bundle:folded-supplements"
        cid = next(r["case"] for r in self.seed7() if r["question"] == key)
        q, row = self.seed7_row(key, cid)
        self.assertEqual(row.verdict(q), "expected")
        for changed in ({"tak": "1"}, {"agr": "1", "all": "1"}, {"all": "1"}):
            q, row = self.seed7_row(key, cid, **changed)
            with self.subTest(changed=changed):
                self.assertEqual(row.verdict(q), "disagree")
                self.assertTrue(row.why_not_expected(q))

    def test_a_state_teachers_2011_supplement_is_held_to_its_rates(self):
        """The entry for a State employee off the reform pins both sides: the
        rate of another date, a wrong takanon amount or another employer is
        still a disagreement."""
        key, cid = "pay:2011-public-sector-supplemen", "seed 568208 #3"
        old = "411.796025"  # 5.75%, the rate before January 2015
        for changed in ({"agr": old, "all": old}, {"tak": "1"}, {"all": "286.069536"}):
            q, row = self.seed7_row(key, cid, **changed)
            with self.subTest(changed=changed):
                self.assertEqual(row.verdict(q), "disagree")
        for facts in ({"employer": "employed by another owning body"},
                      {"the salary month": datetime.date(2014, 12, 1)}):
            q, row = self.seed7_row(key, cid)
            row.case.update(facts)
            with self.subTest(facts=facts):
                self.assertEqual(row.verdict(q), "disagree")

    def test_a_state_teachers_2008_supplement_is_held_to_its_values(self):
        """The entry for a State employee off the reform pins both sides:
        today's values in place of December 2007's, a wrong takanon amount or
        another employer is still a disagreement."""
        key, cid = "pay:2008-public-sector-supplemen", "seed 972490"
        for changed in ({"agr": "694.0405", "all": "694.0405"}, {"tak": "1"}, {"all": "694.0405"}):
            q, row = self.seed7_row(key, cid, **changed)
            with self.subTest(changed=changed):
                self.assertNotEqual(row.verdict(q), "expected")
        q, row = self.seed7_row(key, cid)
        row.case["employer"] = "employed by a local authority"
        self.assertEqual(row.verdict(q), "disagree")

    def test_an_override_needs_the_governing_side_to_win(self):
        key = "pay:junior-division-head's-allow"
        q, row = self.seed7_row(key, "#10", all="1100")
        self.assertEqual(row.verdict(q), "disagree")

    def test_the_junior_head_entry_is_scoped_to_its_circular(self):
        """The owners' circulars from תשפ"ד speak for a Ma'ayan school or an
        unofficial special-education school of an owning body, of a teacher
        on Ofek Hadash terms; elsewhere no circular does."""
        key = "pay:junior-division-head's-allow"
        for facts in ({"the kind of school": "another school"},
                      {"paid by the Ofek Hadash tables": False},
                      {"employer": "employed by the State"},
                      {"the salary month": "2023-01-01"}):
            q, row = self.seed7_row(key, "#10")
            moved = self.row(key, facts)[1].case
            row.case.update({k: moved[k] for k in facts})
            with self.subTest(facts=facts):
                self.assertIsNone(row.expected(q))

    def test_outside_its_facts_an_entry_explains_nothing(self):
        q, row = self.seed7_row("pay:2008-public-sector-supplemen", "#7")
        self.assertEqual(row.verdict(q), "expected")
        row.case["represented by the secondary teachers' organisation"] = False
        row.case["employer"] = "employed by the State"
        self.assertEqual(row.verdict(q), "disagree")

    def test_one_pair_left_over_keeps_the_disagreement(self):
        key = "notice"
        q, row = self.row(key, {"months of work": 12}, takanon="14", statute="31")
        self.assertEqual(row.verdict(q), "expected")
        q, row = self.row(key, {"months of work": 12}, takanon="14", statute="30")
        self.assertEqual(row.verdict(q), "disagree")
        self.assertTrue(row.why_not_expected(q))

    def waiting_row(self, year, **answers):
        """Recuperation days: every source of a type gives its type's answer."""
        q = self.qs["recuperation-days"]
        r = D.Row("#0", {"year of seniority": year})
        for s in q.asked():
            r.answers[s.key] = D.Answer(answers.get(s.collection, "NOTHING"))
        D.by_type(q, r.answers, r.chosen)
        return q, r

    def test_every_waiting_entry_is_well_formed(self):
        waiting = E.load(E.WAITING, "waiting")
        self.assertTrue(waiting)
        for e in waiting:
            q = self.qs[e.question]
            self.assertRegex(e.issue, r"^MMS-\d+$")
            self.assertLessEqual(e.between, {s.collection for s in q.sources if not s.governs}, e)
            self.assertEqual(set(e.amounts), set(e.between), e)  # both sides pinned: which stands is open
            self.assertTrue(e.when and e.reason and e.cites, e)
            for name, spec in e.when.items():
                self.assertIn(name, {f.name for f in q.fields})
            for formula in e.amounts.values():
                E.evaluate(formula, E.facts(q.simplest()))

    def test_a_waiting_difference_stays_a_disagreement(self):
        """The 25th year's recuperation days (MMS-486), as the L4 answers them."""
        q, r = self.waiting_row(25, agreement="JUST OF 12", takanon="13", circular="13")
        self.assertEqual(r.verdict(q), "disagree")
        self.assertEqual({e.issue for e in r.waits_on(q)}, {"MMS-486"})

    def test_nothing_wider_than_it_waits(self):
        for year, answers in ((24, dict(agreement="12", takanon="13", circular="13")),
                              (26, dict(agreement="12", takanon="13", circular="13")),
                              (25, dict(agreement="11", takanon="13", circular="13")),
                              (25, dict(agreement="12", takanon="13", circular="14")),
                              (25, dict(agreement="13", takanon="12", circular="13"))):
            q, r = self.waiting_row(year, **answers)
            with self.subTest(year=year, answers=answers):
                self.assertEqual(r.verdict(q), "disagree")
                self.assertIsNone(r.waits_on(q))
        by_type = {"agreement": Fraction(12), "takanon": Fraction(13)}
        case = {"year of seniority": 25}
        self.assertTrue(E.waits_on("recuperation-days", case, by_type))
        self.assertIsNone(E.waits_on("recuperation-days", case, by_type, Fraction(12)))  # the root weighs it

    def test_formulas(self):
        env = {"a": Fraction(3), "b": True, "m": datetime.date(2015, 1, 1)}
        self.assertEqual(E.evaluate("max(0.07 * {a}, 1) if {b} else 0", env), Fraction(1))
        self.assertEqual(E.evaluate("max(0.7 * {a}, 1)", env), Fraction(21, 10))
        self.assertEqual(E.evaluate("0.0635 if {m} >= date(\"2015-01-01\") else 0.0575", env), Fraction("0.0635"))
        with self.assertRaises(Exception):
            E.evaluate("__import__('os')", env)


class Questions(unittest.TestCase):
    def test_every_source_renders_on_a_drawn_case(self):
        rng = random.Random(1)
        for q in Q.all_questions():
            self.assertTrue(q.sources, q.key)
            keys = [s.key for s in q.sources]
            self.assertEqual(len(keys), len(set(keys)), q.key)
            for _ in range(5):
                case = q.draw(rng)
                for s in q.asked():
                    defs, expr = D.render(s, case, "t")
                    self.assertNotIn("@", expr, (q.key, s.key))
                    self.assertNotIn("\n", expr, (q.key, s.key))

    def test_modules_exist(self):
        modules = Path(__file__).resolve().parent.parent / "l4" / "modules"
        for q in Q.all_questions():
            for s in q.asked():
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


class Edges(unittest.TestCase):
    """A right's cases also take each fact to its edges, where a rule's
    line often sits and a random draw rarely lands."""

    def test_the_edges_of_a_range(self):
        q = next(q for q in Q.all_questions() if q.key == "daycare")
        pos = next(f for f in q.fields if f.name == "position fraction")
        self.assertIn(1.25, Q.edge_values(pos))  # just past a full position
        kids = next(f for f in q.fields if f.name == "children under five")
        self.assertEqual(Q.edge_values(kids), [0, 1, 3, 4])

    def test_edge_cases_are_new_and_in_range(self):
        q = next(q for q in Q.all_questions() if q.key == "child-malignant")
        drawn = [q.simplest()]
        edges = Q.edge_cases(q.fields, drawn)
        self.assertTrue(edges)
        self.assertNotIn(q.simplest(), edges)
        self.assertTrue(any(c["age of the child"] == 18 for c in edges))
        for c in edges:
            for f in q.fields:
                if f.lo is not None and f.kind in ("int", "num"):
                    self.assertTrue(f.lo <= c[f.name] <= f.hi)

    def test_a_run_adds_them_to_a_right_only(self):
        run = D.Run(1, 2, "rights", bounds=False)
        self.assertTrue(any(r.cid.startswith("e") for q in run.questions for r in run.rows[q.key]))
