"""tools/fuzz_gate.py: anything new fails, and the record is the gate's own.
The fuzzers are not run here; the fuzz workflow runs them."""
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

    def test_the_record_is_read_as_written(self):
        path = ROOT / "data" / "fuzz-known.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(list(data["known"]), sorted(data["known"]))


class Workflow(unittest.TestCase):
    def test_every_push_runs_the_gate(self):
        text = (ROOT / ".github" / "workflows" / "fuzz.yml").read_text()
        self.assertIn("branches: [main]", text)
        self.assertIn("make fuzz-gate", text)
        self.assertIn("ubuntu-26.04", text)


if __name__ == "__main__":
    unittest.main()
