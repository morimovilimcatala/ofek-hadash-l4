"""tools/fuzz_gate.py: anything new fails, and the record is the gate's own.
The fuzzers are not run here; the fuzz workflow runs them."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fuzz_gate as G  # noqa: E402


class Gate(unittest.TestCase):
    def run_gate(self, found, known, *args):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "known.json"
            if known is not None:
                path.write_text(json.dumps({"known": known}))
            with mock.patch.object(G, "KNOWN", path), mock.patch.object(G, "ROOT", Path(d)), \
                    mock.patch.object(G, "findings", return_value=found):
                code = G.main(list(args))
            return code, (json.loads(path.read_text())["known"] if path.exists() else None)

    def test_nothing_new_passes(self):
        self.assertEqual(self.run_gate({"diff a b": "x"}, {"diff a b": "x"})[0], 0)

    def test_something_new_fails(self):
        self.assertEqual(self.run_gate({"diff a b": "x", "inv seniority q c 1": "y"}, {"diff a b": "x"})[0], 1)

    def test_something_gone_passes_and_write_drops_it(self):
        self.assertEqual(self.run_gate({}, {"diff a b": "x"})[0], 0)
        self.assertEqual(self.run_gate({}, {"diff a b": "x"}, "--write")[1], {})

    def test_a_partial_write_keeps_the_other_area(self):
        known = {"diff pay:x c": "salary", "diff notice c": "rights"}
        _, after = self.run_gate({"diff notice d": "new"}, known, "--only", "rights", "--write")
        self.assertEqual(after, {"diff pay:x c": "salary", "diff notice d": "new"})

    def test_areas(self):
        self.assertEqual(G._area("diff monthly-salary abc"), "salary")
        self.assertEqual(G._area("inv nonneg notice abc 1"), "rights")

        self.assertEqual(G._area("within daycare oz47 abc"), "rights")

    def test_what_waits_for_the_lawyer_is_neither_new_nor_recorded(self):
        found = {"waiting notice b": "MMS-1: x"}
        self.assertEqual(self.run_gate(dict(found), {}), (0, {}))
        self.assertEqual(self.run_gate(dict(found), {}, "--write")[1], {})
        self.assertEqual(self.run_gate({**found, "diff notice c": "y"}, {})[0], 1)
        self.assertEqual(G._area("waiting notice b"), "rights")

    def test_a_kind_leaves_the_case_out(self):
        self.assertEqual(G.kind("diff notice abc"), "diff notice")
        self.assertEqual(G.kind("within daycare oz47 abc"), "within daycare oz47")
        self.assertEqual(G.kind('inv roles helper:role:mentor abc [["x", 1]]'), "inv roles helper:role:mentor")

    def test_the_record_is_read_as_written(self):
        path = ROOT / "data" / "fuzz-known.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(list(data["known"]), sorted(data["known"]))


class Random(unittest.TestCase):
    """The night's draw: another seed each time, printed, held to the
    record's kinds of finding, and written nowhere."""

    def draw(self, found, known, *args):
        seen = []

        def findings(only, workers, seed, *n):
            seen.append((only, seed))
            return {k: v for k, v in found.items() if G._area(k) == only}

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "known.json"
            path.write_text(json.dumps({"known": known}))
            with mock.patch.object(G, "KNOWN", path), mock.patch.object(G, "findings", findings), \
                    contextlib.redirect_stdout(out):
                code = G.main(["--random", *args])
            self.assertEqual(json.loads(path.read_text())["known"], known)
        return code, out.getvalue(), seen

    def test_a_known_kind_on_other_facts_passes(self):
        self.assertEqual(self.draw({"diff notice other": "x"}, {"diff notice c": "x"})[0], 0)

    def test_a_new_kind_fails_and_says_how_to_draw_it_again(self):
        code, out, seen = self.draw({"diff daycare c": "x"}, {"diff notice c": "x"}, "--seed", "4711")
        self.assertEqual(code, 1)
        self.assertEqual(seen, [("rights", 4711), ("salary", 4711)])
        self.assertTrue(out.startswith("seed 4711; draw it again with: python3 tools/fuzz_gate.py --random --seed 4711"))
        self.assertEqual(out.count("--random --seed 4711"), 2)

    def test_what_waits_for_the_lawyer_passes_and_the_rest_of_its_question_does_not(self):
        code, out, _ = self.draw({"waiting notice b": "MMS-1: x"}, {})
        self.assertEqual(code, 0)
        self.assertIn("waiting: MMS-1: x", out)
        self.assertEqual(self.draw({"waiting notice b": "x", "diff notice c": "y"}, {})[0], 1)

    def test_two_nights_draw_two_seeds(self):
        self.assertNotEqual(self.draw({}, {})[2][0][1], self.draw({}, {})[2][0][1])

    def test_the_gates_seed_is_not_to_be_moved(self):
        for args in (["--seed", "8"], ["--random", "--write"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                G.main(args)


class Workflow(unittest.TestCase):
    def test_the_night_draws_at_random_and_no_push_does(self):
        flows = ROOT / ".github" / "workflows"
        night, push = (flows / "fuzz-nightly.yml").read_text(), (flows / "fuzz.yml").read_text()
        self.assertIn("schedule:", night)
        self.assertNotIn("push:", night)
        self.assertIn("make fuzz-nightly", night)
        self.assertNotIn("fuzz-nightly", push)
        self.assertNotIn("--random", push)
        make = (ROOT / "Makefile").read_text()
        self.assertIn("fuzz_gate.py --random $(if $(SEED),--seed $(SEED))", make)

    def test_every_push_runs_the_gate(self):
        text = (ROOT / ".github" / "workflows" / "fuzz.yml").read_text()
        self.assertIn("branches: [main]", text)
        self.assertIn("make fuzz-gate", text)
        self.assertIn("ubuntu-26.04", text)


if __name__ == "__main__":
    unittest.main()
