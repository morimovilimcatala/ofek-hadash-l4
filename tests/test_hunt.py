"""What the analysis backends find, held file by file (tools/hunt.py, MMS-804).

`make hunt` runs `l4 lts`, `l4 explore`, `l4 verify`, `l4 prove`, `l4
coverage` and TLC over every file and writes build/hunt/summary.json, with
what each file adds to the totals. data/hunt-record.json holds the same for
a whole run on a four-core container with the binary CI installs, and a run
on any machine must find what the record says, file by file and hunter by
hunter, wherever neither it nor the record ran past the bound (the client,
2026-12-20, MMS-807: the totals this used to hold drifted on the runner with
no finding moving, because which calls time out depends on the machine and
on how many files are re-hunted together). A new finding, a fixed one, a
file added or removed: each is red until the record moves in the same
commit (`make hunt`, then `python3 tools/hunt.py --record`), the commit
saying why. Two are held at zero outright: a trace whose standing `l4 lts`
and `l4 run` disagree on is a defect in one of them, and an #ASSERT z3
refutes is a false claim in the file.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import hunt  # noqa: E402


def summary() -> dict:
    return json.loads(hunt.SUMMARY.read_text(encoding="utf-8"))


def record() -> dict:
    return json.loads(hunt.RECORD.read_text(encoding="utf-8"))


class TheRecord(unittest.TestCase):
    """data/hunt-record.json itself, with no hunt run."""

    def test_it_names_every_file_hunted(self):
        import l4run
        hunted = {p.relative_to(ROOT).as_posix() for p in l4run.files() if hunt.hunted(p)}
        self.assertEqual(set(record()["files"]), hunted)

    def test_it_ran_every_hunter(self):
        self.assertEqual(record()["hunters"], list(hunt.HUNTERS))

    def test_it_holds_no_disagreement_and_no_refutation(self):
        for f, row in record()["files"].items():
            for h in ("obligations", "prove"):
                if isinstance(row.get(h), dict):
                    with self.subTest(file=f, hunter=h):
                        self.assertEqual(row[h].get("obligations: lts disagrees with run", 0), 0)
                        self.assertEqual(row[h].get("prove: refuted", 0), 0)


class TheHunt(unittest.TestCase):
    """Read off build/hunt/summary.json, which `make hunt` writes. The site's
    deploy does not run the hunt (.github/workflows/hunt.yml does), so
    without that file the class skips, and says so."""

    @classmethod
    def setUpClass(cls):
        if not hunt.SUMMARY.exists():
            raise unittest.SkipTest("no build/hunt/summary.json: run `make hunt`")

    def test_every_file_finds_what_the_record_says(self):
        self.maxDiff = None
        cmp = hunt.compare(summary()["per_file"], record()["files"])
        self.assertEqual((cmp["differ"], cmp["not in the record"], cmp["not in the run"]), ([], [], []),
                         "\n" + hunt.markdown(cmp))

    def test_every_hunter_ran(self):
        self.assertEqual(summary()["hunters"], list(hunt.HUNTERS))

    def test_it_ran_with_the_compiler_make_l4_ran_with(self):
        import l4run
        self.assertEqual(summary()["compiler"], l4run.compiler_id(l4run.compiler()))

    def test_it_ran_with_the_compiler_the_record_was_taken_with(self):
        self.assertEqual(summary()["compiler"], record()["compiler"])

    def test_lts_and_run_agree_on_every_trace(self):
        self.assertEqual(summary()["counts"].get("obligations: lts disagrees with run", 0), 0)

    def test_z3_refutes_no_assertion(self):
        self.assertEqual(summary()["counts"].get("prove: refuted", 0), 0)


class TheComparison(unittest.TestCase):
    """tools/hunt.py's per-file comparison, without the compiler."""

    def test_a_timeout_either_side_is_not_compared_and_anything_else_is(self):
        run = {"a": {"verify": {"verify: unsat": 1}, "coverage": "timeout"},
               "b": {"verify": "timeout"}, "c": {"prove": {}}}
        rec = {"a": {"verify": {"verify: unsat": 2}, "coverage": {"coverage: decisions": 4}},
               "b": {"verify": {}}, "d": {"prove": {}}}
        cmp = hunt.compare(run, rec)
        self.assertEqual([(d["file"], d["hunter"]) for d in cmp["differ"]], [("a", "verify")])
        self.assertEqual([(x["file"], x["hunter"], x["timed out"]) for x in cmp["skipped"]],
                         [("a", "coverage", "run"), ("b", "verify", "run")])
        self.assertEqual((cmp["not in the record"], cmp["not in the run"]), (["c"], ["d"]))

    def test_a_file_adds_its_share_of_the_totals(self):
        r = {"verify": {"applies": True, "analysed": 3, "findings": {"unsat": 1}},
             "prove": {"applies": False},
             "tla": {"applies": True, "contracts": 1, "models": [{"timeout": True, "error": False}]}}
        self.assertEqual(hunt.per_file(r), {
            "verify": {"verify: files": 1, "verify: decisions analysed": 3, "verify: unsat": 1},
            "prove": {}, "tla": "timeout"})


class TheReadings(unittest.TestCase):
    """The hunters' parsing of the compiler's output, without the compiler."""

    def test_a_run_residual_reads_as_a_standing(self):
        self.assertEqual(hunt.standing_of_run_value("FULFILLED"), "fulfilled")
        self.assertEqual(hunt.standing_of_run_value("BREACHED BY `a` BECAUSE \"x\""), "breached")
        self.assertEqual(hunt.standing_of_run_value("DEONTIC BREACHED:\n  BREACH\n  BY `a`"), "breached")
        self.assertEqual(hunt.standing_of_run_value("PARTY `a` MUST `b`"), "inProgress")

    def test_a_contract_that_reaches_a_breach_counts_as_breachable(self):
        """cd9a20f prints a breached state as "DEONTIC BREACHED: …"; reading
        only "BREACHED" left every settled contract unbreachable (MMS-919)."""
        from unittest import mock
        import json as _json
        states = [{"id": 0, "residual": "PARTY `a` MUST `b`", "terminal": False, "breached": False},
                  {"id": 1, "residual": "FULFILLED", "terminal": True, "breached": False},
                  {"id": 2, "residual": "DEONTIC BREACHED:\n  BREACH\n  BY `a`", "terminal": True,
                   "breached": True}]
        out = _json.dumps([{"contract": "c", "states": states,
                            "transitions": [{"from": 0, "to": 1}, {"from": 0, "to": 2}],
                            "coverage": {"complete": True, "frontierExhausted": True,
                                         "refused": [], "stops": []}}])
        with mock.patch.object(hunt, "has", return_value=True), \
                mock.patch.object(hunt, "run", return_value=(0, out, "")):
            row = hunt.hunt_explore(Path("x.l4"), "l4")["contracts"][0]
        self.assertTrue(row["settled"])
        self.assertTrue(row["fulfilment reachable"])
        self.assertTrue(row["breach reachable"])
        self.assertTrue(hunt.breached({"residual": "BREACHED BY `a`"}))
        self.assertTrue(hunt.breached({"breached": True, "residual": ""}))
        self.assertFalse(hunt.breached({"breached": False, "residual": "FULFILLED"}))

    def test_prove_and_coverage_summaries_parse(self):
        m = hunt.PROVE_RE.search("coverage: 13 #ASSERT: 13 decided by evaluation, not re-proved; "
                                 "2 obligations: 1 proved, 0 refuted, 1 unknown")
        self.assertEqual(m.groups(), ("2", "1", "0", "1"))
        m = hunt.COVERAGE_RE.search("Coverage: 6 decisions covered (6 cover points, 12 buckets); "
                                    "12 witnessed by 16 inputs, at most 8 per bucket; 0 proved impossible; "
                                    "nothing undecided; every decision at leaf level")
        self.assertEqual(m.group(1), "6")
        self.assertEqual(hunt.COVERAGE_RE.search("Coverage: 1 decision covered (2 cover points)").group(1), "1")
        self.assertIsNone(hunt.COVERAGE_RE.search("Coverage: NOTHING COVERED; nothing skipped").group(1))
        self.assertEqual(hunt.count_in(r"(\\d+) undecided", "0 proved impossible; nothing undecided"), 0)

    def test_a_rule_that_takes_inputs_is_not_modelled(self):
        import tempfile
        text = ("GIVETH A DEONTIC Party `act`\nDECIDE `free` IS\n    PARTY `a` MUST `b`\n\n"
                "GIVEN x IS A NUMBER\nGIVETH A DEONTIC Party `act`\nDECIDE `bound` x IS\n    PARTY `a` MUST `b`\n")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.l4"
            f.write_text(text, encoding="utf-8")
            self.assertEqual(hunt.input_free_contracts(f), ["free"])

    def test_each_tlc_unpacks_its_modules_in_its_own_directory(self):
        """TLC writes Naturals.tla into java.io.tmpdir before it parses it, so
        runs side by side on a shared /tmp read one another's half-written
        copy and report "Parsing or semantic analysis failed", which the
        record would count as a model TLC finds an error in (7 of 96 runs,
        sixteen at a time, on a four-core container; 0 of 96 with a directory
        each)."""
        from unittest import mock
        calls = []

        def fake_run(args, cwd, timeout=hunt.TIMEOUT):
            calls.append((args, cwd))
            if args[1] == "explore":
                d = Path(args[args.index("--emit") + 1])
                (d / "m_1.tla").write_text("", encoding="utf-8")
                (d / "m_1.cfg").write_text("", encoding="utf-8")
                return 0, "", ""
            return 0, "Model checking completed. No error has been found.", ""

        with mock.patch.object(hunt, "input_free_contracts", return_value=["c"]), \
                mock.patch.object(hunt, "tlc_available", return_value=True), \
                mock.patch.object(hunt, "run", fake_run):
            result = hunt.hunt_tla(Path("x.l4"), "l4")
        java = [(args, cwd) for args, cwd in calls if args[0] == "java"]
        self.assertEqual(len(java), 1)
        args, cwd = java[0]
        self.assertIn(f"-Djava.io.tmpdir={cwd}", args)
        self.assertFalse(result["models"][0]["error"])


if __name__ == "__main__":
    unittest.main()
