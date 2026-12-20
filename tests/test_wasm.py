"""The L4 evaluator built to WebAssembly (tools/wasm.py), which the
findings' traces run (tools/edge_traces.py): the wasm is the pinned build
of the pinned commit and patch, its memory is read through unsigned
pointers, and one instance shares and reuses the modules its runs import."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import wasm         # noqa: E402

WASM = ROOT / "tools/assets/l4wasm"


class Artefact(unittest.TestCase):
    def test_the_wasm_is_the_pinned_commit_and_patch(self):
        build = tomllib.loads((WASM / "BUILD.toml").read_text(encoding="utf-8"))
        self.assertEqual(build["l4_commit"], (ROOT / "toolchain/L4_WASM_COMMIT").read_text().strip())
        patch = ROOT / build["patch"]
        self.assertEqual(build["patch_sha256"], hashlib.sha256(patch.read_bytes()).hexdigest(),
                         "the patch changed: rebuild with toolchain/build-wasm.sh")
        # the glue is committed; the wasm is the pinned release's (MMS-776)
        files = {"l4.mjs": WASM / "l4.mjs", "l4.wasm": wasm.fetch()}
        self.assertEqual(set(build["files"]), set(files))
        for name, digest in build["files"].items():
            self.assertEqual(hashlib.sha256(files[name].read_bytes()).hexdigest(), digest, name)

    def test_the_release_is_a_build_of_the_pins(self):
        # toolchain/fetch-wasm.sh downloads the release L4_WASM_RELEASE names
        # and refuses any bytes but its sha256 (MMS-776)
        pins = dict(line.split() for line in (ROOT / "toolchain/L4_WASM_RELEASE").read_text().splitlines()
                    if line.strip() and not line.startswith("#"))
        build = tomllib.loads((WASM / "BUILD.toml").read_text(encoding="utf-8"))
        commit = (ROOT / "toolchain/L4_WASM_COMMIT").read_text().strip()
        self.assertEqual(pins["tag"], f"l4wasm-{commit[:7]}-{build['patch_sha256'][:7]}")
        self.assertEqual(pins["sha256"], build["files"]["l4.wasm"])
        for wf in ("site.yml", "wasm-release.yml"):
            self.assertIn("ubuntu-24.04", (ROOT / ".github/workflows" / wf).read_text(encoding="utf-8"))
        self.assertIn("toolchain/fetch-wasm.sh", (ROOT / ".github/workflows/site.yml").read_text(encoding="utf-8"))


class UnsignedPointers(unittest.TestCase):
    """A wasm i32 address reaches JavaScript SIGNED, so one at or above 2 GiB
    is a negative offset and the view over memory throws RangeError (MMS-761).
    Every address or length that indexes `memory.buffer` — in GHC's string
    glue, rewritten by toolchain/unsigned-glue.mjs until GHC #28132 lands,
    and in our own WASI shim — is read as unsigned, `>>> 0`."""
    FILES = (WASM / "l4.mjs", ROOT / "tools/assets/calc-core.mjs")
    # a typed array over the memory, with or without an offset and a length
    VIEW = re.compile(r"new (?:Uint8Array|DataView)\(\s*[\w.]*memory\.buffer\s*((?:,[^,()]+)*)\)")
    # a read or write through a DataView over the memory, or a copy into it
    ACCESS = re.compile(r"\b(?:view\(\)\.(?:get|set)\w+|mem\.set)\(([^()]*)\)")

    @staticmethod
    def unsigned(arg: str) -> bool:
        return arg.strip().endswith(">>> 0")

    def test_every_view_over_memory_reads_its_pointers_as_unsigned(self):
        views = 0
        for f in self.FILES:
            for m in self.VIEW.finditer(f.read_text(encoding="utf-8")):
                views += 1
                args = [a for a in m.group(1).split(",") if a.strip()]
                with self.subTest(file=f.name, view=m.group(0)):
                    self.assertTrue(all(map(self.unsigned, args)), m.group(0))
        self.assertGreaterEqual(views, 4)   # the glue's two helpers, the shim's views

    def test_every_access_through_the_shim_reads_its_address_as_unsigned(self):
        text = (ROOT / "tools/assets/calc-core.mjs").read_text(encoding="utf-8")
        found = list(self.ACCESS.finditer(text))
        self.assertTrue(found)
        for m in found:
            args = m.group(1).split(",")
            # DataView: the address is the first argument; mem.set(src, offset): the second
            addr = args[1] if m.group(0).startswith("mem.set") else args[0]
            with self.subTest(call=m.group(0)):
                self.assertTrue(self.unsigned(addr), m.group(0))


def wasm_runs(runs: list[dict]) -> list[dict]:
    """Each run's answer from one instance of the pinned release's l4.wasm."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
        p = subprocess.run(["node", str(ROOT / "tests/wasm_eval.mjs"), f"{d}/runs.json"],
                           capture_output=True, text=True, timeout=300)
    if p.returncode:
        raise AssertionError(p.stderr)
    return [json.loads(l)["answer"] for l in p.stdout.splitlines()]


V = "DECLARE `box` HAS\n    `contents` IS A NUMBER\n"
A = "IMPORT v\n\nGIVETH A `box`\nDECIDE `a box of one` IS\n    `box` WITH `contents` IS 1\n"
B = "IMPORT v\n\nGIVEN x IS A `box`\nGIVETH A NUMBER\nDECIDE `what is in` x IS\n    x's `contents`{}\n"
MAIN = "IMPORT a\nIMPORT b\n\n#EVAL{} `what is in` `a box of one`\n"


@unittest.skipUnless(shutil.which("node"), "needs Node")
class SharedImport(unittest.TestCase):
    """MMS-535: a module two importers share (v, under a and b) loads in the
    wasm, as every instrument shares the vocabulary under the root; and the
    imports one call resolved are reused by the next only while the modules
    and the names imported are the same."""

    @classmethod
    def setUpClass(cls):
        files = {"v": V, "a": A, "b": B.format("")}
        cls.runs = wasm_runs([
            {"source": MAIN.format(""), "files": files},
            {"source": MAIN.format("TRACE"), "files": files},           # same imports: reused
            {"source": MAIN.format("TRACE"), "files": files},
            {"source": MAIN.format(""), "files": {**files, "b": B.format(" PLUS 1")}},  # b changed
        ])

    def value(self, i: int) -> str:
        r = self.runs[i]
        self.assertTrue(r["success"], r)
        return r["results"][0]["result"].strip()

    def test_the_shared_type_reaches_both_importers(self):
        self.assertEqual(self.value(0), "1")

    def test_a_second_call_on_the_same_imports(self):
        self.assertEqual(self.value(1), "1")
        self.assertIn("what is in", self.runs[1]["results"][0]["traceText"])

    def test_the_trace_is_the_same_on_every_call(self):
        self.assertEqual(self.runs[1]["results"][0]["traceText"], self.runs[2]["results"][0]["traceText"])

    def test_a_changed_module_is_checked_again(self):
        self.assertEqual(self.value(3), "2")
