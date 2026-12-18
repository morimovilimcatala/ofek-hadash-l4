"""The differences between document types that the law expects
(data/difffuzz-expected.toml, MMS-912).

A case in tools/difffuzz.py whose types give different answers is a
disagreement. When EVERY pair of types that differ is named by an entry
of the expected list, with the case's facts inside the entry's `when` and
the answers inside its `answers`, and where the root's weighed answer
(a salary question) is the answer of the type the entry says governs, the
case is EXPECTED instead: the fuzz shows it with the entry's reason and
does not count it as a disagreement. One pair left unexplained keeps the
whole case a disagreement.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any

PATH = Path(__file__).resolve().parent.parent / "data" / "difffuzz-expected.toml"
TYPES = ("agreement", "takanon", "circular", "statute")
GOVERNS = TYPES + ("higher", "weighed")


@dataclass(frozen=True, eq=False)  # one entry is one row of the file
class Entry:
    question: str
    between: frozenset[str]
    governs: str
    reason: str
    when: dict[str, list[Any]] = field(default_factory=dict)
    answers: dict[str, Any] = field(default_factory=dict)
    cites: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()

    def holds_for(self, case: dict) -> bool:
        return all(_inside(case.get(name), spec) for name, spec in self.when.items())

    def explains(self, a: str, b: str, by_type: dict[str, Any], weighed: Any) -> bool:
        if self.between != {a, b}:
            return False
        for t, v in self.answers.items():
            if by_type.get(t) != _value(v):
                return False
        if self.governs in TYPES and weighed is not None:
            return weighed == by_type.get(self.governs)
        return True


def _value(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return Fraction(str(v))
    return v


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


def load(path: Path = PATH) -> list[Entry]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for e in data.get("expected", []):
        out.append(Entry(question=e["question"], between=frozenset(e["between"]), governs=e["governs"],
                         reason=e["reason"], when=dict(e.get("when", {})), answers=dict(e.get("answers", {})),
                         cites=tuple(e.get("cites", ())), findings=tuple(e.get("findings", ()))))
    return out


@lru_cache(maxsize=1)
def entries() -> tuple[Entry, ...]:
    return tuple(load()) if PATH.exists() else ()


def explain(question: str, case: dict, by_type: dict[str, Any], weighed: Any = None,
            table: tuple[Entry, ...] | None = None) -> list[Entry] | None:
    """The entries that explain every pair of types whose answers differ,
    or None where a pair is left unexplained (or nothing differs).
    `by_type` maps a type to its answer's comparable key, for the types
    that answered."""
    table = entries() if table is None else table
    mine = [e for e in table if e.question == question and e.holds_for(case)]
    types = sorted(by_type)
    pairs = [(a, b) for i, a in enumerate(types) for b in types[i + 1:] if by_type[a] != by_type[b]]
    if not pairs:
        return None
    used: list[Entry] = []
    for a, b in pairs:
        hit = next((e for e in mine if e.explains(a, b, by_type, weighed)), None)
        if hit is None:
            return None
        if hit not in used:
            used.append(hit)
    return used
