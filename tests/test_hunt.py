"""What the analysis backends find, held exactly (tools/hunt.py, MMS-804).

`make hunt` runs `l4 lts`, `l4 explore`, `l4 verify`, `l4 prove`, `l4
coverage` and TLC over every file and writes build/hunt/summary.json. Each
count there is a ratchet: a new finding raises one and a fixed one lowers
it, and either is red until the number below moves in the same commit, with
the commit saying why. Two are held at zero outright: a trace whose
standing `l4 lts` and `l4 run` disagree on is a defect in one of them, and
an #ASSERT z3 refutes is a false claim in the file.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import hunt  # noqa: E402

# Read off `make hunt` on a four-core container (15 GB) at l4-ide 7c8a28c
# (main 1209ff7), at the default timeout (HUNT_TIMEOUT, 240 s a call; TLC's
# three times that), with TLC from tlaplus v1.7.4 and z3 4.13.3. Each key is a
# line of `python3 tools/hunt.py`'s output. Two are tool defects rather than
# findings, filed on MMS-803: the one `explore: deadlocks` is the takanon §3.5
# hearing, where `l4 explore` stops on an internal error; and the timeouts are
# calls that ran past the bound, whose counts drop out of the totals. A cached
# result is kept per file, so the record is stable until a file or the
# compiler changes; a change to a file many modules import re-hunts them all,
# and which of them runs past the bound can differ from the last time
# (MMS-807).
# Since l4-ide 2b3f583 (11 December 2026) `l4 coverage` takes about 2.2
# times as long on the largest files as at 17d951a, so more of them run past
# the bound and their decisions and buckets drop out of the coverage totals;
# the results of the calls that finish are unchanged.
HUNT_COUNTS: dict[str, int] = {
    "coverage: buckets proved impossible": 20019,
    "coverage: decisions": 4866,
    "coverage: files with a decision not covered": 399,
    "coverage: timeouts or errors": 7,
    "coverage: undecided": 0,
    "explore: breach unreachable": 243,
    "explore: contracts": 578,
    "explore: deadlocks": 1,
    "explore: explored completely": 70,
    "explore: fulfilment unreachable": 53,
    "explore: refused or stopped at a bound": 335,
    "explore: timeouts or errors": 0,
    "obligations: files": 296,
    "obligations: lts disagrees with run": 0,
    "obligations: timeouts or errors": 0,
    "obligations: traces": 728,
    "prove: obligations": 0,
    "prove: proved": 0,
    "prove: refuted": 0,
    "prove: timeouts or errors": 1,
    "prove: unknown": 0,
    "tla: contracts": 692,
    "tla: models": 643,
    "tla: models TLC did not finish": 0,
    "tla: models TLC finds an error in": 0,
    "tla: timeouts or errors": 8,
    "verify: dead-branch": 4,
    "verify: decisions analysed": 6874,
    "verify: files": 803,
    "verify: timeouts or errors": 0,
    "verify: unreachable-outcome": 40,
    "verify: unsat": 12,
    "verify: vacuous-guard": 20,
}

# The GitHub runner (.github/workflows/hunt.yml, two cores) at the same commit
# (run 49357707389) differs only in the lines below: it runs past the bound on
# more calls, and the totals those calls would add drop out (MMS-811).
HUNT_COUNTS_CI: dict[str, int] = {
    **HUNT_COUNTS,
    "coverage: buckets proved impossible": 14465,
    "coverage: decisions": 4464,
    "coverage: files with a decision not covered": 390,
    "coverage: timeouts or errors": 16,
    "explore: contracts": 573,
    "explore: refused or stopped at a bound": 330,
    "explore: timeouts or errors": 1,
    "tla: models": 628,
    "tla: timeouts or errors": 11,
    "verify: decisions analysed": 6871,
    "verify: timeouts or errors": 1,
}

def expected_counts() -> dict[str, int]:
    return HUNT_COUNTS_CI if os.environ.get("GITHUB_ACTIONS") == "true" else HUNT_COUNTS

def summary() -> dict:
    return json.loads(hunt.SUMMARY.read_text(encoding="utf-8"))


class TheHunt(unittest.TestCase):
    """Read off build/hunt/summary.json, which `make hunt` writes. The site's
    deploy does not run the hunt (.github/workflows/hunt.yml does), so
    without that file the class skips, and says so."""

    @classmethod
    def setUpClass(cls):
        if not hunt.SUMMARY.exists():
            raise unittest.SkipTest("no build/hunt/summary.json: run `make hunt`")

    def test_every_count_is_held_exactly(self):
        self.maxDiff = None
        self.assertEqual(summary()["counts"], expected_counts())

    def test_every_hunter_ran(self):
        self.assertEqual(summary()["hunters"], list(hunt.HUNTERS))

    def test_it_ran_with_the_compiler_make_l4_ran_with(self):
        import l4run
        self.assertEqual(summary()["compiler"], l4run.compiler_id(l4run.compiler()))

    def test_lts_and_run_agree_on_every_trace(self):
        self.assertEqual(summary()["counts"].get("obligations: lts disagrees with run", 0), 0)

    def test_z3_refutes_no_assertion(self):
        self.assertEqual(summary()["counts"].get("prove: refuted", 0), 0)


class TheReadings(unittest.TestCase):
    """The hunters' parsing of the compiler's output, without the compiler."""

    def test_a_run_residual_reads_as_a_standing(self):
        self.assertEqual(hunt.standing_of_run_value("FULFILLED"), "fulfilled")
        self.assertEqual(hunt.standing_of_run_value("BREACHED BY `a` BECAUSE \"x\""), "breached")
        self.assertEqual(hunt.standing_of_run_value("DEONTIC BREACHED:\n  BREACH\n  BY `a`"), "breached")
        self.assertEqual(hunt.standing_of_run_value("PARTY `a` MUST `b`"), "inProgress")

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
