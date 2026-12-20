"""Toolchain: the gate, the compiler pin, and — when build/l4 is present —
every file checked clean and its result not stale; the shared store.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import subprocess
import tempfile
import tomllib
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import akn      # noqa: E402
import l4src    # noqa: E402
import build_site as site_mod  # noqa: E402


class Toolchain(unittest.TestCase):
    def test_the_gate_refuses_a_compiler_warning_about_the_file(self):
        # the compiler's own `ok` stays true on a warning; the gate does not
        # (tools/l4run.py's verdict). An import's warning is its own file's.
        import l4run
        warn = {"severity": "warning", "file": "a.l4", "range": "1:1-1:2",
                "message": "AND and OR operators appear at the same indentation level"}
        held = {"kind": "assertion", "value": "TRUE"}
        self.assertTrue(l4run.verdict({"ok": True, "results": [held], "diagnostics": []}, "a.l4"))
        self.assertFalse(l4run.verdict({"ok": True, "results": [held], "diagnostics": [warn]}, "a.l4"))
        self.assertTrue(l4run.verdict({"ok": True, "results": [held], "diagnostics": [warn]}, "b.l4"))
        self.assertFalse(l4run.verdict({"ok": True, "results": [{"kind": "assertion", "value": "FALSE"}],
                                        "diagnostics": []}, "a.l4"))

    def test_a_file_too_big_for_one_run_is_run_in_batches(self):
        # MMS-922: the salary root's tests need ~16 GB in one run, the whole
        # of GitHub's runner; each batch of its directives runs alone. The
        # batches keep every line where it was and, together, hold each
        # directive exactly once.
        import l4run
        for rel, (size, gb) in l4run.BATCHED.items():
            with self.subTest(file=rel):
                path = ROOT / rel
                self.assertTrue(path.exists(), "names a file that does not exist")
                self.assertEqual(l4run.estimated_gb(path), gb)
                text = path.read_text(encoding="utf-8")
                count = sum(1 for line in text.split("\n") if l4run.DIRECTIVE.match(line))
                kept = []
                for first in range(1, count + 1, size):
                    batch = l4run.lean_text(text, lambda k: first <= k <= first + size - 1)
                    self.assertEqual(len(batch.split("\n")), len(text.split("\n")))
                    kept += [i for i, line in enumerate(batch.split("\n")) if l4run.DIRECTIVE.match(line)]
                every = [i for i, line in enumerate(text.split("\n")) if l4run.DIRECTIVE.match(line)]
                self.assertEqual(kept, every)
        self.assertEqual(l4run.lean_text("#ASSERT TRUE\n#EVAL 1"), "\n")

    def test_the_shelf_release_is_a_build_of_the_pin(self):
        # toolchain/fetch-l4.sh installs the release L4_SHELF names (MMS-558)
        pin = (ROOT / "toolchain/L4_COMMIT").read_text().strip()
        shelf = {}
        for line in (ROOT / "toolchain/L4_SHELF").read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                k, v = line.split()
                shelf[k] = v
        self.assertRegex(shelf.get("tag", ""), rf"^unstable-\d{{8}}-{pin[:7]}(-[A-Za-z0-9._-]+)?$")
        for platform in ("linux-x64", "darwin-arm64"):
            self.assertRegex(shelf.get(platform, ""), r"^[0-9a-f]{64}$", platform)

    def test_the_site_installs_the_pin_from_the_shelf(self):
        wf = (ROOT / ".github/workflows/site.yml").read_text(encoding="utf-8")
        self.assertIn("toolchain/fetch-l4.sh", wf)
        self.assertNotIn("build-l4.sh", wf)

    def test_the_pin_survives_the_shelf_losing_it(self):
        # MMS-918: the shelf's rename 404'd every run for a day. Every workflow
        # that installs l4 restores the archive by L4_SHELF's hash first, and
        # fetch-l4.sh tries this repository's copy (l4-mirror.yml) before the
        # shelf, holding each source to the pinned sha256
        for name in ("site", "fuzz", "hunt"):
            wf = (ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8")
            with self.subTest(workflow=name):
                self.assertIn("hashFiles('toolchain/L4_SHELF')", wf)
                self.assertLess(wf.index("path: ~/.cache/l4-shelf"), wf.index("run: toolchain/fetch-l4.sh"))
        fetch = (ROOT / "toolchain/fetch-l4.sh").read_text(encoding="utf-8")
        mirror = fetch.index("morimovilimcatala/ofek-hadash-l4/releases/download/l4-$tag/")
        self.assertLess(mirror, fetch.index("legalese/l4-ide-unstable-releases/releases/download/"))
        wf = (ROOT / ".github/workflows/l4-mirror.yml").read_text(encoding="utf-8")
        self.assertIn('release="l4-$tag"', wf)
        self.assertIn("toolchain/L4_SHELF", wf)

    def test_every_file_checks_and_every_assert_holds(self):
        import l4run
        for f in l4run.files():
            if l4run.is_a_root_or_its_tests(f) and not l4run.roots_checked():
                continue  # checked on demand: `make roots`
            out = l4run.outputs(f)
            with self.subTest(file=str(f.relative_to(ROOT))):
                self.assertTrue(out["run"].exists(), "not run")
                data = json.loads(out["run"].read_text(encoding="utf-8"))
                self.assertTrue(data.get("ok"), data.get("diagnostics"))
                stale = out["key"].read_text() != l4run.recorded_key(f, l4run.compiler_id(l4run.compiler()))
                self.assertFalse(stale, "build/l4 is stale for this file: run `make l4`")


class LeanImports(unittest.TestCase):
    """Each file is compiled against its imports with their directives
    blanked (tools/l4run.py's LEAN, MMS-812): `l4 run` never reports an
    import's directive, and each module's own run does."""

    def test_a_directive_its_lines_and_its_annotation_are_blanked_and_no_line_moves(self):
        import l4run
        src = ("IMPORT prelude\n"
               "@ref akn:x\n"
               "#ASSERT `f` 1\n"
               "  EQUALS\n"
               "\n"
               "    -- a comment inside\n"
               "    2\n"
               "-- after\n"
               "  #EVAL `g`\n"
               "DECIDE `h` IS 1\n"
               "#TRACE `f` 3\n")
        lean = l4run.lean_text(src)
        self.assertEqual(lean.split("\n"), [
            "IMPORT prelude", "", "", "", "",
            "    -- a comment inside", "", "-- after", "",
            "DECIDE `h` IS 1", "", ""])
        self.assertEqual(len(lean.split("\n")), len(src.split("\n")))
        self.assertEqual(l4run.lean_text("DECIDE `a` IS 1\n"), "DECIDE `a` IS 1\n")

    def test_a_module_checked_through_its_tests_file_carries_no_directive(self):
        """Its tests file's run evaluates its directives and reports none of
        them: a FALSE #ASSERT there exits 0 (checked at l4-ide 17d951a)."""
        import l4run
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "m.l4"
            m.write_text("IMPORT prelude\nDECIDE `a` IS 1\n#ASSERT `a` EQUALS 2\n", encoding="utf-8")
            found = l4run.unreported(m, l4run.ROOT / "l4/tests/x-tests.l4")
            self.assertEqual([x["range"] for x in found], ["3:1-3:1"])
            self.assertEqual(found[0]["severity"], "error")
            m.write_text("IMPORT prelude\nDECIDE `a` IS 1\n", encoding="utf-8")
            self.assertEqual(l4run.unreported(m, l4run.ROOT / "l4/tests/x-tests.l4"), [])
        for f in l4run.files():
            t = l4run.tested_through(f)
            if t:
                with self.subTest(module=str(f.relative_to(ROOT))):
                    self.assertEqual(l4run.unreported(f, t), [])

    def test_a_file_with_no_regulative_word_is_not_graphed(self):
        import l4run
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "f.l4"
            f.write_text("IMPORT prelude\nDECIDE `a` IS 1\n", encoding="utf-8")
            self.assertEqual(l4run.graph(f, None), ("", True))
            f.write_text("IMPORT prelude\nPARTY `x` MUST `y`\n", encoding="utf-8")
            called = []
            self.assertEqual(
                l4run.graph(f, lambda *a: called.append(a) or subprocess.CompletedProcess([], 0, "g", "")),
                ("g", True))
            self.assertEqual(called, [("state-graph",)])


class SharedStore(unittest.TestCase):
    """tools/l4run.py's store shared by every worktree (MMS-617): a run
    publishes its outputs under their key, whole, and another worktree's run
    copies them instead of compiling."""

    def test_an_entry_is_stored_whole_and_fetched(self):
        import l4run
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            saved = l4run.STORE
            l4run.STORE = d / "store"
            try:
                made = {p: d / "a" / f"x.{p}" for p in (*l4run.PARTS, "key")}
                made["run"].parent.mkdir()
                for p in l4run.PARTS:
                    made[p].write_text(f"<{p}>", encoding="utf-8")
                k = "ab" + "0" * 62
                self.assertFalse(l4run.fetch(made, k))
                l4run.publish(made, k)
                self.assertEqual(sorted(x.name for x in (d / "store" / "ab" / k).iterdir()),
                                 sorted(l4run.PARTS))
                self.assertEqual([x for x in (d / "store" / "ab").iterdir()
                                  if x.name.startswith(".tmp")], [])
                l4run.publish(made, k)      # a second publish leaves the entry as it is
                there = {p: d / "b" / f"x.{p}" for p in (*l4run.PARTS, "key")}
                self.assertTrue(l4run.fetch(there, k))
                for p in l4run.PARTS:
                    self.assertEqual(there[p].read_text(encoding="utf-8"), f"<{p}>")
                self.assertEqual(there["key"].read_text(), k)
                l4run.STORE = None          # L4_CACHE=off
                self.assertFalse(l4run.fetch(there, k))
            finally:
                l4run.STORE = saved


    def test_a_run_the_system_killed_is_neither_kept_nor_published(self):
        """A compiler run stopped by a signal (the out-of-memory killer, as
        on 2026-11-12, when four parallel agents and a bundle check shared
        the machine) says nothing about the file. It used to be recorded as
        an empty failure under the file's key and published to the store,
        so every later run in every worktree replayed it as an error."""
        import l4run
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "x.l4"
            src.write_text("IMPORT prelude\n", encoding="utf-8")
            outs = {p: d / "out" / f"x.{p}" for p in (*l4run.PARTS, "key")}
            # a run killed after printing part of its output still counts as
            # killed: its results are no verdict either
            killed = subprocess.CompletedProcess(
                [], -9, json.dumps({"ok": True, "results": [{"range": "x.l4:1:1"}],
                                    "diagnostics": []}), "")
            saved = l4run.STORE
            l4run.STORE = d / "store"
            try:
                with mock.patch.object(l4run, "outputs", return_value=outs), \
                     mock.patch.object(l4run, "key", return_value="cd" + "0" * 62), \
                     mock.patch.object(l4run, "rendered", return_value=False), \
                     mock.patch.object(l4run.subprocess, "run", return_value=killed):
                    _, ok, ran = l4run.run_one(src, "l4", "cid")
            finally:
                l4run.STORE = saved
            self.assertFalse(ok)
            self.assertTrue(ran)
            self.assertFalse(outs["key"].exists(), "a killed run is not kept")
            self.assertFalse((d / "store").exists(), "a killed run is not published")
            self.assertFalse(json.loads(outs["run"].read_text(encoding="utf-8"))["ok"])

    def run_with(self, answers: dict[str, subprocess.CompletedProcess]):
        """run_one on a scratch file, each `l4` step answering as `answers`
        says (by its first argument: run, render, state-graph)."""
        import l4run
        from unittest import mock
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        src = d / "x.l4"
        # a regulative word, or the state graph is not asked (`l4run.graph`)
        src.write_text("IMPORT prelude\n-- PARTY `p` MUST `act`\n", encoding="utf-8")
        outs = {p: d / "out" / f"x.{p}" for p in (*l4run.PARTS, "key")}
        saved = l4run.STORE
        l4run.STORE = d / "store"
        try:
            with mock.patch.object(l4run, "outputs", return_value=outs), \
                 mock.patch.object(l4run, "key", return_value="ef" + "0" * 62), \
                 mock.patch.object(l4run, "rendered", return_value=True), \
                 mock.patch.object(l4run.subprocess, "run",
                                   side_effect=lambda cmd, **_: answers[cmd[1]]):
                _, ok, ran = l4run.run_one(src, "l4", "cid")
        finally:
            l4run.STORE = saved
        return ok, ran, outs, d / "store"

    CHECKED = subprocess.CompletedProcess([], 0, json.dumps({"ok": True, "results": [],
                                                             "diagnostics": []}), "")
    RENDERED = subprocess.CompletedProcess([], 0, "<html>the rules</html>", "")
    GRAPHED = subprocess.CompletedProcess([], 0, "digraph {}", "")

    def test_a_failed_render_is_neither_kept_nor_published(self):
        """A render that failed or was killed wrote an empty page, and that
        page was stored and published like a good one, so the site showed
        no rendering until the store was cleared (MMS-795). The file's
        verdict stands; its outputs are made again on the next run."""
        for step, failed in (("render", subprocess.CompletedProcess([], -9, "", "")),
                             ("state-graph", subprocess.CompletedProcess([], 1, "", "out of memory"))):
            with self.subTest(step=step):
                answers = {"run": self.CHECKED, "render": self.RENDERED,
                           "state-graph": self.GRAPHED, step: failed}
                ok, ran, outs, store = self.run_with(answers)
                self.assertTrue(ok, "the run's verdict is not the render's")
                self.assertTrue(ran)
                self.assertFalse(outs["key"].exists(), "a failed render is not kept")
                self.assertFalse(store.exists(), "a failed render is not published")

    def test_a_file_with_no_obligations_is_kept_with_an_empty_graph(self):
        """`l4 state-graph` exits 1 with "No regulative rules found in
        module" for a file that declares no MUST, MAY or SHANT: that is an
        empty graph, not a failure."""
        none = subprocess.CompletedProcess([], 1, "", "No regulative rules found in module")
        ok, ran, outs, store = self.run_with({"run": self.CHECKED, "render": self.RENDERED,
                                              "state-graph": none})
        self.assertTrue(ok)
        self.assertTrue(outs["key"].exists())
        self.assertEqual(outs["graph"].read_text(encoding="utf-8"), "")
        self.assertEqual(outs["render"].read_text(encoding="utf-8"), "<html>the rules</html>")
        self.assertTrue((store / "ef" / ("ef" + "0" * 62)).is_dir())

    def test_the_reference_date_is_in_the_key(self):
        """Every run is made at FIXED_NOW, so a run made at another date is
        another run: left out of the key, a change of date replayed the
        old date's results (MMS-795)."""
        import l4run
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "x.l4"
            src.write_text("IMPORT prelude\n", encoding="utf-8")
            before = l4run.key(src, "cid")
            self.assertEqual(l4run.key(src, "cid"), before)
            with mock.patch.object(l4run, "FIXED_NOW", "2027-06-01T00:00:00Z"):
                self.assertNotEqual(l4run.key(src, "cid"), before)


class Workflows(unittest.TestCase):
    def test_no_input_is_spliced_into_a_script(self):
        """An expression in a step's `run:` is pasted into the script before
        the shell reads it, so a dispatch input or event text there is code.
        Such values reach a script through `env:` (MMS-795)."""
        risky = re.compile(r"\$\{\{[^}]*\b(inputs\.|github\.event\.|github\.head_ref)")
        for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
            run_indent = None
            for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
                indent = len(line) - len(line.lstrip())
                if run_indent is not None and line.strip() and indent <= run_indent:
                    run_indent = None
                m = re.match(r"^(\s*)(?:-\s+)?run:", line)
                if m:
                    run_indent = len(m.group(1))
                if run_indent is not None:
                    with self.subTest(workflow=wf.name, line=n):
                        self.assertIsNone(risky.search(line), line.strip())

if __name__ == "__main__":
    unittest.main()
