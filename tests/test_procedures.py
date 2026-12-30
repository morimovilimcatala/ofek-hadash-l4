"""The Ministry's yearly staffing procedures (MMS-947) are a collection of
their own: every edition the corpus holds is encoded (or named as not yet
encoded), the root asks every edition that prints allowances, and none of
them is read as a collective agreement or as a circular to the owners.

The rules themselves are checked in L4: l4/tests/procedures-root-tests.l4
sets each year's procedure beside the agreements and the circulars.
"""
from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

L4 = ROOT / "l4" / "procedures"
CORPUS = ROOT / "corpus" / "akn" / "procedures"
ROOTS = ROOT / "l4" / "roots"
# The Ministry's procedure on the level of complexity and its slides, which
# are no yearly edition and set no pay item: l4/roots/complexity-root.l4 asks them
COMPLEXITY = {"2015-02-18_moe_complexity-levels", "2026-01-22_moe_complexity-levels-slides"}
# תשע"ו prints no table of allowances, so it makes no claim for a pay item
NO_TABLE = {"2015-04-29_moe_staffing-placement_tashav"} | COMPLEXITY

# Editions the corpus holds and nobody has encoded yet, by name: an edition
# leaves this set in the commit that encodes it, and a new one the corpus
# gains is red until it is encoded or named here.
NOT_ENCODED = {"2017-05-07_moe_staffing-placement_tashah"}


def imports(f: Path) -> set[str]:
    return set(re.findall(r"^IMPORT\s+`?([^`\s]+)`?", f.read_text(encoding="utf-8"), re.M))


class TheStaffingProcedures(unittest.TestCase):

    def test_every_edition_the_corpus_holds_is_encoded(self):
        held = {f.stem for f in CORPUS.glob("*.xml")}
        self.assertTrue(held)
        self.assertEqual({f.stem for f in L4.glob("*.l4")}, held - NOT_ENCODED)
        self.assertLessEqual(NOT_ENCODED, held)

    def test_the_root_asks_every_edition_that_prints_allowances(self):
        """The root imports the whole collection and registers, as an
        instrument, every edition that describes itself as one."""
        root = ROOTS / "procedures-root.l4"
        editions = {f.stem for f in L4.glob("*.l4")}
        self.assertEqual(imports(root) & editions, editions)
        text = root.read_text(encoding="utf-8")
        listed = set(re.findall(r"`(procedure [^`]+)`,?\n", text.split("`the staffing procedures' instruments` MEANS")[1].split("§§")[0]))
        own = {m[1] for f in L4.glob("*.l4")
               if (m := re.search(r"^`(procedure [^`]+)` MEANS\n    `a staffing procedure` \"" + re.escape(f.stem),
                                  f.read_text(encoding="utf-8"), re.M))}
        self.assertEqual(len(own), len(editions - NO_TABLE))
        self.assertEqual(listed, own)

    def test_no_other_collections_root_registers_one(self):
        editions = {f.stem for f in L4.glob("*.l4")}
        for root in ROOTS.glob("*-root.l4"):
            if root.name == "procedures-root.l4":
                continue
            with self.subTest(root=root.name):
                asks = COMPLEXITY if root.name == "complexity-root.l4" else set()
                self.assertEqual(imports(root) & editions, asks)

    def test_a_procedure_is_its_own_kind_of_instrument(self):
        for f in L4.glob("*.l4"):
            if f.stem in NO_TABLE:
                continue
            with self.subTest(edition=f.stem):
                self.assertIn("`a staffing procedure`", f.read_text(encoding="utf-8"))

    def test_every_finding_is_in_the_register_of_its_edition(self):
        for f in (ROOT / "findings" / "procedures").glob("*.toml"):
            for x in tomllib.loads(f.read_text(encoding="utf-8"))["finding"]:
                with self.subTest(finding=x["id"]):
                    self.assertEqual(x["l4"], f"l4/procedures/{f.stem}.l4")


if __name__ == "__main__":
    unittest.main()
