"""The salary calculator (calculator.html): its form is read off §1.1's L4
and the shared vocabulary's case, its evaluator is the committed WebAssembly
build, and run in Node on the same files the page loads it gives the law's
month (l4/roots/salary-root.l4): §1.1's worked example, where the State
teachers' agreement of 21.2.2008, as its latest amendment in force has it,
gives the 2008 supplement, and the organisation's agreement where it speaks
too."""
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
import akn          # noqa: E402
import build_site   # noqa: E402
import calculator   # noqa: E402
import wasm         # noqa: E402

L4 = ROOT / "l4/takanon/takanon-sherut-ovdei-horaa/1.1.l4"
WASM = ROOT / "tools/assets/l4wasm"


def spec() -> dict:
    sec = next(s for s in akn.sections(build_site.SALARY[0]) if s.num == build_site.SALARY[1])
    return calculator.spec(sec, L4, build_site.citations(sec))


class Form(unittest.TestCase):
    def test_the_form_is_the_records_fields_and_the_enums_allowances(self):
        s = spec()
        text = L4.read_text(encoding="utf-8")
        self.assertEqual([f["name"] for f in s["fields"]],
                         [f["name"] for f in calculator.record_fields(text.splitlines(), calculator.MONTH_RECORD)])
        kinds, _ = calculator.enum_ctors(text.splitlines(), calculator.ALLOWANCE_ENUM)
        self.assertEqual([k["name"] for k in s["allowance"]["kinds"]], kinds)
        for x in s["fields"] + s["allowance"]["kinds"] + s["components"]:
            self.assertTrue(x["label"] and x["cite"].startswith("§1.1"), x)

    def test_a_fields_citation_says_which_text_and_what_the_clause_is(self):
        """The client, 2026-10-12: "§1.1ב · §1.1ג" alone "tell me nothing".
        A field cites each clause by its own words and its number, under the
        document's name, and links to it."""
        sec = next(s for s in akn.sections(build_site.SALARY[0]) if s.num == build_site.SALARY[1])
        s = calculator.spec(sec, L4, build_site.citations(sec), href=lambda k: "p.html#" + k)
        keys = {r.key for r in sec.rows} | {a for r in sec.rows for a in r.aliases}
        for f in s["fields"]:
            self.assertTrue(f["refs"], f["name"])
            for r in f["refs"]:
                self.assertTrue(r["words"] and r["num"].startswith("§1.1"), r)
                self.assertIn(r["href"].split("#", 1)[1], keys, r)
        html = calculator.form_html(s)
        self.assertEqual(html.count('<span class="cite">בתקנון: '), len(s["fields"]) + 1)
        month = next(f for f in s["fields"] if f["name"] == "month")
        self.assertEqual([r["words"] for r in month["refs"]], ["תוספת 3%", "תוספת 2008", "תוספת 2011"])

    def test_the_components_are_what_the_salary_rule_adds_up(self):
        self.assertEqual([c["name"] for c in spec()["components"]],
                         ["combined salary", "3% supplement", "2008 supplement", "2011 supplement",
                          "1994 supplement", "percentage allowances"])


    def test_a_component_later_circulars_rerate_names_them(self):
        """MMS-514: §1.1 alone gives a month after the later circulars the
        2008 supplement at 5% and the 2011 at 4%; the page marks those lines
        from the month a circular already encoded replaced them, and links it.
        The 2008 supplement is the root's answer now (MMS-525), not §1.1's,
        and is not marked."""
        s = spec()
        names = {c["name"] for c in s["components"]}
        self.assertEqual(set(s["superseded"]), set())   # the root answers both (MMS-555)
        for name, sup in s["superseded"].items():
            with self.subTest(component=name):
                self.assertIn(name, names)
                self.assertRegex(sup["from"], r"^\d{4}-\d{2}-01$")
                for b in sup["by"]:
                    self.assertTrue((ROOT / "l4" / b["href"].replace(".html", ".l4")).exists(), b["href"])


class Law(unittest.TestCase):
    """MMS-525: what the page asks salary-root, read off it."""

    def test_the_root_answers_every_component_of_1_1(self):
        s = spec()
        self.assertEqual({c["name"]: c["item"] for c in s["components"]},
                         {"combined salary": "the combined salary of a full position",
                          "3% supplement": "the 3% supplement of 2001",
                          "2008 supplement": "the 2008 public-sector supplement",
                          "2011 supplement": "the 2011 public-sector supplement",
                          "1994 supplement": "the 1994 supplement of a full position", "percentage allowances": None})

    def test_the_month_supplies_five_facts_and_the_form_asks_the_rest(self):
        law = spec()["law"]
        self.assertEqual([f["name"] for f in law["fromMonth"]],
                         ["the salary month", "in a population whose 5% step was put off",
                          "combined salary today", "supplement 2001 today", "supplement 2008 today"])
        vocab = calculator.VOCABULARY.read_text(encoding="utf-8").splitlines()
        # every field but the month's and those with a TYPICALLY default, which
        # the form leaves to their default (`the instruments asked`: the law's
        # answer, every collection weighed)
        every = [f["name"] for f in calculator.record_fields(vocab, calculator.CASE_RECORD) if not f["default"]]
        self.assertEqual([f["name"] for f in law["fields"]] + [f["name"] for f in law["fromMonth"]],
                         [n for n in every if n not in {f["name"] for f in law["fromMonth"]}]
                         + [f["name"] for f in law["fromMonth"]])
        self.assertEqual(set(law["example"]), {f["name"] for f in law["fields"]})

    def test_the_month_as_a_whole_is_asked_of_the_case_and_the_month(self):
        """Whether the law gives the month no salary, why, and which table
        the corpus lacks for it: rules of salary-root the page calls on the
        case and the month (the invariant fuzz, 19.12.2026)."""
        law = spec()["law"]
        lines = calculator.SALARY_ROOT.read_text(encoding="utf-8").splitlines()
        self.assertEqual(law["monthAnswer"], calculator.MONTH_ANSWER)
        for rule in calculator.MONTH_ANSWER.values():
            with self.subTest(rule=rule):
                self.assertEqual([g["type"] for g in calculator.params(lines, rule)], ["teaching case", "salary month"])

    def test_every_pay_item_is_asked(self):
        law = spec()["law"]
        vocab = calculator.VOCABULARY.read_text(encoding="utf-8").splitlines()
        self.assertEqual([i["name"] for i in law["items"]], calculator.enum_ctors(vocab, calculator.ITEM_ENUM)[0])
        self.assertTrue(all(i["label"] for i in law["items"]))

    def test_the_page_ships_every_module_without_its_tests(self):
        s = spec()
        with tempfile.TemporaryDirectory() as d:
            shipped = calculator.ship(s, Path(d))
            files = json.loads((Path(d) / shipped["modules"]).read_text(encoding="utf-8"))
        reached = {n for n in calculator.import_closure(calculator.SALARY_ROOT)
                   if calculator.module_file(n, calculator.SALARY_ROOT.parent)}   # not the built-in libraries
        self.assertEqual(set(files), {"salary-root"} | reached)
        for name, text in files.items():
            with self.subTest(module=name):
                self.assertFalse([l for l in text.splitlines() if calculator.DIRECTIVE.match(l)])
                f = calculator.module_file(name, calculator.SALARY_ROOT.parent) or calculator.SALARY_ROOT
                self.assertEqual(len(text.split("\n")), len(f.read_text(encoding="utf-8").split("\n")))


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


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Minima(unittest.TestCase):
    """MMS-799's calculator reversal: a teacher on the reform's teachers'
    tables is counted from seniority 1 (convention thresholds.seniority-row),
    so the form refuses seniority 0 for him, before L4 is asked, and only
    for him: the example's case, off the tables, and a principal on them,
    placed by complexity level, keep any seniority."""

    def outcomes(self, cases: list[dict]) -> list[str]:
        script = ("import fs from 'node:fs'; import { pathToFileURL } from 'node:url';"
                  f"const core = await import(pathToFileURL({json.dumps(str(ROOT / 'tools/assets/calc-core.mjs'))}));"
                  "const [spec, cases] = JSON.parse(fs.readFileSync(0, 'utf8'));"
                  "for (const c of cases) { try { core.program(spec, c); console.log(JSON.stringify('ok')); }"
                  " catch (e) { if (!(e instanceof core.InputError)) throw e; console.log(JSON.stringify(e.message)); } }")
        p = subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps([spec(), cases]),
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise AssertionError(p.stderr)
        return [json.loads(l) for l in p.stdout.splitlines()]

    def test_the_tables_count_a_teacher_from_seniority_1(self):
        ex = spec()["example"]
        def case(**kw):
            return {"fields": ex["fields"], "case": {**ex["case"], **kw}, "allowances": []}
        on = {"paid by the Ofek Hadash tables": True, "the post in the reform": "a teacher in the tables"}
        out = self.outcomes([
            case(**on, **{"the seniority the tables count": "0"}),
            case(**on, **{"the seniority the tables count": "0.5"}),
            case(**on, **{"the seniority the tables count": "1"}),
            case(**{"the seniority the tables count": "0"}),
            case(**{**on, "the post in the reform": "a principal in the tables"}, **{"the seniority the tables count": "0"}),
        ])
        self.assertIn("thresholds.seniority-row", out[0])
        self.assertTrue(out[0].startswith(calculator.CASE_FIELDS_HE["the seniority the tables count"]))
        self.assertEqual(out[1], out[0])
        self.assertEqual(out[2:], ["ok", "ok", "ok"])


UPPER = {"in post-primary education": True, "in the upper division": True,
         "represented by the secondary teachers' organisation": True}
# A State teacher of Ofek Hadash with a second degree, seniority 10, grade 5
# (MMS-555): the law takes his combined salary from the reform's tables.
OFEK = {"paid by the Ofek Hadash tables": True, "the post in the reform": "a teacher in the tables",
        "the education": "with a second degree", "the seniority the tables count": "10",
        "the grade in the tables": "5"}
# A new teacher of the reform: a first degree, seniority 1, grade 1, whose
# class education at 10% is below the agreement of 19.10.2022's ₪1,000.
OFEK_NEW = {**OFEK, "the education": "with a first degree", "the seniority the tables count": "1",
            "the grade in the tables": "1"}
# The same teacher holding three roles (MMS-555): pedagogical coordinator,
# mentor of one intern and head of the junior division, with no approval
# for a third role allowance.
ROLES = {"holds the pedagogical coordinator's role": True, "the interns the teacher mentors": "1",
         "heads the junior division": True}


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Shipped(unittest.TestCase):
    """What the page ships, read off a module's text (MMS-795)."""

    def test_a_test_is_left_out_across_a_blank_line(self):
        src = "\n".join([
            "DECIDE `x` IS 1",
            "#ASSERT `x`",
            "    EQUALS",
            "",
            "    1",
            "",
            "DECIDE `y` IS 2",
            "#EVAL `y`",
            "",
            "-- a comment",
        ])
        out = calculator.without_tests(src).split("\n")
        self.assertEqual(len(out), len(src.split("\n")), "every line keeps its number")
        self.assertEqual(out, ["DECIDE `x` IS 1", "", "", "", "", "", "DECIDE `y` IS 2", "", "",
                               "-- a comment"])

    def test_every_ref_of_an_enum_is_kept(self):
        lines = [
            "@ref akn:art_1/p1",
            "@desc the kinds",
            "@ref akn:art_2/p3 akn:art_1/p1",
            "DECLARE `kind` IS ONE OF",
            "    `a`",
            "    `b`",
        ]
        ctors, refs = calculator.enum_ctors(lines, "kind")
        self.assertEqual(ctors, ["a", "b"])
        self.assertEqual(refs, [r for l in ("@ref akn:art_1/p1", "@ref akn:art_2/p3")
                                for r in calculator.rule_graph.REF.findall(l)])


class WorkedExample(unittest.TestCase):
    """1.1.l4's own example: a full-time teacher in March 2012, combined
    salary 10,000 and a 1994 supplement of 200, is paid 11,432 by §1.1, and
    12,575.2 with class education at 10% (the file #ASSERTs both). By the law
    a State teacher in a primary school is paid 11,426.176 and 12,568.7936
    (MMS-518): the State teachers' agreement of 21.2.2008, as the
    advancement of 24.11.2010 last amended it, gives the 2008 supplement,
    5% of December 2007's 9,600 and 288 — 494.4 for §1.1's 500 — and the
    2011 supplement on it is 431.776. In an upper division, represented by
    the secondary teachers' organisation, the agreement of 24.1.2008 says
    the same, and §23 takes it. In January 2011 a teacher whose 5% step was
    put off has it back by the advancement: 494.4, where the deferral as
    signed still says 296.64 (l4/tests/salary-root-tests.l4 asserts the
    same)."""

    @classmethod
    def setUpClass(cls):
        s = spec()
        ex = s["example"]
        cases = [{"fields": ex["fields"], "case": ex["case"], "allowances": []},
                 {"fields": ex["fields"], "case": ex["case"], "allowances": ex["allowances"]},
                 {"fields": {**ex["fields"], "position fraction of the month": "0.5"}, "case": ex["case"],
                  "allowances": [{"kind": "class education", "percent": "10"},
                                 {"kind": "MA or PhD degree", "percent": "12.5"}]},
                 {"fields": ex["fields"], "case": {**ex["case"], **UPPER}, "allowances": []},
                 {"fields": {**ex["fields"], "month": "2023-10-01"}, "case": {**ex["case"], **OFEK},
                  "allowances": [{"kind": "class education", "percent": "10"}]},
                 {"fields": {**ex["fields"], "month": "2012-06-01"}, "case": {**ex["case"], **OFEK},
                  "allowances": []},
                 {"fields": {**ex["fields"], "month": "2023-10-01"}, "case": {**ex["case"], **OFEK, **ROLES},
                  "allowances": []},
                 {"fields": {**ex["fields"], "month": "2022-10-01", "position fraction of the month": "0.5"},
                  "case": {**ex["case"], **OFEK}, "allowances": []},
                 {"fields": {**ex["fields"], "month": "2011-01-01",
                             "in a population whose 5% step was postponed": True},
                  "case": ex["case"], "allowances": []},
                 {"fields": {**ex["fields"], "month": "2023-10-01"}, "case": {**ex["case"], **OFEK_NEW},
                  "allowances": [{"kind": "class education", "percent": "10"}]},
                 {"fields": ex["fields"], "case": ex["case"],
                  "allowances": [{"kind": "class education", "percent": "10"},
                                 {"kind": "subject and qualifications", "percent": "6"}]},
                 {"fields": {**ex["fields"], "month": "2023-10-01"},
                  "case": {**ex["case"], **OFEK_NEW, "coordinates a grade": True, "the classes in each grade": "4"},
                  "allowances": [{"kind": "subject, laboratory, grade-level and social coordination", "percent": "7"}]},
                 # a principal at grade 7, where the principals' tables print
                 # 1 to 4 (the invariant fuzz, 19.12.2026)
                 {"fields": {**ex["fields"], "month": "2025-10-01", "position fraction of the month": "0.67"},
                  "case": {**ex["case"], **OFEK, "the post in the reform": "a principal in the tables",
                           "the education": "with a first degree", "the grade in the tables": "7",
                           "the school's complexity level": "3"},
                  "allowances": []}]
        with tempfile.TemporaryDirectory() as d:
            s = calculator.ship(s, Path(d))
            (Path(d) / "spec.json").write_text(json.dumps(s), encoding="utf-8")
            (Path(d) / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
            p = subprocess.run(["node", str(ROOT / "tests/calc_node.mjs"), f"{d}/spec.json",
                                f"{d}/{s['modules']}", f"{d}/cases.json"],
                               capture_output=True, text=True, timeout=3600)
        # A process limit, not a measure of the page. Since every collection
        # root imports its whole collection (MMS-538), the calculator ships
        # salary-root's closure of 716 modules (14.8 MB): on an idle
        # four-core container Node 22 loads the law and answers the first
        # case in ~810 s and all nine in ~1230 s (eleven since MMS-777/779, twelve since §10's other roles, thirteen since a principal off his table), at a peak of ~3.9 GiB
        # (~3.6 GB of process memory since MMS-888's `-F1.5`, against a wasm
        # memory that stops at 4 GiB).
        # The limit was 900 s for the 172-module closure before it (~455 s);
        # the client raised it to 1800 s on 2026-11-16 to keep that headroom.
        # On GitHub's runners the nine cases took 1266 s (run of 66b866e) and
        # the eleven ran past 1800 s (run of 5701038), so the limit is 3600 s
        # to keep the same headroom (MMS-812).
        if p.returncode:
            raise AssertionError(p.stderr)
        cls.runs = [json.loads(l) for l in p.stdout.splitlines()]

    def test_no_allowances(self):
        r = self.runs[0]
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["failed"], r["failed"])
        self.assertEqual(r["total"]["value"], "11426.176")
        self.assertEqual({c["name"]: c["value"] for c in r["components"]},
                         {"combined salary": "10000", "3% supplement": "300", "2008 supplement": "494.4",
                          "2011 supplement": "431.776", "1994 supplement": "200", "percentage allowances": "0"})

    def test_class_education_at_ten_percent(self):
        r = self.runs[1]
        self.assertEqual(r["total"]["value"], "12568.7936")
        self.assertEqual([(a["name"], a["rate"], a["value"]) for a in r["allowances"]],
                         [("class education", "10%", "1142.6176")])

    def test_half_position(self):
        # class education is paid as for a full position, the MA allowance
        # in proportion: 5,000 + 150 + 247.2 + 215.888 + 100 + 1,142.6176
        # + 714.136 (the 2008 supplement the agreement of 21.2.2008's 5% of
        # December 2007's full-position 9,600 and 288, at half a position)
        r = self.runs[2]
        self.assertEqual([a["value"] for a in r["allowances"]], ["1142.6176", "714.136"])
        self.assertEqual(r["total"]["value"], "7569.8416")

    def test_class_education_is_never_below_the_shekel_minimum(self):
        """MMS-779: in October 2023 a new teacher of the reform's base is
        7,885.54, so class education at 10% is 788.554 by its rate; the
        agreement of 19.10.2022 (§10.1) pays ₪1,000, and the row says so."""
        r = self.runs[9]
        self.assertTrue(r["ok"] and not r["failed"], r)
        self.assertEqual([(a["value"], a["minimum"]) for a in r["allowances"]], [("1000", True)])
        self.assertEqual(r["total"]["value"], "8885.54")
        self.assertFalse(self.runs[4]["allowances"][0]["minimum"])

    def test_a_grade_coordinators_allowance_is_never_below_its_shekel_minimum(self):
        """MMS-779, §10's other roles: the same new teacher coordinating a
        grade of 4 classes; the coordination allowance at 7% is 551.9878 by
        its rate, and the agreement of 19.10.2022 (§10.2) pays ₪1,100."""
        r = self.runs[11]
        self.assertTrue(r["ok"] and not r["failed"], r)
        self.assertEqual([(a["value"], a["minimum"]) for a in r["allowances"]], [("1100", True)])
        self.assertEqual(r["total"]["value"], "8985.54")

    def test_class_education_and_subject_and_qualifications_are_not_paid_together(self):
        """MMS-777: takanon §1.12 pays one of the two, and ¶39 says
        subject and qualifications is not paid beside class education: the
        month is class education's alone, and its row says the other is not
        paid."""
        r = self.runs[10]
        self.assertTrue(r["ok"] and not r["failed"], r)
        self.assertEqual([(a["value"], a["paid"]) for a in r["allowances"]],
                         [("1142.6176", True), ("0", False)])
        self.assertEqual(r["total"]["value"], "12568.7936")

    def test_the_trace_is_l4s(self):
        t = self.runs[1]["total"]
        self.assertEqual(t["trace"]["value"], "12568.7936")
        self.assertTrue(t["trace"]["steps"][0]["expr"].startswith("`monthly salary`"))
        self.assertIn("12568.7936", t["traceText"])

    CHAIN = ["2008-02-21_teachers_tosefet-2008_wage-supplement", "2009-06-17_teachers_wage-update-deferral",
             "2010-11-24_teachers_wage-update-advancement"]

    def test_the_state_teachers_agreement_as_amended_governs(self):
        """MMS-518: the agreement of 21.2.2008 and the agreements that amend
        it speak; the latest in force, the advancement of 24.11.2010, governs
        over the takanon (its introduction)."""
        it = self.runs[0]["items"]["the 2008 public-sector supplement"]
        self.assertEqual((it["answer"], it["module"], it["modules"], it["contradicted"]),
                         ("494.4", self.CHAIN[2], ["takanon-1-1", *self.CHAIN], True))
        self.assertEqual(it["says"], ["500", "494.4", "494.4", "494.4"])

    def test_the_latest_amendment_in_force_speaks(self):
        """January 2011, a teacher whose 5% step was put off: the deferral of
        17.6.2009 as signed says 3% (296.64), the advancement of 24.11.2010
        5% from November 2010 (494.4), and the advancement governs."""
        r = self.runs[8]
        self.assertTrue(r["ok"] and not r["failed"], r)
        it = r["items"]["the 2008 public-sector supplement"]
        self.assertEqual((it["answer"], it["module"]), ("494.4", self.CHAIN[2]))
        self.assertEqual(it["says"], ["300", "494.4", "296.64", "494.4"])

    def test_where_the_agreement_speaks_it_governs(self):
        r = self.runs[3]
        c = next(c for c in r["components"] if c["name"] == "2008 supplement")
        self.assertEqual((c["value"], c["figure"]), ("494.4", "500"))
        # §92 of the completion agreement's 4% on the 2008 supplement the law
        # gives: 431.776 for the 2011 supplement (MMS-555)
        self.assertEqual(r["total"]["value"], "11426.176")
        it = r["items"]["the 2008 public-sector supplement"]
        self.assertEqual(it["module"], "2008-01-24_oz-latmura_tosefet-sachar_reform-model")
        self.assertEqual(it["says"], ["500", "494.4", "494.4", "494.4", "494.4"])
        self.assertTrue(it["contradicted"] and it["rule"] and it["title"])

    def test_a_teacher_of_the_reform_is_paid_by_its_tables(self):
        """MMS-555: annex א'4 of 1.9.2022 at seniority 10 and grade 5, in
        place of the form's 10,000; the 2001, 2008 and '94 supplements are in
        the converted table salary (the base agreement's §44) and the 2011
        raise is the tables' (the deferral of 22.7.2013); class education at 10% is
        on the month by the law. From 1.9.2022 the month adds the Ofek
        2022 supplement (annex ג'4 at grade 5 from 1.9.2023: 614.87), which
        §5.4 of the agreement of 19.10.2022 counts in §1.1ו's base. In June
        2012 the corpus holds no table: the form's figure stands, and the page
        says why."""
        r = self.runs[4]
        self.assertTrue(r["ok"] and not r["failed"], r)
        comp = {c["name"]: c for c in r["components"]}
        self.assertEqual((comp["combined salary"]["value"], comp["combined salary"]["figure"]), ("10250.12", "10000"))
        for name in ("3% supplement", "2008 supplement", "2011 supplement", "1994 supplement"):
            self.assertEqual(comp[name]["value"], "0", name)
        self.assertEqual(r["items"]["the 2011 public-sector supplement"]["module"], "2013-07-22_ofek-hadash_last-phase-deferral")
        it = r["items"]["the combined salary of a full position"]
        self.assertEqual((it["answer"], it["module"], it["gap"]), ("10250.12", "tables-in-force-common", ""))
        self.assertEqual(r["items"]["the 2008 public-sector supplement"]["module"], "base-agreement-44")
        # class education at 10% of §1.1ו's base as the law gives it: the
        # cell and the Ofek 2022 supplement, 10,864.99
        self.assertEqual(r["allowances"][0]["value"], "1086.499")
        self.assertEqual(r["total"]["value"], "11951.489")
        r = self.runs[5]
        comp = {c["name"]: c for c in r["components"]}
        self.assertEqual(comp["combined salary"]["value"], "10000")
        it = r["items"]["the combined salary of a full position"]
        self.assertIsNone(it["answer"])
        self.assertIn("1.1.2012", it["gap"])
        # the month still has a sum, and the page says which table it lacks
        self.assertIs(r["month"]["none"], False)
        self.assertIn("1.1.2012", r["month"]["lacks"])
        self.assertEqual(self.runs[4]["month"], {"failed": False, "message": "", "none": False, "why": "", "lacks": ""})

    def test_a_grade_off_the_posts_table_gives_the_month_no_salary(self):
        """The invariant fuzz, 19.12.2026: a principal moved from grade 2 to
        grade 7, which the principals' tables do not print, was paid the
        combined salary typed in the form. The law gives that month no
        salary, and the page says why rather than show a sum."""
        r = self.runs[12]
        self.assertTrue(r["ok"] and not r["failed"], r)
        self.assertIs(r["month"]["none"], True)
        self.assertIn("ד 4", r["month"]["why"])
        self.assertEqual(r["month"]["lacks"], "")
        self.assertIsNone(r["items"]["the combined salary of a full position"]["answer"])

    def test_a_role_allowance_is_shown_as_the_1_1_allowance_it_is(self):
        """Convention reading.role-allowance-kinds (MMS-555, put to the
        lawyer): the pedagogical coordinator's allowance is §1.1ו's
        coordination allowance, the mentor's its training allowance, the
        junior-division head's its management allowance; the count is none."""
        items = self.runs[4]["items"]
        kinds = {k: (v["kind"] or "").strip("`") for k, v in items.items()}
        self.assertEqual(kinds["the pedagogical coordinator's allowance rate"],
                         "subject, laboratory, grade-level and social coordination")
        self.assertEqual(kinds["the mentor's allowance rate"], "training")
        self.assertEqual(kinds["the junior-division head's allowance"], "management")
        self.assertEqual(kinds["the role allowances counted"], "")
        # 8% of §1.1ו's base as the law gives it: the cell and the Ofek 2022
        # supplement, 10,864.99
        self.assertEqual(items["the pedagogical coordinator's allowance rate"]["asAllowance"], "869.1992")

    def test_the_roles_held_are_paid_in_the_month(self):
        """Convention reading.role-allowances-in-the-month (MMS-555, put to
        the lawyer): a teacher of the reform on 10,250.12 and an Ofek 2022
        supplement of 614.87 holding three roles with no approval for a third
        is paid two, the highest — the junior division head's 20% (2,172.998)
        and the coordinator's 8% (869.1992), both on 10,864.99 (§5.4); the
        mentor's 2.4% is held and not paid. Where no role is held the month
        adds none (run 4)."""
        r = self.runs[6]
        self.assertTrue(r["ok"] and not r["failed"], r)
        items = r["items"]
        self.assertEqual({k: (items[k]["held"], items[k]["paid"]) for k in spec()["law"]["roleItems"]},
                         {"the pedagogical coordinator's allowance rate": (True, "869.1992"),
                          "the mentor's allowance rate": (True, "0"),
                          "the junior-division head's allowance": (True, "2172.998")})
        self.assertEqual(items["the mentor's allowance rate"]["asAllowance"], "260.75976")
        self.assertEqual(items["the role allowances counted"]["answer"], "2")
        self.assertEqual(r["total"]["value"], "13907.1872")
        self.assertFalse(self.runs[4]["items"]["the pedagogical coordinator's allowance rate"]["held"])
        self.assertEqual(self.runs[4]["items"]["the pedagogical coordinator's allowance rate"]["paid"], "0")

    def test_the_ofek_2022_supplement_is_a_line_of_the_month(self):
        """MMS-555: the agreement of 19.10.2022 (§5) pays a teacher of the
        reform the Ofek 2022 supplement by grade — annex ב'4 at grade 5 from
        1.9.2022 (307.44), ג'4 from 1.9.2023 (614.87) — in proportion to the
        position (§5.3); the tables collection, reading the same annexes,
        says the same. At half a position in October 2022: 153.72 beside half
        the cell, 5,278.78."""
        it = self.runs[4]["items"]["the Ofek 2022 supplement of a full position"]
        self.assertEqual((it["answer"], it["month"], it["module"], it["contradicted"]),
                         ("614.87", "614.87", "2022-10-19_ofek-hadash_wage-agreement", False))
        self.assertEqual(it["modules"], ["2022-10-19_ofek-hadash_wage-agreement", "tables-in-force-common"])
        r = self.runs[7]
        self.assertTrue(r["ok"] and not r["failed"], r)
        it = r["items"]["the Ofek 2022 supplement of a full position"]
        self.assertEqual((it["answer"], it["month"]), ("307.44", "153.72"))
        self.assertEqual(r["total"]["value"], "5278.78")
        # off the reform nothing speaks, and the month adds nothing
        it = self.runs[0]["items"]["the Ofek 2022 supplement of a full position"]
        self.assertEqual((it["answer"], it["month"]), (None, "0"))

    def test_every_pay_item_is_answered(self):
        names = [i["name"] for i in spec()["law"]["items"]]
        for r in self.runs:
            self.assertEqual(sorted(r["items"]), sorted(names))
            self.assertFalse([k for k, v in r["items"].items() if v["failed"]])
