"""The differences between document types that the law expects
(data/difffuzz-expected.toml, MMS-912).

A case in tools/difffuzz.py whose types give different answers is a
disagreement. It is EXPECTED instead, shown with the entry's reason and not
counted, only when every pair of types that differ is named by an entry of
the expected list and the entry passes two separate checks:

- THE SOURCES DIFFER AS KNOWN: each side the entry gives an `amounts`
  formula for answers exactly what the formula computes from the case's
  facts. A side whose answer has drifted from its instrument's known rule is
  a regression, even where the side still loses.
- THE CALCULATOR CHOSE RIGHT: on a salary question, the root's weighed
  answer is the governing side's answer, or, where `governs = "weighed"`,
  exactly what the entry's `weighed` formula computes. A missing weighed
  answer is never expected.

One pair left unexplained, or one check failed, keeps the whole case a
disagreement; `diagnose` says which.

A difference that turns on a reading the lawyer is to review is not expected.
data/fuzz-waiting.toml lists it with its issue (`waits_on`): the fuzz still
shows a disagreement, and only tools/fuzz_gate.py reads that it is known.

A formula is arithmetic over the case's facts, each named in braces as the
question's field or the salary root's `teaching case` field
(`{combined salary today}`), with numbers read exactly, `//` rounding down,
`min`, `max`,
`a if cond else b`, comparisons and `date("YYYY-MM-DD")`.
"""
from __future__ import annotations

import ast
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

import difffuzz_questions as Q

PATH = Path(__file__).resolve().parent.parent / "data" / "difffuzz-expected.toml"
TYPES = ("agreement", "takanon", "circular", "statute")
GOVERNS = TYPES + ("higher", "weighed")
WAITING = PATH.with_name("fuzz-waiting.toml")


class _NoRoot:
    def __repr__(self) -> str:
        return "NO_ROOT"


NO_ROOT = _NoRoot()  # a question the root does not weigh (a right): no calculator check


@dataclass(frozen=True, eq=False)  # one entry is one row of the file
class Entry:
    question: str
    between: frozenset[str]
    governs: str
    reason: str
    when: dict[str, list[Any]] = field(default_factory=dict)
    amounts: dict[str, str] = field(default_factory=dict)
    weighed: str | None = None
    cites: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()
    issue: str = ""  # a waiting difference's (data/fuzz-waiting.toml): who settles it, so `governs` is empty

    def holds_for(self, case: dict) -> bool:
        return all(_inside(case.get(name), spec) for name, spec in self.when.items())

    def losers(self) -> set[str]:
        """The sides whose answer does not stand, so whose amount the entry
        must pin: every side but the one that governs."""
        return set(self.between) - {self.governs}

    def source_problem(self, case: dict, by_type: dict[str, Any]) -> str | None:
        """None where every side the entry pins answers its formula."""
        env = facts(case)
        for side in sorted(self.between):
            if side in self.amounts:
                want = evaluate(self.amounts[side], env)
                if not same(by_type.get(side), want):
                    return f"the {side} answer {_show(by_type.get(side))} is not its known {_show(want)}"
        return None

    def calculator_problem(self, case: dict, by_type: dict[str, Any], weighed: Any) -> str | None:
        """None where the root's weighed answer is the one the entry says
        stands, or the question has no weighed answer."""
        if weighed is NO_ROOT:
            return None
        if weighed is None:
            return "the weighed answer is missing"
        if self.governs == "weighed":
            want = evaluate(self.weighed, facts(case))
        elif self.governs == "higher":
            want = max(by_type[s] for s in self.between)
        else:
            want = by_type.get(self.governs)
        if not same(weighed, want):
            return f"the weighed answer {_show(weighed)} is not the {self.governs} answer {_show(want)}"
        return None

    def problem(self, a: str, b: str, case: dict, by_type: dict[str, Any], weighed: Any) -> str | None:
        if self.between != {a, b}:
            return "another pair"
        return self.source_problem(case, by_type) or self.calculator_problem(case, by_type, weighed)

    def explains(self, a: str, b: str, case: dict, by_type: dict[str, Any], weighed: Any) -> bool:
        return self.problem(a, b, case, by_type, weighed) is None


# ------------------------------------------------------------ formulas

def facts(case: dict) -> dict[str, Any]:
    """The case's fields, and for a salary case the root's `teaching case`
    fields derived from them, numbers as exact fractions."""
    env = dict(case)
    try:
        env.update({k: v for k, v, _ in Q.case_facts(case, "root")})
    except KeyError:  # not a salary case
        pass
    return {k: _exact(v) for k, v in env.items()}


def _exact(v: Any) -> Any:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    return Fraction(str(v))


_BRACE = re.compile(r"\{([^{}]+)\}")
_OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
        ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
        ast.FloorDiv: lambda a, b: Fraction(a // b)}
_CMP = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b,
        ast.GtE: lambda a, b: a >= b, ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}


def same(got: Any, want: Any) -> bool:
    """The answer is the formula's. l4 prints a fraction with no finite
    decimal (26/6) as the nearest double, so such a value is held to that
    double; every other is held exactly."""
    if got == want:
        return True
    if not (isinstance(got, Fraction) and isinstance(want, Fraction)):
        return False
    d = want.denominator
    for p in (2, 5):
        while d % p == 0:
            d //= p
    return d != 1 and float(got) == float(want)


def names(formula: str) -> list[str]:
    return _BRACE.findall(formula)


def evaluate(formula: str, env: dict[str, Any]) -> Any:
    """A formula's value on the facts `env` (see the module docstring)."""
    slots = {}

    def slot(m: re.Match) -> str:
        name = f"_v{len(slots)}"
        slots[name] = env[m.group(1)]
        return name

    tree = ast.parse(_BRACE.sub(slot, formula), mode="eval")

    def ev(n: ast.AST) -> Any:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return Fraction(str(n.value))
        if isinstance(n, ast.Constant) and isinstance(n.value, (bool, str)):
            return n.value
        if isinstance(n, ast.Name) and n.id in slots:
            return slots[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not ev(n.operand)
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in _CMP:
            return _CMP[type(n.ops[0])](ev(n.left), ev(n.comparators[0]))
        if isinstance(n, ast.IfExp):
            return ev(n.body) if ev(n.test) else ev(n.orelse)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            args = [ev(a) for a in n.args]
            if n.func.id in ("min", "max") and args:
                return min(args) if n.func.id == "min" else max(args)
            if n.func.id == "date" and len(args) == 1 and isinstance(args[0], str):
                return date.fromisoformat(args[0])
        raise ValueError(f"not allowed in a formula: {ast.dump(n)}")

    return ev(tree)


def _show(v: Any) -> str:
    if isinstance(v, Fraction):
        return f"{float(v):,.4f}".rstrip("0").rstrip(".")
    return str(v)


def _inside(value: Any, spec: list[Any]) -> bool:
    """A bool or an enum's name is matched against the listed values; a
    number or a date against the [low, high] range two values give."""
    if isinstance(value, bool) or isinstance(value, str) or value is None:
        return value in spec
    if isinstance(value, date):
        lo, hi = (date.fromisoformat(s) for s in spec)
        return lo <= value <= hi
    if len(spec) == 2:
        return spec[0] <= value <= spec[1]
    return value in spec


# ------------------------------------------------------------ the list

def load(path: Path = PATH, table: str = "expected") -> list[Entry]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for e in data.get(table, []):
        out.append(Entry(question=e["question"], between=frozenset(e["between"]),
                         governs=e["governs"] if table == "expected" else "", issue=e.get("issue", ""),
                         reason=e["reason"], when=dict(e.get("when", {})),
                         amounts={k: str(v) for k, v in e.get("amounts", {}).items()},
                         weighed=None if e.get("weighed") is None else str(e["weighed"]),
                         cites=tuple(e.get("cites", ())), findings=tuple(e.get("findings", ()))))
    return out


@lru_cache(maxsize=1)
def entries() -> tuple[Entry, ...]:
    return tuple(load()) if PATH.exists() else ()


@lru_cache(maxsize=1)
def waiting() -> tuple[Entry, ...]:
    return tuple(load(WAITING, "waiting")) if WAITING.exists() else ()


def waits_on(question: str, case: dict, by_type: dict[str, Any], weighed: Any = NO_ROOT,
             table: tuple[Entry, ...] | None = None) -> list[Entry] | None:
    """The entries of data/fuzz-waiting.toml that hold every pair of types
    whose answers differ, each side at its known amount; None where a pair is
    left over. A case the root weighs is never held here: which side stands
    is open, so nothing could be said of the root's choice."""
    pairs = _pairs(by_type)
    if not pairs or weighed is not NO_ROOT:
        return None
    mine = [e for e in (waiting() if table is None else table) if e.question == question and e.holds_for(case)]
    used: list[Entry] = []
    for a, b in pairs:
        hit = next((e for e in mine if e.between == {a, b} and e.source_problem(case, by_type) is None), None)
        if hit is None:
            return None
        used.append(hit)
    return used


def _pairs(by_type: dict[str, Any]) -> list[tuple[str, str]]:
    types = sorted(by_type)
    return [(a, b) for i, a in enumerate(types) for b in types[i + 1:] if by_type[a] != by_type[b]]


def explain(question: str, case: dict, by_type: dict[str, Any], weighed: Any = NO_ROOT,
            table: tuple[Entry, ...] | None = None) -> list[Entry] | None:
    """The entries that explain every pair of types whose answers differ,
    or None where a pair is left unexplained (or nothing differs).
    `by_type` maps a type to its answer's comparable key, for the types
    that answered; `weighed` is the root's answer, None where it gave none,
    NO_ROOT for a question it does not weigh."""
    table = entries() if table is None else table
    mine = [e for e in table if e.question == question and e.holds_for(case)]
    pairs = _pairs(by_type)
    if not pairs:
        return None
    used: list[Entry] = []
    for a, b in pairs:
        hit = next((e for e in mine if e.explains(a, b, case, by_type, weighed)), None)
        if hit is None:
            return None
        if hit not in used:
            used.append(hit)
    return used


def diagnose(question: str, case: dict, by_type: dict[str, Any], weighed: Any = NO_ROOT,
             table: tuple[Entry, ...] | None = None) -> list[str]:
    """Why a case is not expected, one line per pair that an entry names
    for these facts but does not explain: the sources' amounts drifted from
    their known rule, or the calculator chose another answer. A pair no
    entry names gets no line: it is a plain disagreement."""
    table = entries() if table is None else table
    mine = [e for e in table if e.question == question and e.holds_for(case)]
    out = []
    for a, b in _pairs(by_type):
        named = [e for e in mine if e.between == {a, b}]
        if named and not any(e.explains(a, b, case, by_type, weighed) for e in named):
            out.append(f"{a} / {b}: " + "; ".join(e.problem(a, b, case, by_type, weighed) for e in named))
    return out
