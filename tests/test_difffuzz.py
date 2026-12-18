"""tools/difffuzz.py's own logic: how an answer is read, when a case
disagrees, and that every question's sources are well formed. The L4 is not
run here; `make fuzz` runs it."""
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
                self.assertTrue(all(s.members for s in q.sources), q.key)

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
                self.assertEqual(r.verdict(q), "disagree")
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
