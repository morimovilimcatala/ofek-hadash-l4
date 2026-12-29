"""The questions tools/difffuzz.py asks, and who answers each.

A question is one thing the law answers for a teaching employee: a pay item,
a salary component, the month's salary, or a right or an obligation (the days
of recuperation a seniority gives, the weekly hours taken off for age, the
day-care supplement, the days off for a child's illness, a principal's
teaching hours …). Each question names the facts it asks (`Field`) and the
instruments that answer it (`Source`): for the salary questions, the root's
five views (every collection with precedence, and each collection alone); for
the rights and obligations, the provisions of the statutes, the takanon, the
agreements and the circulars that answer the same question, each through its
own encoded rule, called on the same generated facts.

Nothing here reads a rule: every answer comes from the L4. A source is an L4
expression over one case's facts, and the module that holds it. Where a
provision speaks only to a population (Ofek Hadash, Oz LaTmura, the
recognised-unofficial kindergartens, the training institutions), its `who`
says so: two sources that disagree because they speak to different people are
a fact for the reader to weigh, not a defect.

Adding a question is one `Question(...)` below: the facts, how to draw them,
the simplest value of each (where shrinking a case leads), and the sources.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------- the facts

@dataclass(frozen=True)
class Field:
    """One fact a question asks. `kind` is bool, int, num, enum or date;
    `draw` draws it from a random.Random; `simplest` is where shrinking
    takes it; `choices` are an enum's L4 names; `show` a short label."""
    name: str
    kind: str
    draw: Callable[[random.Random], Any]
    simplest: Any
    choices: tuple[str, ...] = ()
    show: str = ""
    lo: float | None = None
    hi: float | None = None

    @property
    def label(self) -> str:
        return self.show or self.name


def edge_values(f: Field) -> list[Any]:
    """The values at a fact's edges: both ends of its range, one in from
    each, its simplest value, a full position and a little past it where
    the range holds 1 (a position), both truths, every choice. A random
    draw rarely lands on them, and a rule's line often sits there."""
    if f.kind == "bool":
        return [False, True]
    if f.kind == "enum":
        return list(f.choices)
    if f.kind not in ("int", "num") or f.lo is None or f.hi is None:
        return []
    lo, hi = f.lo, f.hi
    whole = f.kind == "int" or (float(lo).is_integer() and float(hi).is_integer() and hi - lo >= 2)
    vals = {lo, hi, f.simplest}
    if hi - lo >= 2:
        vals |= {lo + 1, hi - 1}
    if not whole and lo < 1 < hi and hi < 5:
        vals |= {1, 1.25}
    out = sorted(v for v in vals if v is not None and lo <= v <= hi)
    return [int(v) if whole and float(v).is_integer() else v for v in out]


def edge_cases(fields: list[Field], cases: list[dict], keep: int = 2) -> list[dict]:
    """Each fact moved to each of its edge values, on the first `keep`
    drawn cases and on the simplest case, each new case once."""
    simplest = {f.name: f.simplest for f in fields}
    seen = {repr(sorted(c.items())) for c in cases}
    out = []
    for base in [simplest, *cases[:keep]]:
        for f in fields:
            for v in edge_values(f):
                c = dict(base, **{f.name: v})
                k = repr(sorted(c.items()))
                if k not in seen:
                    seen.add(k)
                    out.append(c)
    return out


def lit(value: Any, kind: str) -> str:
    """An L4 literal for a fact's value."""
    if kind == "bool":
        return "TRUE" if value else "FALSE"
    if kind == "enum":
        return f"`{value}`"
    if kind == "date":
        d: date = value
        return f"DATE_FROM_DMY {d.day} {d.month} {d.year}"
    if kind in ("int", "num"):
        q = Fraction(value).limit_denominator(10_000)
        if q.denominator == 1:
            s = str(q.numerator)
        else:
            s = f"{float(q):.4f}".rstrip("0").rstrip(".")
        return f"({s})" if s.startswith("-") else s
    raise ValueError(kind)


def b(name: str, simplest: bool = False, p: float = 0.5, show: str = "") -> Field:
    return Field(name, "bool", lambda r: r.random() < p, simplest, show=show)


def i(name: str, lo: int, hi: int, simplest: int, show: str = "") -> Field:
    return Field(name, "int", lambda r: r.randint(lo, hi), simplest, show=show, lo=lo, hi=hi)


def n(name: str, lo: float, hi: float, simplest: float, step: float = 0.05, show: str = "") -> Field:
    def draw(r: random.Random) -> float:
        k = r.randint(0, round((hi - lo) / step))
        return round(lo + k * step, 4)
    return Field(name, "num", draw, simplest, show=show, lo=lo, hi=hi)


def e(name: str, choices: list[str], simplest: str | None = None, show: str = "",
      weights: list[float] | None = None) -> Field:
    return Field(name, "enum", lambda r: r.choices(choices, weights)[0],
                 simplest if simplest is not None else choices[0], tuple(choices), show=show)


# A record literal cannot sit inside a one-line expression (the parser wants
# its fields laid out), so a source writes R(type, fields) and the emitter
# hoists each record to a definition of its own above the #EVAL.
_RECORDS: list[str] | None = None


def collect_records() -> list[str]:
    """Start collecting the records a source's expression writes."""
    global _RECORDS
    _RECORDS = []
    return _RECORDS


def R(typ: str, fields: dict[str, str]) -> str:
    """A record of L4 type `typ`; returns the name it is defined under."""
    assert _RECORDS is not None, "R() outside an emitter"
    body = "\n".join(f"        `{k}` IS {v}" for k, v in fields.items())
    _RECORDS.append(f"`{typ}` WITH\n{body}")
    return f"`fuzz record @{len(_RECORDS) - 1}`"


# -------------------------------------------------------------- the sources

COLLECTIONS = ("root", "statute", "takanon", "agreement", "circular")


@dataclass(frozen=True)
class Source:
    """One instrument's answer to a question: `expr(case)` is an L4
    expression over the case's facts, in `module`. `collection` is one of
    COLLECTIONS; `governs` marks the root's weighed answer, shown beside the
    others and not counted in a disagreement (it is one of them by
    construction; a question root's, on a right, is counted where the types
    agree and it departs). `who` is the population the provision speaks to."""
    key: str
    label: str
    collection: str
    module: str
    expr: Callable[[dict], str]
    who: str = "all teaching employees"
    governs: bool = False
    extra: tuple[str, ...] = ()  # further modules the expression names
    members: tuple["Source", ...] = ()  # a document type's instruments, in precedence


@dataclass
class Question:
    key: str
    area: str            # salary, right or obligation
    title: str           # English, as the L4 names things
    hebrew: str          # the site's name for it
    unit: str
    fields: list[Field]
    sources: list[Source]
    prelude: Callable[[int, dict], str] | None = None  # per-case helper text
    note: str = ""
    shared: bool = False  # the sources share one file (the salary root)
    derived: bool = False  # built from other questions' answers; shown on asking
    # a bundle: the keys of the questions whose answers it adds up, each
    # source's answer the sum of theirs (`D.bundle`); it asks the L4 nothing
    parts: tuple[str, ...] = ()
    # the cases another question compares instead of this one: a part's
    # cases the bundle takes, or a bundle's cases its parts take one by one
    elsewhere: Callable[[dict], bool] | None = None
    elsewhere_note: str = ""

    def draw(self, rng: random.Random) -> dict:
        return {f.name: f.draw(rng) for f in self.fields}

    def simplest(self) -> dict:
        return {f.name: f.simplest for f in self.fields}

    def asked(self) -> list[Source]:
        """What is asked of the L4: each type's instruments, or the sources."""
        if self.parts:
            return []
        out: list[Source] = []
        for s in self.sources:
            out += list(s.members) if s.members else [s]
        return out


# --------------------------------------------------- one side per document type

TYPE_LABELS = {"agreement": "agreements", "takanon": "takanon", "circular": "circulars", "statute": "statutes"}


def module_date(module: str) -> date | None:
    """The date an instrument carries in its corpus path: a document's own
    date (2011-10-10_…), or a school year's first of September (2012-13_…)."""
    path = str((ROOT / "l4" / "modules" / f"{module}.l4").resolve())
    m = re.findall(r"(\d{4})-(\d{2})-(\d{2})_", path)
    if m:
        y, mo, d = map(int, m[-1])
        return date(y, mo, d)
    m = re.findall(r"/(\d{4})-\d{2}_", path)
    return date(int(m[-1]), 9, 1) if m else None


def by_type(q: Question) -> Question:
    """q with one side per document type (agreements, takanon, circulars,
    statutes), never one instrument against another of its own type. A type's
    answer is its latest instrument that answers, the later over the earlier,
    as the collection roots rule; the takanon's sections, undated, in the
    order listed (the general section first). Where a question root answers
    the right too (`governs`), its answer is shown beside the types, as the
    salary root's is, and counted only where they agree and it departs. What the instruments of one type say
    against each other is a check of its own (tools/difffuzz_within.py)."""
    sides = [s for s in q.sources if s.governs]
    for coll in TYPE_LABELS:
        mine = [s for s in q.sources if s.collection == coll]
        if not mine:
            continue
        order = sorted(range(len(mine)), key=lambda k: (module_date(mine[k].module) is None,
                                                        -(module_date(mine[k].module) or date.min).toordinal(), k))
        members = tuple(mine[k] for k in order)
        sides.append(Source(coll, TYPE_LABELS[coll], coll, "", lambda c: "",
                            who="; ".join(f"{m.label}: {m.who}" for m in members), members=members))
    return replace(q, sources=sides)


# ---------------------------------------------------- salary: the root's views

VIEWS = [
    ("all", "every collection, with precedence", "root", "the law (weighed)"),
    ("agr", "the agreements alone", "agreement", "agreements"),
    ("tak", "the takanon alone", "takanon", "takanon"),
    ("cir", "the circulars alone", "circular", "circulars"),
    ("sta", "the statutes alone", "statute", "statutes"),
]

PAY_ITEMS = [
    ("the 2008 public-sector supplement", "תוספת 2008"),
    ("the 3% supplement of 2001", "תוספת 2001 (3%)"),
    ("the 2011 public-sector supplement", "תוספת 2011"),
    ("the 1994 supplement of a full position", "תוספת הסכם הוראה 94"),
    ("the Ofek 2022 supplement of a full position", "תוספת אופק 2022"),
    ("the 2022 shekel supplement of a full position", "תוספת שקלית 2022"),
    ("the 2016 shekel supplement of a full position", "תוספת שקלית 2016"),
    ("the Oz LaTmura supplement in the case", "תוספת עוז לתמורה"),
    ("the promotion-grade supplement in the case", "תוספת דרגות קידום"),
    ("the components merger supplement in the case", "תוספת איחוד רכיבים"),
    ("the 2023 shekel supplement of a full position", "תוספת שקלית 2023"),
    ("the combined salary of a full position", "השכר המשולב למשרה מלאה"),
    ("the pedagogical coordinator's allowance rate", "גמול רכז פדגוגי"),
    ("the mentor's allowance rate", "גמול חונך"),
    ("the junior-division head's allowance", "גמול ניהול חטיבה צעירה"),
    ("the role allowances counted", "מספר גמולי התפקיד"),
]

COMPONENTS = [
    ("the combined salary", "השכר המשולב"),
    ("the 3% supplement", "תוספת 3%"),
    ("the 2008 supplement", "תוספת 2008"),
    ("the 2011 supplement", "תוספת 2011"),
    ("the 1994 teaching-agreement supplement", "תוספת הסכם הוראה 94"),
]


def _month(r: random.Random) -> date:
    return date(r.randint(2014, 2026), r.randint(1, 12), 1)


def _salary(r: random.Random) -> float:
    return round(r.uniform(6_000, 16_000), 2)


SALARY_FIELDS = [
    Field("the salary month", "date", _month, date(2026, 12, 1), show="month"),
    e("employer", ["employed by the State", "employed by a local authority", "employed by another owning body"],
      show="employer"),
    b("paid by the Ofek Hadash tables", True, show="Ofek Hadash"),
    b("in post-primary education", False, show="post-primary"),
    b("in the upper division", False, show="upper division"),
    b("represented by the secondary teachers' organisation", False, 0.3, show="secondary teachers' org."),
    b("in a population whose 5% step was put off", False, 0.15, show="5% step put off"),
    Field("combined salary today", "num", _salary, 10_000, show="combined salary today"),
    Field("salary ratio to December 2007", "num", lambda r: round(r.uniform(1.25, 1.6), 3), 1.4,
          show="today ÷ Dec 2007"),
    Field("position fraction", "num", lambda r: r.choice([0.5, 0.67, 0.75, 0.8, 1, 1, 1, 1.1, 1.2]), 1,
          show="position"),
    e("the kind of school", ["another school", "a recognised unofficial special-education school",
                             "a Ma'ayan HaChinuch HaTorani or Chinuch Atzmai primary school",
                             "a recognised unofficial special-education kindergarten",
                             "an official junior high of a six-year school"],
      weights=[6, 1, 1, 1, 1], show="school"),
    b("holds the pedagogical coordinator's role", False, 0.2, show="ped. coordinator"),
    Field("the interns the teacher mentors", "int", lambda r: r.choice([0, 0, 0, 1, 2, 3, 4, 5, 6]), 0,
          show="interns mentored"),
    b("heads the junior division", False, 0.15, show="heads junior div."),
    b("coordinates a grade", False, 0.2, show="grade coordinator"),
    b("is a deputy", False, 0.1, show="deputy"),
    b("heads a kindergarten", False, 0.1, show="heads kindergarten"),
    i("the classes in each grade", 1, 8, 4, show="classes per grade"),
    b("a further role approved by the district manager", False, 0.2, show="3rd role approved"),
    e("the post in the reform", ["a teacher in the tables", "a principal in the tables",
                                 "an adjacent junior-high principal in the tables", "a first deputy in the tables"],
      weights=[8, 1, 1, 1], show="post"),
    e("the education", ["with a first degree", "with a second degree", "with a doctorate",
                        "non-academic of senior rank", "non-academic of certified rank",
                        "non-academic and uncertified"], weights=[5, 4, 1, 1, 1, 1], show="education"),
    i("the seniority the tables count", 1, 36, 10, show="seniority"),
    Field("the grade in the tables", "num", lambda r: r.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 1.5, 2.5]), 5,
          show="grade"),
    i("the school's complexity level", 1, 8, 1, show="complexity"),
    # an upper-division teacher's (MMS-975); no rule reads them elsewhere
    e("the Oz reform of the case", ["the Oz reform in full", "off the Oz reform", "the Oz reform in part"],
      simplest="off the Oz reform", weights=[5, 4, 1], show="Oz LaTmura"),
    b("an upper-division principal in the case", False, 0.1, show="upper-div. principal"),
    i("the promotion grades of the case", 0, 4, 0, show="promotion grades"),
]

ROLE_FLAGS = ["holds the pedagogical coordinator's role", "heads the junior division",
              "coordinates a grade", "is a deputy", "heads a kindergarten"]


def case_facts(c: dict, view: str) -> list[tuple[str, Any, str]]:
    """The `teaching case` fields for a drawn salary case, asking `view`:
    (field, value, kind), rendered to L4 below and to JSON for MCP mode."""
    today = Fraction(c["combined salary today"]).limit_denominator(100)
    ratio = Fraction(c["salary ratio to December 2007"]).limit_denominator(1000)
    dec07 = round(float(today / ratio), 2)
    s01 = round(float(today) * 0.03, 2)
    s01_07 = round(dec07 * 0.03, 2)
    s08 = round((float(today) + s01) * 0.05, 2)
    roles = sum(1 for k in ROLE_FLAGS if c[k]) + (1 if c["the interns the teacher mentors"] else 0)
    v = {
        "the salary month": (c["the salary month"], "date"),
        "employer": (c["employer"], "enum"),
        "in post-primary education": (c["in post-primary education"], "bool"),
        "in the upper division": (c["in the upper division"], "bool"),
        "represented by the secondary teachers' organisation": (c["represented by the secondary teachers' organisation"], "bool"),
        "in a population whose 5% step was put off": (c["in a population whose 5% step was put off"], "bool"),
        "combined salary today": (c["combined salary today"], "num"),
        "supplement 2001 today": (s01, "num"),
        "supplement 2008 today": (s08, "num"),
        "combined salary in December 2007": (dec07, "num"),
        "supplement 2001 in December 2007": (s01_07, "num"),
        "the kind of school": (c["the kind of school"], "enum"),
        "holds the pedagogical coordinator's role": (c["holds the pedagogical coordinator's role"], "bool"),
        "the interns the teacher mentors": (c["the interns the teacher mentors"], "int"),
        "heads the junior division": (c["heads the junior division"], "bool"),
        "coordinates a grade": (c["coordinates a grade"], "bool"),
        "is a deputy": (c["is a deputy"], "bool"),
        "heads a kindergarten": (c["heads a kindergarten"], "bool"),
        "the classes in each grade": (c["the classes in each grade"], "int"),
        "the roles the teacher holds": (roles, "int"),
        "a further role approved by the district manager": (c["a further role approved by the district manager"], "bool"),
        "paid by the Ofek Hadash tables": (c["paid by the Ofek Hadash tables"], "bool"),
        "the post in the reform": (c["the post in the reform"], "enum"),
        "the education": (c["the education"], "enum"),
        "the seniority the tables count": (c["the seniority the tables count"], "int"),
        "the grade in the tables": (c["the grade in the tables"], "num"),
        "the school's complexity level": (c["the school's complexity level"], "int"),
        "the grade on 31.8.2016": (0, "num"),
        "the seniority the tables counted on 1.9.2016": (0, "int"),
        "in a supervision or headquarters role": (False, "bool"),
        "the Oz reform of the case": (c["the Oz reform of the case"], "enum"),
        "an upper-division principal in the case": (c["an upper-division principal in the case"], "bool"),
        "the promotion grades of the case": (c["the promotion grades of the case"], "int"),
        "the instruments asked": (view, "enum"),
    }
    return [(k, x, kind) for k, (x, kind) in v.items()]


def teaching_case(c: dict, view: str) -> str:
    """The L4 `teaching case` for a drawn salary case, asking `view`."""
    body = "\n".join(f"        `{k}` IS {lit(x, kind)}" for k, x, kind in case_facts(c, view))
    return f"`teaching case` WITH\n{body}"


def json_value(value: Any, kind: str) -> Any:
    """A fact as a JSON argument: a date as ISO, an enum by its name, a
    number as a number."""
    if kind == "date":
        return value.isoformat()
    if kind in ("int", "num"):
        q = Fraction(value).limit_denominator(10_000)
        return q.numerator if q.denominator == 1 else float(q)
    return value


def teaching_case_json(c: dict, view: str) -> dict:
    return {k: json_value(x, kind) for k, x, kind in case_facts(c, view)}


def salary_month(c: dict) -> str:
    principal = c["the post in the reform"] != "a teacher in the tables" and c["paid by the Ofek Hadash tables"]
    return ("`salary month` WITH\n"
            f"        `month` IS {lit(c['the salary month'], 'date')}\n"
            f"        `full-position combined salary` IS {lit(c['combined salary today'], 'num')}\n"
            f"        `position fraction of the month` IS {lit(c['position fraction'], 'num')}\n"
            f"        `is a principal` IS {lit(principal, 'bool')}\n"
            f"        `in a population whose 5% step was postponed` IS {lit(c['in a population whose 5% step was put off'], 'bool')}\n"
            f"        `1994 supplement per full position` IS 0")


def salary_prelude(k: int, c: dict) -> str:
    return (f"GIVEN v IS A `which instruments`\nGIVETH A `teaching case`\n"
            f"DECIDE `fuzz case {k} asking` v IS\n    {teaching_case(c, 'X').replace('`X`', 'v')}\n\n"
            f"`fuzz month {k}` MEANS\n    {salary_month(c)}\n")


def _view_sources(call: Callable[[str], str]) -> list[Source]:
    """The root's five views of one salary question. `call(view)` is the
    expression with `{k}` where the case's index in the file goes."""
    return [Source(key, label, coll, "root", (lambda c, view=view: call(view)),
                   who="as the root weighs them" if key == "all" else f"the {label} alone",
                   governs=(key == "all"))
            for key, view, coll, label in VIEWS]


def salary_questions() -> list[Question]:
    qs: list[Question] = []
    for item, heb in PAY_ITEMS:
        qs.append(Question(
            key=pay_key(item),
            area="salary", title=item, hebrew=heb,
            unit="₪ / rate / count", fields=SALARY_FIELDS, shared=True,
            sources=_view_sources(lambda view, item=item:
                                  f"`pay item amount` `{item}` (`fuzz case {{k}} asking` `{view}`)"),
            prelude=salary_prelude))
    for comp, heb in COMPONENTS:
        qs.append(Question(
            key="component:" + comp.removeprefix("the ").replace(" ", "-")[:24],
            area="salary", title=f"salary component: {comp}", hebrew=heb, unit="₪",
            fields=SALARY_FIELDS, shared=True,
            sources=_view_sources(lambda view, comp=comp:
                                  f"`the salary component the law answers` `{comp}` (`fuzz case {{k}} asking` `{view}`) `fuzz month {{k}}`"),
            prelude=salary_prelude, derived=True,
            note="No answer (—) where the asked collection does not speak for the component; "
                 "`salary component amount` would put §1.1's own figure there instead."))
    qs.append(folded_bundle(qs))
    qs.append(Question(
        key="monthly-salary", area="salary", title="the month's salary by the law", hebrew="השכר החודשי",
        unit="₪", fields=SALARY_FIELDS, shared=True,
        sources=_view_sources(lambda view:
                              f"`the month's salary the law gives` (`fuzz case {{k}} asking` `{view}`) `fuzz month {{k}}` EMPTY"),
        prelude=salary_prelude, derived=True,
        note="No percentage allowances held; role allowances follow the roles the case holds. Built from "
             "the components, so it repeats their disagreements. No answer (—) where the table in force "
             "prints no cell for the case (a principal at a grade his table has not)."))
    return qs


# The supplements the Ofek Hadash tables fold into the conversion salary
# (convention instruments.converted-supplements, base agreement §44(ב)(1)),
# and the 2011 supplement the 2011-13 agreements put into the tables: for a
# teacher paid by the tables the agreements pay none of them beside the table,
# while takanon §1.1 pays each on top of the combined salary. Compared one by
# one that is three differences of one fact; for such a teacher they are
# compared together, as one figure (the client, 18.12.2026: "Just 1"). The
# combined salary itself stays out of the figure: the takanon sets none of
# its own, so a side's combined salary would be the case's input on one side
# and the tables' on the other, two draws the fuzz makes apart.
FOLDED = ("the 3% supplement of 2001", "the 2008 public-sector supplement", "the 2011 public-sector supplement")


def pay_key(item: str) -> str:
    return "pay:" + item.removeprefix("the ").split(" of ")[0].replace(" ", "-")[:28]


def paid_by_the_tables(c: dict) -> bool:
    return bool(c.get("paid by the Ofek Hadash tables"))


def folded_bundle(qs: list[Question]) -> Question:
    """The folded supplements as one figure, for a teacher paid by the Ofek
    Hadash tables; each part's question leaves those cases to it."""
    parts = tuple(pay_key(item) for item in FOLDED)
    for q in qs:
        if q.key in parts:
            q.elsewhere = paid_by_the_tables
            q.elsewhere_note = "a teacher paid by the Ofek Hadash tables: compared in the folded supplements together"
    return Question(
        key="bundle:folded-supplements", area="salary",
        title="the 3%, 2008 and 2011 supplements together, for a teacher paid by the Ofek Hadash tables",
        hebrew="תוספות 2001, 2008 ו־2011 יחד", unit="₪", fields=SALARY_FIELDS,
        sources=_view_sources(lambda view: ""), parts=parts,
        elsewhere=lambda c: not paid_by_the_tables(c),
        elsewhere_note="not paid by the Ofek Hadash tables: compared supplement by supplement",
        note="The sum of each side's answers on the three supplements, where it answers any. The tables fold "
             "them in, so the agreements' sum is 0; the takanon's is 12.32% of the combined salary.")


# ------------------------------------------------- rights and obligations

T = "takanon"
A = "agreement"
C = "circular"
S = "statute"


def src(key, label, coll, module, expr, who="all teaching employees", extra=()) -> Source:
    return Source(key, label, coll, module, expr, who, extra=tuple(extra))


def L(c: dict, name: str, kind: str = "num") -> str:
    return lit(c[name], kind)


AGE = i("age", 40, 70, 45, show="age")
EXISTING = b("existing teacher", True, 0.7, show="existing")

age_hours = Question(
    key="age-hours", area="right", title="weekly hours taken off for age (full position)",
    hebrew="שעות גיל", unit="hours a week", fields=[AGE, EXISTING],
    note="The age is the age on 31 December of the school year. Base agreement §26 is the sum of its frontal and individual hours.",
    sources=[
        src("tak117", "takanon §1.17", T, "takanon-1-17",
            lambda c: f"`age reduction in weekly hours` {L(c, 'age')}"),
        src("tak123", "takanon §1.23", T, "takanon-1-23",
            lambda c: f"`age hours` (`a checked age case` {L(c, 'age')} 36 36 FALSE FALSE FALSE FALSE FALSE FALSE)"),
        src("tak11", "takanon §11", T, "11",
            lambda c: f"`age reduction of takanon §11` {R('training-institution teacher', {'base for the layer': '36', 'age': L(c, 'age')})}",
            "training institutions"),
        src("base26", "base agreement §26", A, "base-agreement-26",
            lambda c: (f"(`the age hours` {L(c, 'existing teacher', 'bool')} TRUE {L(c, 'age')})'s `frontal hours off` PLUS "
                       f"(`the age hours` {L(c, 'existing teacher', 'bool')} TRUE {L(c, 'age')})'s `individual hours off`"),
            "Ofek Hadash, primary and junior high"),
        src("hascam", "completion agreement 29.2.2012", A, "2012-02-29_ofek-hadash_amendment_hascam-hashlama",
            lambda c: f"`a kindergarten teacher's age-hours reduction` {L(c, 'existing teacher', 'bool')} {L(c, 'age')}",
            "Ofek Hadash kindergartens"),
        src("tashag5", 'circular tashag/5', C, "2012-13_tashag_05",
            lambda c: f"`age hours off the base of circular תשע\"ג/5` `a teacher in circular תשע\"ג/5` 24 {L(c, 'age')}",
            "Oz LaTmura upper division"),
        src("tashpag1", 'circular tashpag/1', C, "2022-23_tashpag_01",
            lambda c: f"`the age-hours reduction of circular תשפ\"ג/1` {L(c, 'age')} {L(c, 'existing teacher', 'bool')}",
            "recognised unofficial special-education kindergartens, 2022-23"),
        src("tashpah2", 'circular tashpah/2', C, "2024-25_tashpah_02",
            lambda c: f"`age hours for a full position` {L(c, 'age')} {L(c, 'existing teacher', 'bool')}",
            "recognised unofficial special-education kindergartens, 2024-25"),
        src("tashpo1", 'circular tashpo/1', C, "2025-26_tashpo_01",
            lambda c: f"`age hours off` {L(c, 'age')} {L(c, 'existing teacher', 'bool')}",
            "recognised unofficial special-education schools, 2025-26"),
    ])

# The year being served, the first being 1 (takanon §1.7.1, F-1.7-b): a
# whole number, as every table prints it. There is no year 0, where the 1994
# agreements' n−1 completed years would read 0 completed years as the first
# year and the takanon gives no row; and no year ten and a half, which the
# circulars' tables have no row for.
SENIORITY = i("year of seniority", 1, 40, 1, show="seniority year")

recuperation_days = Question(
    key="recuperation-days", area="right", title="recuperation (havraa) days by year of seniority",
    hebrew="ימי הבראה", unit="days", fields=[SENIORITY],
    note="The 1994 agreement counts whole years completed, so year n is n−1 completed (school year 2024). Circular tashpad/10 prints only the reduced column.",
    sources=[
        src("tak17", "takanon §1.7", T, "takanon-1-7",
            lambda c: f"`recuperation days of takanon §1.7` {L(c, 'year of seniority')}"),
        src("agr94", "agreement 19.9.1994", A, "1994-09-19_histadrut-hamorim_wage-supplements-1994",
            lambda c: f"`the havraa days the agreement of 19.9.94 gives in` 2024 {lit(max(0, c['year of seniority'] - 1), 'num')}",
            "Histadrut HaMorim teachers"),
        src("oz94", "Oz agreement 1994", A, "1994-08-31_oz-latmura_wage-supplements-1994",
            lambda c: f"`the havraa days the 1994 Oz agreement gives in` 2024 {lit(max(0, c['year of seniority'] - 1), 'num')}",
            "Oz LaTmura teachers"),
        src("tashad7", 'circular tashad/7', C, "2013-14_tashad_07",
            lambda c: f"`recuperation days of circular תשע\"ד/7` {L(c, 'year of seniority')}", "owners' teachers, 2013-14"),
        src("tashaz5", 'circular tashaz/5', C, "2016-17_tashaz_05",
            lambda c: f"`recuperation days of circular תשע\"ז/5` {L(c, 'year of seniority')}", "owners' teachers, 2016-17"),
        src("tashpag8", 'circular tashpag/8', C, "2022-23_tashpag_08",
            lambda c: f"`recuperation days of circular תשפ\"ג/8` {L(c, 'year of seniority')}", "owners' teachers, 2022-23"),
        src("tashpad10", 'circular tashpad/10 (+1)', C, "2023-24_tashpad_10",
            lambda c: f"`days after the reduction for` {L(c, 'year of seniority')} PLUS 1",
            "owners' teachers, 2023-24, reduced column plus the day taken off"),
        src("tashpah11", 'circular tashpah/11', C, "2024-25_tashpah_11",
            lambda c: f"`recuperation days before the reduction` {L(c, 'year of seniority')}", "owners' teachers, 2024-25"),
        src("tashpo7", 'circular tashpo/7', C, "2025-26_tashpo_07",
            lambda c: f"`recuperation days of circular תשפ\"ו/7` {L(c, 'year of seniority')}", "owners' teachers, 2025-26"),
    ])

CHILDREN = i("children under five", 0, 4, 1, show="children under 5")
POSITION = n("position fraction", 0.3, 1.5, 1, 0.05, show="position")


def up_to_a_full_post(c: dict) -> str:
    """The share of a position, a full one at most: the framework agreement
    (§11) and Oz §47 print one amount and say nothing of a part position or
    of more than one, so the question adds no more than a full amount."""
    return f"(min 1 {L(c, 'position fraction')})"


daycare = Question(
    key="daycare", area="right", title="day-care supplement for a mother, by children under five and position",
    hebrew="תוספת מעונות", unit="₪ a month", fields=[CHILDREN, POSITION],
    note="The base amounts of 2011 (300 and 200); the yearly index updates are left out.",
    sources=[
        src("fw2011", "framework agreement 12.1.2011", A, "2011-01-12_framework-agreement_public-sector_tosefet-2011",
            lambda c: f"`the 2011 framework day-care supplement for` {L(c, 'children under five')} 300 200 TIMES {up_to_a_full_post(c)}",
            "the public sector (it prints one amount; the share of the position is the question's)"),
        src("maonot", "agreement 10.10.2011", A, "2011-10-10_teachers_maonot-childcare-reimbursement",
            lambda c: f"`the day-care supplement of 10.10.2011 for` {L(c, 'children under five')} {L(c, 'position fraction')}",
            "State teaching employees"),
        src("oz47", "Oz founding agreement §47", A, "oz-founding-47",
            lambda c: f"`the day-care supplement for` {L(c, 'children under five')} 300 200 TIMES {up_to_a_full_post(c)}",
            "Oz LaTmura teachers (it prints one amount; the share of the position is the question's)"),
        src("tak114", "takanon §1.14", T, "takanon-1-14",
            lambda c: "`day-care supplement` " + R("day-care claimant", {
                "is a woman teaching employee who is a mother": "TRUE",
                "is a widower or divorcé whose children live with him": "FALSE",
                "children's ages in completed years": ("LIST " + ", ".join(["2"] * c["children under five"])) if c["children under five"] else "EMPTY",
                "position fraction held": L(c, "position fraction"),
                "employer gives a day-care discount": "FALSE",
                "chose the employer's discount": "FALSE",
                "full-position supplement": f"`the full-position day-care supplement of 10.10.2011 for` {L(c, 'children under five')}",
            }),
            "all teaching employees (the amount is §1.14's input: here 10.10.2011's)",
            extra=["2011-10-10_teachers_maonot-childcare-reimbursement"]),
        src("tashab5", 'circular tashab/5', C, "2011-12_tashab_05",
            lambda c: f"`the full-position daycare amount for` {L(c, 'children under five')} TIMES `the daycare position share` " + R("daycare employee", {
                "in the teaching-staff grade": "TRUE",
                "employed by an owner of secondary education": "TRUE",
                "a mother": "TRUE",
                "a widower or divorced man with the children in his custody": "FALSE",
                "entitled through section 4(א) of the Equal Employment Opportunities Law": "FALSE",
                "children under 5": L(c, "children under five"),
                "position fraction": L(c, "position fraction"),
                "entitled to salary from the employer and funded by it this month": "TRUE",
            }),
            "owners' secondary-education teachers"),
        src("sachar48", "wages circular 2011-1-48", C, "2011-08-07_sachar_2011-1-48_maonot-base",
            lambda c: f"`the full-position amount for children` {L(c, 'children under five')} TIMES `the position share paid` {L(c, 'position fraction')}",
            "the public sector (Commissioner of Wages)"),
    ])

CHILD_AGE = i("age of the child", 0, 19, 5, show="child's age")
FAMILY = [b("spouse works", True, 0.6, show="spouse works"),
          b("spouse self-employed", False, 0.15, show="spouse self-employed"),
          b("single parent", False, 0.15, show="single parent"),
          b("sole custody", False, 0.15, show="sole custody")]


def _law_family(c: dict, months: int = 12) -> str:
    return R("a parent's family under the Child Illness Law", {
        "the spouse is an employee and did not take the absence": L(c, "spouse works", "bool"),
        "the spouse is self-employed and did not leave the business for it": L(c, "spouse self-employed", "bool"),
        "the employee is the child's single parent": L(c, "single parent", "bool"),
        "the child is in the employee's sole custody": L(c, "sole custody", "bool"),
        "months with the employer": str(months),
    })


def _tak_family(c: dict) -> str:
    return (f"(`a family for the sick-pay laws` {L(c, 'spouse works', 'bool')} {L(c, 'spouse self-employed', 'bool')} "
            f"{L(c, 'single parent', 'bool')} {L(c, 'sole custody', 'bool')})")


child_illness = Question(
    key="child-illness", area="right", title="days a year off for a child's illness",
    hebrew="ימי מחלת ילד", unit="days a year", fields=[CHILD_AGE, *FAMILY],
    sources=[
        src("law", "Child Illness Law §1", S, "sick-pay-child-law",
            lambda c: f"`days a year section 1 of the Child Illness Law gives` {L(c, 'age of the child')} {_law_family(c)}",
            "every employee"),
        src("tak125", "takanon §1.25 clause 3", T, "takanon-1-25",
            lambda c: f"`days a year for a child's illness` {L(c, 'age of the child')} {_tak_family(c)}"),
    ])

child_malignant = Question(
    key="child-malignant", area="right", title="days a year off for a child's malignant illness",
    hebrew="מחלה ממארת של ילד", unit="days a year", fields=[CHILD_AGE, *FAMILY],
    note="One year with the employer, nothing charged yet.",
    sources=[
        src("law", "Child Illness Law §1א", S, "sick-pay-child-law",
            lambda c: (f"`days left a year under section 1א of the Child Illness Law` {L(c, 'age of the child')} "
                       f"`a malignant illness of the child` {_law_family(c)} 0"), "every employee"),
        src("tak125", "takanon §1.25 clause 3א", T, "takanon-1-25",
            lambda c: f"`days left for a child's malignant illness` {L(c, 'age of the child')} {_tak_family(c)}"),
    ])

sick_hours = Question(
    key="sick-hours", area="right", title="sick-day hours a year accrued",
    hebrew="שעות מחלה בשנה", unit="hours a year",
    fields=[i("position base hours", 24, 40, 30, show="base hours"),
            n("position", 0.3, 1.3, 1, 0.05, show="position"),
            e("school year", ["a year before תשע\"ב", "תשע\"ב of circular תשע\"ג/5", "תשע\"ג of circular תשע\"ג/5",
                              "תשע\"ד of circular תשע\"ג/5"], show="school year")],
    sources=[
        src("tak125", "takanon §1.25", T, "takanon-1-25",
            lambda c: "`sick-day hours of the year` " + R("sick-hours year", {
                "position base hours": L(c, "position base hours"),
                "share of a position held": L(c, "position"),
                "share of the year employed": "1",
                "hours absent from the fixed timetable": "0",
            })),
        src("tashag5", 'circular tashag/5', C, "2012-13_tashag_05",
            lambda c: f"`sick-day hours a year` {L(c, 'position base hours')} {L(c, 'position')} {L(c, 'school year', 'enum')}",
            "Oz LaTmura upper division"),
    ])

annual_leave = Question(
    key="annual-leave", area="right", title="weeks of annual leave a year (full position)",
    hebrew="שבועות חופשה שנתית", unit="weeks a year",
    fields=[i("year of work", 1, 35, 1, show="year of work"),
            i("guidance days a week", 1, 5, 5, show="guidance days")],
    note="In weeks (convention instruments.leave-days-measure): the law counts the weekly rest in its days, the "
         "takanon counts days of work. The takanon gives annual leave to guides and to ulpan teachers only.",
    sources=[
        src("law", "Annual Leave Law §3(א)", S, "annual-leave-law",
            lambda c: "`weeks of leave the law's days make` "
                      f"(`days of leave section 3(א) gives for the year` {L(c, 'year of work')})", "every employee"),
        src("tak81", "takanon §8.1", T, "takanon-8-1",
            lambda c: f"`weeks of leave a guide of so many days has` {L(c, 'guidance days a week')}",
            "guides, by their guidance days a week"),
        src("tak14", "takanon §14", T, "14",
            lambda c: "`weeks of leave an ulpan teacher has` 1", "ulpan teachers"),
    ])

notice = Question(
    key="notice", area="right", title="days of notice before a dismissal",
    hebrew="הודעה מוקדמת", unit="days",
    fields=[i("months of work", 1, 36, 1, show="months of work")],
    note="A substitute's notice in the takanon, beside the law's floor; 22 working days a month.",
    sources=[
        src("law", "Advance Notice Law §3", S, "advance-notice-law",
            lambda c: f"`days of notice section 3 gives an employee on a salary` {L(c, 'months of work')}",
            "every employee on a monthly salary"),
        src("tak65", "takanon §6.5", T, "takanon-6-5",
            lambda c: "`days of notice a substitute is owed` " + R("substitute engagement of takanon §6.5", {
                "period fixed in advance": "FALSE",
                "days worked": str(c["months of work"] * 22),
                "days in two months": "44",
            }),
            "post-primary substitutes"),
    ])

# --------------------------------------------------------------- dismissal
#
# What the termination root (l4/roots/termination-root.l4) answers of a
# dismissal, asked of the instruments it composes, each through its own
# rule, with the root's own answer beside them where it gives one.

def _termination_case(c: dict, asked: str, **facts: str) -> str:
    """The termination root's case: a tenured, salaried primary teacher of
    the State, dismissed for pedagogical reasons, with `facts` over it."""
    base = {
        "stage": "`primary in takanon §1.28`", "under the Oz agreement": "FALSE",
        "a state employee of the ministry": "TRUE", "for pedagogical reasons": "TRUE",
        "a Gadna instructor employed by the ministry": "FALSE", "in the Arab education system": "FALSE",
        "tenured": "TRUE", "on probation": "FALSE", "the council finds the work deficient": "TRUE",
        "already warned by the director-general": "TRUE", "improved in the year after the warning": "FALSE",
        "proposed by the supervision": "TRUE",
        "proposed by the principal or owner with the supervisor's consent": "FALSE",
        "a deputy principal": "FALSE", "within the school year": "FALSE",
        "day of the dismissal notice": "(DATE_FROM_DMY 31 5 2027)", "months of work completed": "120", "paid monthly": "TRUE",
        "last monthly salary": "10000", "last weekly wage": "0", "years of service": "10",
        "dismissed near the end of the first year of work": "FALSE",
        "the dismissal was proved not to dodge severance": "FALSE",
        "entitled by law to a pension from the employer": "FALSE",
        "protected": facts.pop("protected", None) or _protected({}),
        "section 9's cases": facts.pop("section_9", "EMPTY"),
        "section 9(ה) covers the treatment": facts.pop("covers", "FALSE"),
        "the instruments asked": f"`{asked}`"}
    names = {k.replace(" ", "_").replace("'", ""): k for k in base}
    return R("termination case", {**base, **{names.get(k, k): v for k, v in facts.items()}})


def _protected(facts: dict[str, str]) -> str:
    """Takanon §1.28.2.1ט's facts, none of them true but `facts`."""
    none = {"pregnant and not yet on maternity leave": "FALSE", "months with this employer": "120",
            "the minister thinks the dismissal is connected to the pregnancy": "FALSE",
            "on maternity leave": "FALSE",
            "absent after maternity leave on a doctor's certificate, up to 6 months": "FALSE",
            "within 45 days after the leave or absence": "FALSE",
            "a dismissal notice is for a date in the periods of (2)": "FALSE",
            "absent on extended leave to care for the baby": "FALSE",
            "within 45 days after the extended leave": "FALSE",
            "a dismissal notice is for a date in the periods of (3)": "FALSE",
            "absent by law for fertility treatment towards a first or second child": "FALSE",
            "within 150 days after that absence": "FALSE", "has the minister of labour's permit": "FALSE"}
    return R("protected situation", {**none, **facts})


WEIGHED = "every collection, with precedence"


def root_src(key: str, expr: Callable[[dict], str], who: str) -> Source:
    return Source(key, "the termination root (weighed)", "root", "termination-root", expr, who, governs=True)


severance = Question(
    key="severance", area="right", title="severance pay on a dismissal", hebrew="פיצויי פיטורים", unit="₪",
    fields=[n("years of service", 0.5, 38, 1, 0.5, show="years of service"),
            b("paid monthly", True, 0.7, show="paid monthly"),
            i("last pay", 1000, 20000, 10000, show="last month's salary, or week's wage")],
    note="All the service after 1.1.1964; 0 where there is no right to severance (under a year of work).",
    sources=[
        root_src("root", lambda c: "(`the dismissal under the law` " + _termination_case(
            c, WEIGHED, years_of_service=L(c, "years of service"), paid_monthly=L(c, "paid monthly", "bool"),
            last_monthly_salary=L(c, "last pay") if c["paid monthly"] else "0",
            last_weekly_wage="0" if c["paid monthly"] else L(c, "last pay")) + ")'s `severance owed`",
            "a dismissed teacher"),
        src("law", "Severance Pay Law §§1, 12", S, "severance-pay-law",
            lambda c: (f"IF `section 1 of the Severance Pay Law entitles him` {L(c, 'years of service')} FALSE 0 TRUE "
                       "THEN `severance pay under section 12` "
                       + ("`salaried, by the month or longer, under section 12` " if c["paid monthly"]
                          else "`a wage-earner, by the day or the hour, under section 12` ")
                       + (L(c, "last pay") if c["paid monthly"] else f"(2 TIMES {L(c, 'last pay')})")
                       + f" {L(c, 'years of service')} ELSE 0"), "every employee"),
        src("tak128", "takanon §1.28.2.2-3", T, "takanon-1-28",
            lambda c: ("IF `a dismissed employee is entitled to severance` " + R("service record", {
                "years of continuous work with the employer": L(c, "years of service"),
                "is a seasonal worker": "FALSE", "seasons worked in two consecutive years": "0",
                "was dismissed": "TRUE"})
                + " THEN `severance pay of takanon §1.28` " + R("severance basis", {
                    "paid monthly": L(c, "paid monthly", "bool"),
                    "last monthly salary": L(c, "last pay") if c["paid monthly"] else "0",
                    "last weekly wage": "0" if c["paid monthly"] else L(c, "last pay"),
                    "years after 1 January 1964": L(c, "years of service"),
                    "years before 1 January 1964": "0",
                    "share of the last salary for the years before 1964": "0.8"}) + " ELSE 0")),
    ])

dismissal_notice = Question(
    key="dismissal-notice", area="right", title="days of notice before a dismissal at the end of the school year",
    hebrew="הודעה מוקדמת לפיטורים בסוף שנה", unit="days",
    fields=[i("day of the notice", 1, 151, 151, show="day of the year"),
            i("months of work", 1, 36, 1, show="months of work"),
            b("paid monthly", True, 0.7, show="paid monthly")],
    note="A tenured primary teacher told by 31 May (day 151), whose work ends on 1 September: the days the takanon's "
         "deadline leaves, beside the law's floor.",
    sources=[
        src("law", "Advance Notice Law §§3-4", S, "advance-notice-law",
            lambda c: "`days of notice the Advance Notice Law asks for a dismissal` "
                      + ("`an employee on a salary, as the Advance Notice Law counts him` " if c["paid monthly"]
                         else "`an employee on a wage, as the Advance Notice Law counts him` ")
                      + L(c, "months of work"), "every employee"),
        src("tak128", "takanon §1.28.2.1ג, to 1 September", T, "termination-root",
            lambda c: "(`the dismissal under the law` " + _termination_case(
                c, "the takanon alone", day_of_the_dismissal_notice="(DATE_FROM_SERIAL (DATE_SERIAL (DATE_FROM_DMY 31 12 2026) PLUS "
                + L(c, "day of the notice") + "))",
                months_of_work_completed=L(c, "months of work"), paid_monthly=L(c, "paid monthly", "bool"))
                + ")'s `days of notice the takanon gives`", "primary and post-primary teachers on probation or tenured"),
    ])

GROUNDS = ["pregnant", "after the birth leave", "after the extended leave", "after fertility treatment"]


def _bar_facts(c: dict) -> dict[str, str]:
    """The takanon's yes-or-no facts from the days since the leave, by its
    own words: 45 days after a leave, 150 after fertility treatment."""
    g, d = GROUNDS.index(c["what protects her"]), L(c, "days since it ended")
    lasts = f"({d} LESS THAN 0)"
    within = f"({d} AT LEAST 0 AND {d} AT MOST `days after the leave or the absence (2) and (3) protect`)"
    treated = f"`(4) reaches treatment towards` {L(c, 'which child the treatment is towards')}"
    out = {"months with this employer": L(c, "months with the employer"),
           "has the minister of labour's permit": L(c, "the minister permitted it", "bool")}
    if g == 0:
        out["pregnant and not yet on maternity leave"] = "TRUE"
    elif g == 1:
        out |= {"on maternity leave": lasts, "within 45 days after the leave or absence": within}
    elif g == 2:
        out |= {"absent on extended leave to care for the baby": lasts,
                "within 45 days after the extended leave": within}
    else:
        out |= {"absent by law for fertility treatment towards a first or second child": f"({lasts} AND {treated})",
                "within 150 days after that absence": f"({d} AT LEAST 0 AND {d} AT MOST 150 AND {treated})"}
    return out


def _section_9(c: dict) -> tuple[str, str]:
    """The Women's Work Law's own case for the same facts, and whether
    §9(ה) covers the treatment (no earlier birth came of treatment)."""
    g, d = GROUNDS.index(c["what protects her"]), L(c, "days since it ended")
    days = " ".join(d if g == k else "9999" for k in (1, 2, 3))
    return (f"(`the cases under section 9` {'TRUE' if g == 0 else 'FALSE'} {days} FALSE)",
            "(`section 9(ה) covers the treatment towards a birth` 0 FALSE 0 0)")


dismissal_bar = Question(
    key="dismissal-bar", area="right", title="is the dismissal barred: pregnancy, birth, leave, fertility treatment?",
    hebrew="הגבלת פיטורים", unit="yes / no",
    fields=[e("what protects her", GROUNDS, show="ground"),
            i("days since it ended", -30, 200, 200, show="days since it ended"),
            i("months with the employer", 1, 24, 12, show="months with employer"),
            i("which child the treatment is towards", 1, 3, 1, show="child treated for"),
            b("the minister permitted it", False, 0.25, show="minister's permit")],
    note="Days below 0: the leave or the treatment still lasts. Her earlier children were born without treatment.",
    sources=[
        root_src("root", lambda c: "(`the dismissal under the law` " + _termination_case(
            c, WEIGHED, protected=_protected(_bar_facts(c)), section_9=_section_9(c)[0],
            covers=_section_9(c)[1]) + ")'s `the dismissal is barred`", "a dismissed teacher"),
        src("law", "Women's Work Law §9", S, "womens-work-law",
            lambda c: (f"`section 9 limits the dismissal` {_section_9(c)[0]} {L(c, 'months with the employer')} "
                       f"{_section_9(c)[1]} {L(c, 'the minister permitted it', 'bool')}"), "every employee"),
        src("tak128", "takanon §1.28.2.1ט", T, "takanon-1-28",
            lambda c: "`the dismissal is barred` " + _protected(_bar_facts(c))),
    ])

dismissal_proposal = Question(
    key="dismissal-proposal", area="obligation",
    title="may a warned, tenured teacher now be proposed for pedagogical dismissal?",
    hebrew="הצעה לפיטורים פדגוגיים של מורה קבוע", unit="yes / no",
    fields=[b("improved after the warning", True, 0.4, show="improved"),
            b("the supervision asks for it", False, show="supervision asks"),
            b("the principal or owner proposes it", False, show="principal or owner proposes")],
    note="Each stage has its own section of the takanon; the warning has been given.",
    sources=[
        src("tak35", "takanon §3.5ב.6", T, "takanon-3-5",
            lambda c: f"`a tenured teacher may be proposed for dismissal` {L(c, 'improved after the warning', 'bool')}",
            "primary and kindergarten teachers"),
        src("tak55", "takanon §5.5(3)(ג)", T, "takanon-5-5",
            lambda c: (f"`dismissal proceeds under the procedure` {L(c, 'improved after the warning', 'bool')} "
                       f"{L(c, 'the supervision asks for it', 'bool')}"), "middle-school teachers"),
        src("tak65", "takanon §6.5.12(א)", T, "takanon-6-5",
            lambda c: ("`dismissal of a warned permanent teacher may be proposed` "
                       f"{L(c, 'improved after the warning', 'bool')} {L(c, 'the supervision asks for it', 'bool')} "
                       f"{L(c, 'the principal or owner proposes it', 'bool')}"), "post-primary teachers"),
    ])

dismissal_last_day = Question(
    key="dismissal-last-day", area="obligation", title="the last day for a notice of dismissal, in days from 1 September",
    hebrew="היום האחרון להודעת פיטורים", unit="days",
    fields=[i("the school year begins in", 2012, 2030, 2026, show="school year from")],
    sources=[
        src("tak65", "takanon §6.5.27", T, "takanon-6-5",
            lambda c: f"`the last day to give notice of dismissal` {L(c, 'the school year begins in')}",
            "post-primary teachers"),
        src("ozh", "Oz annex ה' §ג(5)", A, "oz-founding-annex-h",
            lambda c: (f"DATE_SERIAL (`the last day for the notice of dismissal in` {L(c, 'the school year begins in')}) "
                       f"MINUS DATE_SERIAL (DATE_FROM_DMY 1 9 {L(c, 'the school year begins in')})"),
            "permanent Oz LaTmura teachers, on pedagogical grounds"),
    ])


def at_level(c: dict, rule: str) -> str:
    """The rule's figure for the level, NOTHING where its table prints none."""
    return f"`{rule}` {L(c, 'complexity level')}"


principal_hours = Question(
    key="principal-hours", area="obligation", title="a principal's frontal teaching hours, by complexity level",
    hebrew="שעות פרונטליות של מנהל", unit="hours a week",
    fields=[i("complexity level", 1, 8, 1, show="level")],
    note="Levels 5–8 exist only from 2015: the tables of 2007, 2008 and 2012-13 print levels 1–4 and give no "
         "figure for another.",
    sources=[
        src("fnd2007", "founding agreement 10.9.2007", A, "2007-09-10_ofek-hadash_reform-founding-agreement",
            lambda c: at_level(c, "a principal's frontal hours"), "Ofek Hadash principals, 2007"),
        src("base64", "base agreement §64", A, "base-agreement-64",
            lambda c: at_level(c, "a principal's frontal teaching hours"), "Ofek Hadash principals, 2008"),
        src("pp2015", "principals' pay 4.3.2015", A, "2015-03-04_ofek-hadash_principals-pay-changes",
            lambda c: at_level(c, "a principal's frontal hours from 1.9.2015"), "Ofek Hadash principals, from 1.9.2015"),
        src("tashag3", 'circular tashag/3', C, "2012-13_tashag_03",
            lambda c: at_level(c, "the principal's frontal hours of circular תשע\"ג/3"),
            "Ofek Hadash junior highs, 2012-13"),
        src("tashpad1", 'circular tashpad/1', C, "2023-24_tashpad_01",
            lambda c: at_level(c, "the principal's frontal hours of circular תשפ\"ד/1"),
            "independent primaries, 2023-24"),
    ])

mother_position = Question(
    key="mother-position", area="right", title="a mother's position (79%): is she entitled?",
    hebrew="משרת אם", unit="yes / no",
    fields=[Field("age of the youngest child", "num",
                  lambda r: r.randint(0, 16) if r.random() < 0.8 else round(r.randint(13, 15) + r.choice([0.25, 0.5, 0.75]), 2),
                  5, show="youngest child's age", lo=0, hi=16),
            n("position fraction", 0.5, 1.2, 1, 0.05, show="position")],
    sources=[
        src("base7", "base agreement §7", A, "base-agreement-7",
            lambda c: f"`a mother teacher in base agreement §7` {L(c, 'position fraction')} {L(c, 'age of the youngest child')} `a mother`",
            "Ofek Hadash"),
        src("tashpa4", 'circular tashpa/4', C, "2020-21_tashpa_04",
            lambda c: f"`has a mother's position in circular תשפ\"א/4` {L(c, 'age of the youngest child')} {L(c, 'position fraction')}",
            "recognised unofficial schools, 2020-21"),
        src("tashpag1", 'circular tashpag/1', C, "2022-23_tashpag_01",
            lambda c: f"`entitled to a mother's position in circular תשפ\"ג/1` {L(c, 'age of the youngest child')} {L(c, 'position fraction')}",
            "recognised unofficial kindergartens, 2022-23"),
        src("tashpah2", 'circular tashpah/2', C, "2024-25_tashpah_02",
            lambda c: f"`is entitled to a mother's position` {L(c, 'age of the youngest child')} {L(c, 'position fraction')}",
            "recognised unofficial kindergartens, 2024-25"),
    ])

RIGHTS = [age_hours, recuperation_days, daycare, child_illness, child_malignant, sick_hours,
          notice, principal_hours, mother_position,
          # new questions go last: the mutation check draws its planted mistakes
          # question by question, so its counts for the others stay comparable
          annual_leave, severance, dismissal_notice, dismissal_bar, dismissal_proposal, dismissal_last_day]


def all_questions() -> list[Question]:
    return salary_questions() + [by_type(q) for q in RIGHTS]
