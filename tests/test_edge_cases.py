"""Edge cases are a kind of finding (the client, 2026-10-21, MMS-534: "it
should be a סוג"), and a finding's `trace` is how the L4 computes it
("Can we do Trace instead of ASSERT in edge cases?")."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_site  # noqa: E402
import edge_traces  # noqa: E402

FINDINGS = build_site.load_findings()


class EdgeCases(unittest.TestCase):
    def test_edge_case_is_a_kind_and_every_one_is_traced(self):
        self.assertIn("edge-case", build_site.KINDS)
        edges = [f for f in FINDINGS if f["kind"] == "edge-case"]
        self.assertTrue(edges)
        for f in edges:
            with self.subTest(finding=f["id"]):
                self.assertTrue(f.get("trace"), "an edge case shows how it is computed")

    def test_an_edge_case_is_a_finding_only_when_something_turns_on_it(self):
        # "only interesting מקרי קצה should appear in findings" (the client,
        # 2026-10-21): an edge case no outcome turns on, or one the text
        # answers on purpose, is an #ASSERT in its file, not a finding
        for f in FINDINGS:
            if f["kind"] == "edge-case":
                with self.subTest(finding=f["id"]):
                    self.assertNotEqual(f["severity"], "low")

    def test_a_trace_is_given_its_files_without_their_directives(self):
        """The evaluator runs every #ASSERT and #EVAL of the file and its
        imports before it reaches the trace, and nothing reads them here;
        blanked, four traces of ~20 minutes ran in ~6 (MMS-935). No line
        moves, so the appended #EVALTRACE results are still found by line."""
        f = next(f for f in FINDINGS if f.get("trace"))
        spec = edge_traces.spec_of({"id": f["id"], "l4": f["l4"], "trace": f["trace"]})
        text = (ROOT / f["l4"]).read_text(encoding="utf-8")
        self.assertEqual(spec["main"].count("\n"), text.count("\n"))
        for body in [spec["main"], *spec["files"].values()]:
            self.assertNotRegex(body, r"(?m)^\s*#(ASSERT|EVAL|EVALTRACE|TRACE|CHECK)\b")

    def test_a_trace_past_the_bound_fails_by_its_finding(self):
        from unittest import mock
        import subprocess
        with mock.patch.object(edge_traces.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("node", 1)):
            with self.assertRaisesRegex(RuntimeError, "F-x ran past"):
                edge_traces.run([{"id": "F-x"}])

    def test_every_trace_evaluates_and_shows_its_steps(self):
        traced = [f for f in FINDINGS if f.get("trace")]
        out = edge_traces.traces([{"id": f["id"], "l4": f["l4"], "trace": f["trace"]} for f in traced])
        if out is None:
            self.skipTest("node is not installed")
        for f in traced:
            with self.subTest(finding=f["id"]):
                got = out[f["id"]]
                self.assertEqual([t["expr"] for t in got], f["trace"])
                for t in got:
                    self.assertIsNotNone(t["value"], t["expr"])
                    self.assertIn("└", t["traceText"])


if __name__ == "__main__":
    unittest.main()
