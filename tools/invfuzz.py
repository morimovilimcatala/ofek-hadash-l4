#!/usr/bin/env python3
"""Invariant fuzzing of the L4: what should hold of every answer, on its own?

    python3 tools/invfuzz.py                  # the interactive explorer
    python3 tools/invfuzz.py --report         # no screen: tables + markdown
    python3 tools/invfuzz.py --only rights    # skip the (slow) salary root
    python3 tools/invfuzz.py --seed 11 -n 8   # another draw, more cases

The diff fuzz (tools/difffuzz.py) sets the document types against each
other. This one sets each answer against itself: it draws the same made-up
cases (tools/difffuzz_questions.py), moves one fact, and checks a property
that each instrument's answer, and each of the root's views, should keep:

  seniority   more seniority (or age, years of work, children, base hours,
              grade) never lowers what is paid or given; an older child
              never gets more days or a mother's position the younger lacks
  position    an amount the instrument pays by the position scales with it:
              a(p)·p' = a(p')·p, each side allowed its own rounding to the
              question's unit (an agora, where an amount is rounded); for
              an amount the law pays pro rata only up to a full post
              (FULL_POST_CAP), with min(p, 1) for p
  sum         the month's salary is the sum of the parts the root publishes
              (§1.1's components, the items the month adds, the allowances);
              it holds by the root's definition, and what it checks is that
              the pieces each view publishes add up to the total it publishes
  later       a later month never pays less: a drop where the instrument
              that governs changes between the two months counts too (it
              names both), unless data/invfuzz-exceptions.toml lists it
  nonneg      never negative: no amount, rate or count is below 0
  roles       what a role pays by itself does not move with the teacher's
              other roles: its amount before the cap on how many role
              allowances are paid, the role held alone against held beside
              every other. Which roles the cap then pays is a rule of its
              own, below, so the cap never shows as one role moving another
  more roles  one more role (or one more intern) never lowers what the role
              allowances come to in the month, after the cap
and the rights questions' cases include the boundary cases `l4 coverage`
finds (tools/difffuzz_bounds.py), where a step is most likely.

Only the law's one answer is checked: the root's weighed answer for the
salary, and for a right the answer the root's precedence leaves standing
among the instruments that speak. A failure names the rule, the question
and the instrument the answer came from; `m` in the explorer (or
`--shrink` in the report) walks the case back toward the simplest one, and
the change toward one step, while it keeps failing.

A failure is a lead: the law may not hold the invariant (a cap, a
threshold the text draws on purpose, a dated table). Those are listed in
data/invfuzz-exceptions.toml with the provision that says so, and shown as
EXCEPTED, not counted. What is left is a bug in the L4 or a finding.

Every answer is asked through tools/difffuzz.py's runner and shares its
answer cache (build/difffuzz/cache): the same file on the same tree is never
asked twice.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import random
import sys
import threading
import time
import tomllib
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz as D  # noqa: E402
import difffuzz_bounds as B  # noqa: E402
import difffuzz_expected as E  # noqa: E402
import difffuzz_questions as Q  # noqa: E402

ROOT = D.ROOT
OUT = ROOT / "build" / "invfuzz"
EXCEPTIONS = ROOT / "data" / "invfuzz-exceptions.toml"
LAST_MONTH = date(2026, 12, 1)


# --------------------------------------------------------- the questions

def by_title(title: str) -> Q.Question:
    return next(q for q in Q.all_questions() if q.title == title)


def _views(call: Callable[[str], str]) -> list[Q.Source]:
    return Q._view_sources(call)


CASE = "(`fuzz case {k} asking` `%s`)"
MONTH = "`fuzz month {k}`"

# The parts the root sums into the month's salary, asked as one number.
PARTS = Q.Question(
    key="helper:month-parts", area="salary", title="the parts of the month's salary", hebrew="", unit="₪",
    fields=Q.SALARY_FIELDS, shared=True, prelude=Q.salary_prelude,
    sources=_views(lambda v: (
        f"sum (map (GIVEN s YIELD `salary component amount` s {CASE % v} {MONTH}) `§1.1's components`)"
        f" PLUS `the items the month adds, in the month` {CASE % v} {MONTH}"
        f" PLUS `the doctorate supplement by the law` {CASE % v} {MONTH} EMPTY"
        f" PLUS `the percentage allowances by the law` {CASE % v} {MONTH} EMPTY"
        f" PLUS `the role allowances by the law` {CASE % v} {MONTH} EMPTY"
        f" MINUS `the pay reduction by the law` {CASE % v} {MONTH}"
        f" (`the salary before the pay reduction` {CASE % v} {MONTH} EMPTY)")))

# The month's salary before the reduction of 2025-2026 (the agreement of
# 29.6.2025), which by law pays a later month less than an earlier one: what
# "a later month never pays less" is asked of.
UNREDUCED = Q.Question(
    key="helper:unreduced-month", area="salary", title="the month's salary before the pay reduction", hebrew="",
    unit="₪", fields=Q.SALARY_FIELDS, shared=True, prelude=Q.salary_prelude,
    sources=_views(lambda v: (
        f"IF `the law gives the month no salary` {CASE % v} {MONTH} THEN NOTHING"
        f" ELSE JUST (`the salary before the pay reduction` {CASE % v} {MONTH} EMPTY)")))

MONEY_ITEMS = ["the combined salary of a full position", "the 3% supplement of 2001",
               "the 2008 public-sector supplement", "the 2011 public-sector supplement",
               "the 1994 supplement of a full position", "the Ofek 2022 supplement of a full position",
               "the 2022 shekel supplement of a full position",
               "the 2016 shekel supplement of a full position",
               "the Oz LaTmura supplement in the case",
               "the promotion-grade supplement in the case",
               "the components merger supplement in the case",
               "the 2023 shekel supplement of a full position"]


def title_question(items: list[str], key: str) -> Q.Question:
    """The titles of the instruments that govern `items` in the month, one
    string per item, as one answer."""
    lst = "LIST " + ", ".join(f"`{i}`" for i in items)
    return Q.Question(
        key=key, area="salary", title=f"who governs {key}", hebrew="", unit="", fields=Q.SALARY_FIELDS,
        shared=True, prelude=Q.salary_prelude,
        sources=_views(lambda v, lst=lst: (
            f"map (GIVEN i YIELD `the title that governs the item` i {CASE % v} {MONTH}) ({lst})")))


# The roles a case may hold, and what each pays by itself: the root's own
# amount for a role it answers, held or not and before the cap; for a role
# whose allowance the case lists among §1.1ו's, that allowance at a rate of
# ours, with the shekel minimum the law sets for the role. Asked of the law's
# one answer only. A deputy's and a kindergarten head's are one allowance
# there ("management"), and the root gives the kindergarten head's where the
# case says both, so neither is held beside the other.
COORDINATOR, MENTOR, JUNIOR = ("holds the pedagogical coordinator's role", "the interns the teacher mentors",
                               "heads the junior division")
GRADE, DEPUTY, KINDERGARTEN = "coordinates a grade", "is a deputy", "heads a kindergarten"
ROLES_HELD: dict[str, tuple[int, ...]] = {
    COORDINATOR: (True,), MENTOR: (1, 2, 3, 4, 5, 6), JUNIOR: (True,),
    GRADE: (True,), DEPUTY: (True,), KINDERGARTEN: (True,)}
NOT_BESIDE = {DEPUTY: KINDERGARTEN, KINDERGARTEN: DEPUTY}


def _law_view(call: Callable[[str], str]) -> list[Q.Source]:
    return [s for s in _views(call) if s.governs]


def _root_role(item: str) -> Callable[[str], str]:
    return lambda v: f"`the item as a percentage allowance in the month` `{item}` {CASE % v} {MONTH}"


def _listed_role(kind: str, rate: str) -> Callable[[str], str]:
    return lambda v: f"`the percentage allowance by the law` `{kind}` {rate} {CASE % v} {MONTH}"


def role_question(role: str, title: str, call: Callable[[str], str]) -> Q.Question:
    return Q.Question(key="helper:role:" + title.replace(" ", "-"), area="salary",
                      title=f"the {title}'s own allowance, before the cap", hebrew="", unit="₪",
                      fields=Q.SALARY_FIELDS, shared=True, prelude=Q.salary_prelude, sources=_law_view(call))


ROLE_QUESTIONS = {
    COORDINATOR: role_question(COORDINATOR, "pedagogical coordinator",
                               _root_role("the pedagogical coordinator's allowance rate")),
    MENTOR: role_question(MENTOR, "mentor", _root_role("the mentor's allowance rate")),
    JUNIOR: role_question(JUNIOR, "junior-division head", _root_role("the junior-division head's allowance")),
    GRADE: role_question(GRADE, "grade coordinator",
                         _listed_role("subject, laboratory, grade-level and social coordination", "0.07")),
    DEPUTY: role_question(DEPUTY, "deputy", _listed_role("management", "0.1")),
    KINDERGARTEN: role_question(KINDERGARTEN, "kindergarten head", _listed_role("management", "0.1")),
}
ROLE_OF = {q.key: role for role, q in ROLE_QUESTIONS.items()}
ROLE_TOTAL = Q.Question(
    key="helper:role-total", area="salary", title="the role allowances paid in the month, after the cap", hebrew="",
    unit="₪", fields=Q.SALARY_FIELDS, shared=True, prelude=Q.salary_prelude,
    sources=_law_view(lambda v: f"`the role allowances by the law` {CASE % v} {MONTH} EMPTY"))

TITLES = {i: title_question([i], "helper:governs:" + i) for i in MONEY_ITEMS}
ALL_TITLES = title_question(MONEY_ITEMS, "helper:governs:all")
HELPERS = [PARTS, UNREDUCED, ALL_TITLES, *TITLES.values(), *ROLE_QUESTIONS.values(), ROLE_TOTAL]


@lru_cache(maxsize=1)
def questions() -> dict[str, Q.Question]:
    out = {q.key: q for q in Q.all_questions()}
    out.update({q.key: q for q in HELPERS})
    return out


def pay(title: str) -> str:
    return next(q.key for q in Q.salary_questions() if q.title == title)


def comp(name: str) -> str:
    return next(q.key for q in Q.salary_questions() if q.title == f"salary component: {name}")


# ---------------------------------------------------------- the invariants

@dataclass(frozen=True)
class Invariant:
    key: str
    title: str
    why: str


SENIORITY = Invariant("seniority", "more seniority never lowers it",
                      "a longer service, an older age, more children or more hours only add to a right or a pay")
POSITION = Invariant("position", "scales with position",
                     "the instrument pays it by the share of a position the teacher holds")
SUM = Invariant("sum", "the month's salary is the sum of its parts",
                "the root sums §1.1's components, the items the month adds, the doctorate supplement and "
                "the allowances, less the pay reduction of 2025-2026")
LATER = Invariant("later", "a later month never pays less",
                  "pay steps down only where an instrument dates a change; the month is read before the reduction "
                  "of 2025-2026, which is one")
NONNEG = Invariant("nonneg", "never negative", "a pay, a rate, a count of days or hours is never below 0")
ROLES = Invariant("roles", "a role's pay does not move with another role",
                  "each role's allowance is set on its own; the cap on their number chooses which are paid and "
                  "changes none")
MORE_ROLES = Invariant("more-roles", "one more role never lowers it",
                       "the cap pays the highest allowances, so a further role can only add")
INVARIANTS = [SENIORITY, POSITION, SUM, LATER, NONNEG, ROLES, MORE_ROLES]
INV = {i.key: i for i in INVARIANTS}

# question key -> (fact moved, +1 where it only adds, -1 where it only takes)
MONOTONE: dict[str, list[tuple[str, int]]] = {
    "age-hours": [("age", +1)],
    "recuperation-days": [("year of seniority", +1)],
    "annual-leave": [("year of work", +1)],
    "notice": [("months of work", +1)],
    "severance": [("years of service", +1), ("last pay", +1)],
    "dismissal-notice": [("months of work", +1), ("day of the notice", -1)],
    "dismissal-bar": [("days since it ended", -1), ("months with the employer", +1)],
    "daycare": [("children under five", +1)],
    "sick-hours": [("position base hours", +1)],
    "child-illness": [("age of the child", -1)],
    "child-malignant": [("age of the child", -1)],
    "mother-position": [("age of the youngest child", -1)],
}
SALARY_MONOTONE = {"the seniority the tables count": +1, "the grade in the tables": +1}

# question key -> (fact, the sources that pay by the position (None: all), unit of rounding)
PRORATA: dict[str, tuple[str, frozenset[str] | None, Fraction]] = {
    "daycare": ("position fraction", None, Fraction(1, 100)),
    "sick-hours": ("position", None, Fraction(0)),
}
# question key -> the provisions that pay it pro rata only up to a full post,
# and the full-post amount as it stands above one: its position check
# scales with min(p, 1), so a step past a full post expects no rise
FULL_POST_CAP: dict[str, tuple[str, ...]] = {
    "daycare": ("2011-10-10_teachers_maonot-childcare-reimbursement#art_4__para_d",
                "takanon-sherut-ovdei-horaa/1.14#chp_1א___sec_1_14__hc_2__para_2"),
}
POSITIONS = [0.5, 0.75, 1, 1.25]

ROLE_FACTS = {"holds the pedagogical coordinator's role": False, "heads the junior division": False,
              "coordinates a grade": False, "is a deputy": False, "heads a kindergarten": False,
              "a further role approved by the district manager": False, "the interns the teacher mentors": 0}


def role_case(case: dict, rng: random.Random) -> dict:
    """A drawn case for the roles rules: three in four are a teacher of the
    reform in a month from 9/2023 on, when every role's allowance is in force
    with its shekel minimum (the agreement of 19.10.2022 §10); a plain draw
    lands there one time in eight. The rest are as drawn."""
    case = dict(case)
    if rng.random() < 0.75:
        case["paid by the Ofek Hadash tables"] = True
        case["the post in the reform"] = "a teacher in the tables"
        case["the salary month"] = add_months(date(2023, 9, 1), rng.randint(0, 39))
    return case


def salary_plan() -> list[tuple[Invariant, str]]:
    """(invariant, question key) for the salary questions."""
    out = [(SENIORITY, pay("the combined salary of a full position")), (SENIORITY, "monthly-salary")]
    out += [(POSITION, comp(c)) for c, _ in Q.COMPONENTS] + [(POSITION, "monthly-salary")]
    out += [(SUM, "monthly-salary")]
    out += [(LATER, pay(i)) for i in MONEY_ITEMS] + [(LATER, "monthly-salary")]
    out += [(NONNEG, pay(i)) for i in MONEY_ITEMS] + [(NONNEG, "monthly-salary")]
    out += [(ROLES, q.key) for q in ROLE_QUESTIONS.values()] + [(MORE_ROLES, ROLE_TOTAL.key)]
    return out


def rights_plan() -> list[tuple[Invariant, str]]:
    out = []
    for q in Q.all_questions():
        if q.area == "salary":
            continue
        if q.key in MONOTONE:
            out.append((SENIORITY, q.key))
        if q.key in PRORATA:
            out.append((POSITION, q.key))
        out.append((NONNEG, q.key))
    return out


# -------------------------------------------------------------- a probe

LAW_SOURCE = Q.Source("law", "result", "root", "", lambda c: "",
                      who="the answer precedence leaves standing among the instruments that speak")


# What each case a check reads is called on screen and in the report.
SHOWN = {"less": "before", "more": "after", "p": "before", "p'": "after", "earlier": "before",
         "later": "after", "earlier gov": "governs before", "later gov": "governs after",
         "alone": "this role alone", "beside": "beside the others", "fewer": "before", "one more": "after",
         "total": "month", "parts": "sum of parts", "case": "result",
         "less table": "table before", "more table": "table after", "p table": "table before",
         "p' table": "table after", "earlier table": "table before", "later table": "table after"}


def digest(case: dict) -> str:
    return hashlib.sha1(json.dumps(case, sort_keys=True, default=str).encode()).hexdigest()[:12]


def add_months(d: date, k: int) -> date:
    m = d.year * 12 + d.month - 1 + k
    return date(m // 12, m % 12 + 1, 1)


def field_of(q: Q.Question, name: str) -> Q.Field:
    return next(f for f in q.fields if f.name == name)


@dataclass
class Check:
    """One source's verdict on one probe: holds, fails, excepted,
    silent (a side has no answer), pending or error."""
    verdict: str
    detail: str = ""
    exceptions: tuple["Exception_", ...] = ()


@dataclass
class Probe:
    inv: Invariant
    qkey: str
    pid: str
    base: dict
    # seniority: (fact, step); position: p'; later: months; roles: the other
    # roles held beside it, ((fact, value), …); more-roles: (fact, value); else None
    param: Any
    origin: str = "random"     # random, coverage or edit
    shrunk: tuple[dict, Any] | None = None
    shrink_of: str | None = None  # the source the shrink kept failing
    shrinking: bool = False

    @property
    def q(self) -> Q.Question:
        return questions()[self.qkey]

    def label(self) -> str:
        if self.inv is SENIORITY:
            f, step = self.param
            return f"{field_of(self.q, f).label} {'+' if step > 0 else ''}{step}"
        if self.inv is POSITION:
            return f"position → {self.param}"
        if self.inv is ROLES:
            return "beside: " + ", ".join(_role_label(self.q, f, v) for f, v in self.param)
        if self.inv is MORE_ROLES:
            return "+ " + _role_label(self.q, *self.param)
        if self.inv is LATER:
            return f"+{self.param} month{'s' if self.param != 1 else ''}"
        return ""

    def sources(self) -> list[Q.Source]:
        """What is checked: the law's one answer, which takes every
        instrument into account (the client, 19.12.2026: one source of
        truth, never a column per document type). For a salary question
        that is the root's weighed answer; for a right, which the root does
        not weigh, the answer the root's precedence leaves standing among
        the instruments that speak (D.Row.reference: the agreement, else the
        circular, else the takanon, raised to a statute's floor)."""
        q = self.q
        if q.shared:
            return [s for s in q.sources if s.governs]
        return [LAW_SOURCE]

    def asks(self, base: dict | None = None, param: Any = None) -> dict[str, tuple[Q.Question, dict]]:
        """The cases the check reads: label -> (question, case). A check of
        the whole month moving one fact also reads the combined salary on
        each case: where the corpus lacks the period's table (a principal
        before 1.1.2015), the month stands on §1.1's own figure, the case's
        own salary, and a step across that is the fuzz's made-up case and
        not the law. Where the table in force prints no cell for the case (a
        principal at a grade his table does not print, seed 7's grade 2 to
        7), the month itself has no answer."""
        out = self._asks(base, param)
        if self.q.key == "monthly-salary" and self.inv in (SENIORITY, POSITION, LATER):
            comb = questions()[pay("the combined salary of a full position")]
            for label, (q, c) in list(out.items()):
                if q in (self.q, UNREDUCED):
                    out[f"{label} table"] = (comb, c)
        return out

    def _asks(self, base: dict | None = None, param: Any = None) -> dict[str, tuple[Q.Question, dict]]:
        base = dict(self.base if base is None else base)
        param = self.param if param is None else param
        q = self.q
        if self.inv is SENIORITY:
            name, step = param
            f = field_of(q, name)
            v = base[name]
            if f.hi is not None and v + abs(step) > f.hi:
                base[name] = v = f.hi - abs(step)
            more = dict(base)
            more[name] = v + abs(step)
            # step < 0 means the fact only takes away: `more` is still the larger fact
            return {"less": (q, base), "more": (q, more)}
        if self.inv is POSITION:
            name = PRORATA[q.key][0] if q.key in PRORATA else "position fraction"
            if q.shared and q.key == "monthly-salary":
                base.update(ROLE_FACTS)
            other = dict(base)
            other[name] = param
            return {"p": (q, base), "p'": (q, other)}
        if self.inv is SUM:
            return {"total": (q, base), "parts": (PARTS, base)}
        if self.inv is LATER:
            if add_months(base["the salary month"], param) > LAST_MONTH:
                base["the salary month"] = add_months(LAST_MONTH, -param)
            later = dict(base)
            later["the salary month"] = add_months(base["the salary month"], param)
            gov = ALL_TITLES if q.key == "monthly-salary" else TITLES[q.title]
            if q.key == "monthly-salary":
                q = UNREDUCED
            return {"earlier": (q, base), "later": (q, later), "earlier gov": (gov, base), "later gov": (gov, later)}
        if self.inv is ROLES:
            role = ROLE_OF[q.key]
            alone = {**base, **{f: _none_held(f) for f in ROLES_HELD}, role: base[role] or ROLES_HELD[role][0]}
            return {"alone": (q, alone), "beside": (q, {**alone, **dict(param)})}
        if self.inv is MORE_ROLES:
            name, value = param
            fewer = {**base, name: value - 1 if name == MENTOR else False}
            return {"fewer": (q, fewer), "one more": (q, {**base, name: value})}
        return {"case": (q, base)}

    def simplest_param(self, base: dict | None = None) -> Any:
        """Where shrinking takes the step: one unit, one month, a full position."""
        base = self.base if base is None else base
        if self.inv is SENIORITY:
            name, step = self.param
            return (name, 1 if step > 0 else -1)
        if self.inv is POSITION:
            name = PRORATA[self.qkey][0] if self.qkey in PRORATA else "position fraction"
            return 1 if base.get(name) != 1 else 0.5
        if self.inv is LATER:
            return 1
        if self.inv is ROLES:
            return self.param[:1]
        return self.param

    def fewer_params(self, param: Any) -> list[Any]:
        """The smaller steps shrinking tries besides the simplest: for the
        roles held beside this one, all but each of them."""
        if self.inv is ROLES and len(param) > 1:
            return [param[:k] + param[k + 1:] for k in range(len(param))]
        return []


def _none_held(fact: str) -> Any:
    return 0 if fact == MENTOR else False


def _role_label(q: Q.Question, fact: str, value: Any) -> str:
    return f"{field_of(q, fact).label}" + (f" {value}" if fact == MENTOR else "")


def check(probe: Probe, skey: str, got: dict[str, dict[str, D.Answer]], case: dict | None = None,
          param: Any = None) -> Check:
    """One source's verdict on a probe, from the answers each of its cases
    got (label -> source key -> Answer)."""
    inv = probe.inv
    param = probe.param if param is None else param
    labels = list(got)
    if any(skey not in got[k] for k in labels):
        return Check("pending")
    ans = {k: got[k].get(skey) for k in labels}
    if any(a is not None and a.error for a in ans.values()):
        err = next(a.error for a in ans.values() if a is not None and a.error)
        return Check("error", err[:200])
    tables = [k for k in labels if k.endswith(" table")]
    if any(not ans[k].answered for k in tables):
        return Check("silent", "no table gives a combined salary for one of the cases, so the month "
                               "stands on the case's own salary or has no answer")
    for k in tables:
        del ans[k]
    if inv is NONNEG:
        k = ans["case"].key
        if isinstance(k, Fraction) and k < 0:
            return Check("fails", f"{ans['case'].show()} is below 0")
        return Check("holds" if ans["case"].answered else "silent")
    if inv is SUM:
        t, p = ans["total"], ans["parts"]
        if not (t.answered and p.answered):
            return Check("silent")
        if t.key != p.key:
            return Check("fails", f"the month's salary {t.show()} is not the sum of its parts, {p.show()}")
        return Check("holds")
    if inv is SENIORITY:
        a, b = ans["less"], ans["more"]
        if not (a and b and a.answered and b.answered):
            return Check("silent")
        x, y = _num(a.key), _num(b.key)
        if x is None or y is None:
            return Check("silent")
        name, step = param
        if (step > 0 and y < x) or (step < 0 and y > x):
            f = field_of(probe.q, name)
            return Check("fails", f"{a.show()} → {b.show()} as {f.label} goes up")
        return Check("holds")
    if inv is POSITION:
        a, b = ans["p"], ans["p'"]
        if not (a and b and a.answered and b.answered):
            return Check("silent")
        x, y = _num(a.key), _num(b.key)
        if x is None or y is None:
            return Check("silent")
        name = PRORATA[probe.qkey][0] if probe.qkey in PRORATA else "position fraction"
        unit = PRORATA[probe.qkey][2] if probe.qkey in PRORATA else Fraction(1, 100)
        p = Fraction(str((case or probe.base)[name]))
        p2 = Fraction(str(param))
        if probe.qkey in FULL_POST_CAP:
            p, p2 = min(p, Fraction(1)), min(p2, Fraction(1))
        if abs(y * p - x * p2) > unit / 2 * (p + p2):
            want = x * p2 / p if p else None
            return Check("fails", f"{a.show()} at {float(p):g} but {b.show()} at {float(p2):g}"
                         + (f" (pro rata: {float(want):,.2f})" if want is not None else ""))
        return Check("holds")
    if inv in (ROLES, MORE_ROLES):
        a, b = (ans["alone"], ans["beside"]) if inv is ROLES else (ans["fewer"], ans["one more"])
        if inv is ROLES and a.answered != b.answered:
            return Check("fails", f"{a.show()} alone but {b.show()} beside the other roles")
        if not (a.answered and b.answered):
            return Check("silent")
        if inv is ROLES and a.key != b.key:
            return Check("fails", f"{a.show()} alone but {b.show()} beside the other roles")
        if inv is MORE_ROLES and b.key < a.key:
            return Check("fails", f"{a.show()} → {b.show()} with one more role")
        return Check("holds")
    if inv is LATER:
        a, b = ans["earlier"], ans["later"]
        if not (a and b and a.answered and b.answered):
            return Check("silent")
        x, y = _num(a.key), _num(b.key)
        if x is None or y is None or y >= x:
            return Check("holds" if x is not None and y is not None else "silent")
        g1, g2 = ans.get("earlier gov"), ans.get("later gov")
        drop = f"{a.show()} → {b.show()}"
        if g1 and g2 and g1.raw is not None and g2.raw is not None and g1.raw != g2.raw:
            return Check("fails", f"{drop}, as the governing instrument changes: {_titles(g1.raw)} → {_titles(g2.raw)}")
        who = _titles(g1.raw) if g1 and g1.raw else "the same instrument"
        return Check("fails", f"{drop} under {who}")
    raise ValueError(inv)


def _num(k: Any) -> Fraction | None:
    if isinstance(k, bool):
        return Fraction(int(k))
    return k if isinstance(k, Fraction) else None


def _titles(raw: str) -> str:
    try:
        v = json.loads(raw)
    except ValueError:
        return raw.strip('"')
    if isinstance(v, list):
        return "; ".join(x or "—" for x in v)
    return str(v)


# ----------------------------------------------------------- exceptions

@dataclass(frozen=True, eq=False)
class Exception_:
    """An invariant that does not hold by law, for one source: the facts
    it is limited to (`when`, as in data/difffuzz-expected.toml) and the
    provision that says so."""
    invariant: str
    question: str
    sources: frozenset[str]
    reason: str
    when: dict[str, list[Any]] = field(default_factory=dict)
    cites: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()

    def covers(self, inv: str, qkey: str, skey: str, case: dict) -> bool:
        return (self.invariant == inv and self.question == qkey and (not self.sources or skey in self.sources)
                and all(E._inside(case.get(k), spec) for k, spec in self.when.items()))


def load_exceptions(path: Path = EXCEPTIONS) -> tuple[Exception_, ...]:
    if not path.exists():
        return ()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return tuple(Exception_(invariant=e["invariant"], question=e["question"], sources=frozenset(e.get("sources", ())),
                            reason=e["reason"], when=dict(e.get("when", {})), cites=tuple(e.get("cites", ())),
                            findings=tuple(e.get("findings", ())))
                 for e in data.get("exception", []))


# ------------------------------------------------------------------ a run

class Run:
    """A seed's probes and the answers they read. Safe enough for a UI
    reading while workers write."""

    def __init__(self, seed: int, n: int, only: str = "all", workers: int = 3,
                 on_change: Callable[[], None] | None = None, bounds: bool = True,
                 exceptions: tuple[Exception_, ...] | None = None) -> None:
        self.seed, self.n, self.workers, self.bounds = seed, n, workers, bounds
        self.on_change = on_change or (lambda: None)
        self.exceptions = load_exceptions() if exceptions is None else exceptions
        plan = ([] if only == "rights" else salary_plan()) + ([] if only == "salary" else rights_plan())
        if only not in ("all", "salary", "rights"):
            plan = [(i, k) for i, k in salary_plan() + rights_plan() if k == only or i.key == only]
        self.plan_ = plan
        self.answers: dict[tuple[str, str], dict[str, D.Answer]] = {}
        self.law_from: dict[tuple[str, str], tuple[str, str]] = {}
        self.probes: list[Probe] = []
        self.jobs: list[D.Job] = []
        self.log: list[str] = []
        self.lock = threading.Lock()
        self.state = D.tree_state()
        self.started = time.time()
        self.phase = "planning"
        salary_cases = self.draw(Q.SALARY_FIELDS, "salary")
        drawn: dict[str, list[dict]] = {}
        for inv, qkey in plan:
            q = questions()[qkey]
            if q.shared:
                cases = salary_cases
            else:
                if qkey not in drawn:
                    d = self.draw(q.fields, qkey)
                    drawn[qkey] = d + Q.edge_cases(q.fields, d)
                cases = drawn[qkey]
            rng = random.Random(f"{seed}:{inv.key}:{qkey}")
            for k, case in enumerate(cases):
                cid = f"#{k}" if k < self.n else f"e{k - self.n}"
                self.probes += self.make(inv, qkey, case, rng, cid)

    def draw(self, fields: list[Q.Field], salt: str) -> list[dict]:
        rng = random.Random(f"{self.seed}:{salt}")
        return [{f.name: f.draw(rng) for f in fields} for _ in range(self.n)]

    def make(self, inv: Invariant, qkey: str, case: dict, rng: random.Random, cid: str,
             origin: str = "random") -> list[Probe]:
        q = questions()[qkey]
        if inv is SENIORITY:
            facts = MONOTONE.get(qkey) or list(SALARY_MONOTONE.items())
            out = []
            for name, sign in facts:
                f = field_of(q, name)
                # a count drawn whole (a year, a child, an age) steps whole: a
                # half year is a case no table has a row for
                whole = f.kind == "int" or float(case.get(name, 0)).is_integer()
                step = rng.choice([1, 1, 2, 5]) if whole else rng.choice([1, 1, 0.5])
                out.append(Probe(inv, qkey, f"{cid} {f.label}", dict(case), (name, sign * step), origin))
            return out
        if inv is POSITION:
            name = PRORATA[qkey][0] if qkey in PRORATA else "position fraction"
            f = field_of(q, name)
            choices = [p for p in POSITIONS if p != case[name] and (f.lo is None or f.lo <= p <= f.hi)]
            return [Probe(inv, qkey, cid, dict(case), rng.choice(choices), origin)]
        if inv is LATER:
            return [Probe(inv, qkey, cid, dict(case), rng.choice([1, 12]), origin)]
        if inv in (ROLES, MORE_ROLES):
            case = role_case(case, rng)
            if inv is MORE_ROLES:
                name = rng.choice(list(ROLES_HELD))
                return [Probe(inv, qkey, cid, case, (name, rng.choice(ROLES_HELD[name])), origin)]
            role = ROLE_OF[qkey]
            case[role] = rng.choice(ROLES_HELD[role])
            others = tuple((f, rng.choice(vals)) for f, vals in ROLES_HELD.items()
                           if f not in (role, NOT_BESIDE.get(role)))
            return [Probe(inv, qkey, cid, case, others, origin)]
        return [Probe(inv, qkey, cid, dict(case), None, origin)]

    def say(self, line: str) -> None:
        with self.lock:
            self.log.append(f"{time.strftime('%H:%M:%S')}  {line}")
        self.on_change()

    # -- asking

    def got(self, probe: Probe, base: dict | None = None, param: Any = None) -> dict[str, dict[str, D.Answer]]:
        out = {}
        for label, (q, c) in probe.asks(base, param).items():
            got = self.answers.get((q.key, digest(c)), {})
            if not q.shared:
                law = self.law(q, c)
                got = {LAW_SOURCE.key: law} if law is not None else {}
            out[label] = got
        return out

    def law(self, q: Q.Question, case: dict) -> D.Answer | None:
        """A right's answer by precedence, once every instrument answered;
        None while any is pending."""
        ans = dict(self.answers.get((q.key, digest(case)), {}))
        if any(m.key not in ans for m in q.asked()):
            return None
        chosen: dict[str, str] = {}
        D.by_type(q, ans, chosen)
        row = D.Row("law", case, ans, chosen=chosen)
        _, rkey, why = row.reference(q)
        if rkey is None:
            errors = [a.error for a in ans.values() if a.error]
            return D.Answer(None, errors[0]) if errors else D.Answer("NOTHING")
        self.law_from[(q.key, digest(case))] = (chosen.get(rkey, rkey), why)
        return ans[rkey]

    def governs(self, probe: Probe) -> str:
        """Which instrument the law's answer came from on the probe's first
        case, for a right."""
        q, c = next(iter(probe.asks().values()))
        if q.shared:
            return "the root's weighed answer"
        self.law(q, c)
        who, _ = self.law_from.get((q.key, digest(c)), ("", ""))
        return f"the law, from {who}" if who else "the law"

    def ask(self, asks: list[tuple[Q.Question, dict]], name: str) -> None:
        """Ask the L4 every (question, case) not answered yet: one root file
        for the salary questions, one file a module for the rest."""
        salary: dict[str, tuple[dict, set[str]]] = {}
        module: dict[str, dict[str, dict]] = {}
        for q, case in asks:
            cid = digest(case)
            if (q.key, cid) in self.answers:
                continue
            if q.shared:
                salary.setdefault(cid, (case, set()))[1].add(q.key)
            else:
                module.setdefault(q.key, {})[cid] = case
        planned: list[D.Job] = []
        if salary:
            job = D.Job(f"inv-{name}-salary", "root", ["root", "salary-root"])
            for k, cid in enumerate(sorted(salary)):
                case, keys = salary[cid]
                job.defs.append(Q.salary_prelude(k, case))
                for qkey in sorted(keys):
                    for s in questions()[qkey].sources:
                        job.evals.append(((qkey, s.key, cid), s.expr(case).replace("{k}", str(k))))
            planned.append(job)
        for qkey, cases in module.items():
            q = questions()[qkey]
            for s in q.asked():
                planned.append(D.module_job(q, s, sorted(cases.items()), f"inv-{name}-{qkey}-{s.key}"))
        self.execute(planned)

    def fill(self, answers: dict[Any, D.Answer]) -> None:
        with self.lock:
            for (qkey, skey, cid), a in answers.items():
                self.answers.setdefault((qkey, cid), {})[skey] = a

    def execute(self, planned: list[D.Job]) -> None:
        if not planned:
            return
        with self.lock:
            self.jobs += planned

        def go(job: D.Job) -> None:
            try:
                self.fill(D.run_job(job, self.state))
            except Exception as exc:  # a job's failure is its answers' error
                job.done = True
                _, tags = job.text()
                self.fill({t: D.Answer(None, repr(exc)) for t in tags})
            if job.kind == "root" and not job.cached:
                self.say(f"the salary root answered in {job.seconds / 60:.1f} min")
            self.on_change()

        heavy = [j for j in planned if j.kind == "root"]
        light = [j for j in planned if j.kind != "root"]
        with cf.ThreadPoolExecutor(1) as hx, cf.ThreadPoolExecutor(self.workers) as lx:
            futs = [hx.submit(go, j) for j in heavy] + [lx.submit(go, j) for j in light]
            for f in cf.as_completed(futs):
                f.result()

    def add_bounds(self) -> None:
        """Probes on the boundary cases `l4 coverage` finds."""
        keys = {k for _, k in self.plan_ if not questions()[k].shared}
        asked = [questions()[k] for k in keys]
        if not asked:
            return
        self.say("finding boundary cases with `l4 coverage` (cached after the first run)")

        def tick(line: str) -> None:
            self.phase = line
            self.on_change()
        found = B.boundary_cases(asked, D.LEAN_MODULES, D.CACHE, self.state, max(2, self.workers), tick)
        added = 0
        for inv, qkey in self.plan_:
            rng = random.Random(f"{self.seed}:bounds:{inv.key}:{qkey}")
            for cid, case in found.get(qkey, []):
                new = self.make(inv, qkey, case, rng, cid, "coverage")
                with self.lock:
                    self.probes += new
                added += len(new)
        self.phase = "asking"
        self.say(f"{added} tries on boundary cases added")

    def go(self) -> None:
        if self.bounds:
            self.add_bounds()
        self.say(f"seed {self.seed}: {len(self.probes)} tries of {len(self.plan_)} rules on questions")
        self.phase = "asking"
        self.ask([a for p in list(self.probes) for a in p.asks().values()], f"{self.seed}")
        fails = sum(1 for p in self.probes for c in self.checks(p).values() if c.verdict == "fails")
        self.phase = "done"
        self.say(f"done in {(time.time() - self.started) / 60:.1f} min: {fails} failing checks")

    # -- reading

    def checks(self, probe: Probe) -> dict[str, Check]:
        got = self.got(probe)
        cases = [c for _, c in probe.asks().values()]
        base = cases[0]
        out = {}
        for s in probe.sources():
            c = check(probe, s.key, got, base)
            if c.verdict == "fails":
                # an exception covers a probe where any case it asks is in its range:
                # the step from a full position to 125% reaches past the pro-rata one
                hits = tuple(x for x in self.exceptions
                             if any(x.covers(probe.inv.key, probe.qkey, s.key, cs) for cs in cases))
                if hits:
                    c = Check("excepted", c.detail, hits)
            out[s.key] = c
        return out

    def verdict(self, probe: Probe) -> str:
        v = [c.verdict for c in self.checks(probe).values()]
        for w in ("pending", "fails", "error", "excepted", "holds"):
            if w in v:
                return w
        return "silent"

    def pairs(self) -> list[tuple[Invariant, Q.Question, list[Probe]]]:
        out = []
        for inv, qkey in self.plan_:
            out.append((inv, questions()[qkey], [p for p in self.probes if p.inv is inv and p.qkey == qkey]))
        return out

    def progress(self) -> tuple[float, str]:
        jobs = list(self.jobs)
        if not jobs:
            return 0.0, self.phase
        w = [max(1.0, j.estimate or D.TIMES.estimate(j.kind, len(j.evals))) for j in jobs]
        done = sum(j.progress() * x for j, x in zip(jobs, w))
        running = [j for j in jobs if j.started and not j.done]
        left = max((j.estimate - (time.time() - j.started) for j in running), default=0)
        label = f"{sum(j.done for j in jobs)}/{len(jobs)} files"
        if running:
            label += f" · ~{max(0, left) / 60:.0f} min left" if left > 90 else f" · ~{max(0, left):.0f} s left"
        return done / sum(w), label

    def edit(self, probe: Probe, case: dict) -> Probe:
        """The same check on a case of the user's (the explorer's edit)."""
        new = replace(probe, pid=f"edit {len(self.probes)}", base=dict(case), origin="edit",
                      shrunk=None, shrink_of=None, shrinking=False)
        with self.lock:
            self.probes.append(new)
        self.on_change()
        self.ask(list(new.asks().values()), f"edit-{int(time.time())}")
        return new

    # -- shrinking

    def shrink(self, probe: Probe, skey: str | None = None, rounds: int = 12) -> tuple[dict, Any]:
        """Walk the probe's case toward the question's simplest case, and its
        step toward the smallest, while `skey` (the first failing source if
        none) goes on failing. Each round asks every one-fact step at once
        and takes them all together if that still fails, otherwise the step
        that leaves fewest facts away from the simplest case."""
        checks = self.checks(probe)
        skey = skey or next((k for k, c in checks.items() if c.verdict == "fails"), None)
        if skey is None:
            return probe.base, probe.param
        probe.shrink_of, probe.shrinking = skey, True
        self.on_change()
        q = probe.q
        simplest = q.simplest()
        cur, par = dict(probe.base), probe.param
        moved = {probe.param[0]} if probe.inv is SENIORITY else set()

        def off(c: dict) -> int:
            return sum(1 for f in q.fields if c[f.name] != simplest[f.name])

        def fails(c: dict, prm: Any) -> bool:
            asks = probe.asks(c, prm)
            base = asks[next(iter(asks))][1]
            return check(probe, skey, self.got(probe, c, prm), base, prm).verdict == "fails"

        for rnd in range(rounds):
            steps: list[tuple[dict, Any]] = []
            for f in q.fields:
                v, s0 = cur[f.name], simplest[f.name]
                if v == s0:
                    continue
                steps.append(({**cur, f.name: s0}, par))
                if f.kind in ("int", "num") and isinstance(v, (int, float)) and abs(v - s0) > 1:
                    mid = (v + s0) / 2
                    mid = round(mid) if f.kind == "int" else round(mid, 2)
                    for w in {mid, v - 1 if v > s0 else v + 1}:
                        if w not in (v, s0):
                            steps.append(({**cur, f.name: w}, par))
                if f.kind == "date" and isinstance(v, date) and v != s0:
                    for w in {add_months(v, 1 if v < s0 else -1),
                              add_months(v, ((s0.year - v.year) * 12 + s0.month - v.month) // 2)}:
                        if w not in (v, s0):
                            steps.append(({**cur, f.name: w}, par))
            sp = probe.simplest_param(cur)
            if par != sp:
                steps.append((cur, sp))
            steps += [(cur, prm) for prm in probe.fewer_params(par)]
            if not steps:
                break
            together = dict(cur)
            for c, _ in steps:
                for f in q.fields:
                    if c[f.name] != cur[f.name] and c[f.name] == simplest[f.name] and f.name not in moved:
                        together[f.name] = c[f.name]
            trial = steps + [(together, par)]
            self.ask([a for c, prm in trial for a in probe.asks(c, prm).values()],
                     f"shrink-{probe.qkey[:20]}-{rnd}-{int(time.time() * 1000)}")
            kept = [t for t in trial if fails(*t)]
            if not kept:
                break
            if fails(together, par) and (together, par) != (cur, par):
                cur = together
            else:
                cur, par = min(kept, key=lambda t: (off(t[0]), t[1] != sp,
                                                    sum(abs(float(t[0][f.name]) - float(simplest[f.name]))
                                                        for f in q.fields if f.kind in ("int", "num"))))
            probe.shrunk = (cur, par)
            self.say(f"shrinking try {probe.pid} ({probe.inv.title}, {probe.qkey}): round {rnd + 1}, {off(cur)} facts left")
            self.on_change()
            if off(cur) == 0 and par == probe.simplest_param(cur):
                break
        probe.shrunk, probe.shrinking = (cur, par), False
        self.on_change()
        return cur, par


# ------------------------------------------------------------ the report

def provision(run: Run, probe: Probe, skey: str) -> str:
    return run.governs(probe)


def counts(run: Run, probes: list[Probe]) -> dict[str, int]:
    c: dict[str, int] = {}
    for p in probes:
        for chk in run.checks(p).values():
            c[chk.verdict] = c.get(chk.verdict, 0) + 1
    return c


def markdown(run: Run) -> str:
    lines = [f"# L4 invariant fuzz, seed {run.seed}", "",
             f"{len(run.probes)} tries, tree `{run.state[:12]}`. Each try checks the law's one answer: "
             "the root's weighed answer for the salary, the answer precedence leaves standing for a right.", ""]
    for inv, q, probes in run.pairs():
        c = counts(run, probes)
        lines += [f"## {inv.title}: {q.title} — {c.get('fails', 0)} failing of "
                  f"{sum(c.values())} checks" + "".join(f", {c[k]} {k}" for k in ("excepted",) if c.get(k)), ""]
        bad = [(p, k, ch) for p in probes for k, ch in run.checks(p).items() if ch.verdict in ("fails", "error")]
        if bad:
            lines += ["| try | what changed | from | result | case |", "|---|---|---|---|---|"]
            for p, k, ch in bad[:12]:
                case, prm = p.shrunk if p.shrunk and p.shrink_of == k else (p.base, p.param)
                facts = "; ".join(D.diff_facts(q, case)) or "the simplest case"
                step = Probe(p.inv, p.qkey, p.pid, case, prm).label()
                lines.append(f"| {p.pid}{' (shrunk)' if p.shrunk and p.shrink_of == k else ''} | {step} | "
                             f"{provision(run, p, k)} | {ch.verdict}: {ch.detail} | {facts} |")
            if len(bad) > 12:
                lines.append(f"\n…and {len(bad) - 12} more.")
            lines.append("")
        ex: dict[Exception_, int] = {}
        for p in probes:
            for ch in run.checks(p).values():
                for e in ch.exceptions:
                    ex[e] = ex.get(e, 0) + 1
        for e, n in ex.items():
            lines.append(f"- excepted ×{n}: {e.reason} ({'; '.join(e.cites)})")
        if ex:
            lines.append("")
    return "\n".join(lines)


def report(args: argparse.Namespace) -> int:
    from rich.console import Console
    from rich.live import Live
    from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
    from rich.table import Table

    con = Console()
    run = Run(args.seed, args.n, args.only, args.workers, bounds=args.bounds)
    prog = Progress(TextColumn("[bold]{task.description}"), BarColumn(), TextColumn("{task.fields[label]}"),
                    TimeElapsedColumn(), console=con)
    task = prog.add_task(f"checking the L4 (seed {args.seed})", total=1.0, label="")
    stop = threading.Event()

    def tick() -> None:
        while not stop.is_set():
            p, label = run.progress()
            prog.update(task, completed=p, label=label)
            time.sleep(0.5)

    with Live(prog, console=con, refresh_per_second=4):
        threading.Thread(target=tick, daemon=True).start()
        run.go()
        if args.shrink:
            seen = set()
            for p in run.probes:
                for k, ch in run.checks(p).items():
                    if ch.verdict == "fails" and (p.inv.key, p.qkey, k) not in seen and not p.q.shared:
                        seen.add((p.inv.key, p.qkey, k))
                        run.shrink(p, k)
        stop.set()
        prog.update(task, completed=1.0, label="done")
    tbl = Table(title=f"invariants, seed {args.seed}", title_justify="left")
    for h in ("invariant", "question", "holds", "fails", "excepted", "silent", "error"):
        tbl.add_column(h, justify="left" if h in ("invariant", "question") else "right")
    for inv, q, probes in run.pairs():
        c = counts(run, probes)
        tbl.add_row(inv.key, q.title[:48], *[f"[bold red]{c[k]}[/]" if k == "fails" and c.get(k) else str(c.get(k, 0))
                                              for k in ("holds", "fails", "excepted", "silent", "error")])
    con.print(tbl)
    for inv, q, probes in run.pairs():
        for p in probes:
            for k, ch in run.checks(p).items():
                if ch.verdict == "fails":
                    case, prm = p.shrunk if p.shrunk and p.shrink_of == k else (p.base, p.param)
                    con.print(f"[red bold]✗[/] {inv.key} · {q.key} · {provision(run, p, k)} · {p.pid} "
                              f"{Probe(p.inv, p.qkey, p.pid, case, prm).label()}: {ch.detail}  "
                              f"[dim]{'; '.join(D.diff_facts(q, case))[:90]}[/]")
    md = OUT / f"report-{args.seed}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(markdown(run), encoding="utf-8")
    con.print(f"[dim]written {md.relative_to(ROOT)}[/]")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("-n", type=int, default=6, help="cases per question")
    ap.add_argument("--only", default="all",
                    help="all, salary, rights, an invariant (seniority, position, sum, later, nonneg) "
                         "or one question's key")
    ap.add_argument("--workers", type=int, default=3, help="module files run at once beside the root")
    ap.add_argument("--report", action="store_true", help="no screen: print tables, write markdown")
    ap.add_argument("--shrink", action="store_true", help="with --report: shrink each rights failure")
    ap.add_argument("--no-bounds", dest="bounds", action="store_false",
                    help="random cases only: skip the boundary cases `l4 coverage` finds")
    args = ap.parse_args(argv)
    D.ensure_lean()
    if args.report:
        return report(args)
    from invfuzz_tui import InvApp
    InvApp(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
