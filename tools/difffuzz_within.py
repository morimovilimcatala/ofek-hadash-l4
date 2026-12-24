#!/usr/bin/env python3
"""Do the instruments of one document type agree with each other? (MMS-944)

    python3 tools/difffuzz_within.py                 # the rights, seed 7
    python3 tools/difffuzz_within.py --seed 11 -n 20 # another draw, more cases
    python3 tools/difffuzz_within.py --only daycare  # one question

The diff fuzz (tools/difffuzz.py) gives each document type one answer, its
latest instrument that answers, and sets the types against each other. So an
older instrument, or one that speaks to its own population, is never
compared: the Oz LaTmura circular on age hours stands behind the
special-education circular of 2025, and in the mutation check of 19.12.2026
96 of 184 planted mistakes sat behind another instrument of their type. This
is a check of its own over the same cases and the same answers (it asks the
L4 nothing more); the explorers and the one answer they show stay as they are.

The rule: on a case, every instrument of a type that answers gives the type's
common answer, unless data/difffuzz-within.toml lists it as DEPARTING. An
entry says why the instrument departs, because

  other people   it speaks to a population the others do not (its `who`), or
  replaced       a later instrument of its type replaced its rule (its date),

and pins its answer as a formula over the case's facts, in the language of
tools/difffuzz_expected.py. So a departure the law explains is not shown, and
an instrument that drifts from its own known rule is, whoever it speaks to.
Two instruments that speak to different people and print one rule are
compared: they agree today, and a difference between them is either a mistake
or a change of the law to be listed with its reason.

The common answer is the first answer, in the type's order (the latest
first), of an instrument no entry covers on the case's facts.

Rights and obligations only. The pay items' instruments are compared within
their type by the root's own gate, `unresolved contradictions` in
l4/tests/root-tests.l4, over its grid of cases: every two instruments that
disagree there have a resolution by name, or the gate is red.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz as D  # noqa: E402
import difffuzz_expected as E  # noqa: E402
import difffuzz_questions as Q  # noqa: E402

PATH = D.ROOT / "data" / "difffuzz-within.toml"
KINDS = ("other people", "replaced")


@dataclass(frozen=True, eq=False)
class Departure:
    """One instrument that departs from the others of its type: on which
    facts, why, and the answer it is known to give."""
    question: str
    source: str
    kind: str
    answer: str
    reason: str
    when: dict[str, list[Any]] = field(default_factory=dict)
    cites: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()

    def holds_for(self, case: dict) -> bool:
        return all(E._inside(case.get(k), spec) for k, spec in self.when.items())


def load(path: Path = PATH) -> tuple[Departure, ...]:
    if not path.exists():
        return ()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return tuple(Departure(question=e["question"], source=e["source"], kind=e["kind"], answer=str(e["answer"]),
                           reason=e["reason"], when=dict(e.get("when", {})), cites=tuple(e.get("cites", ())),
                           findings=tuple(e.get("findings", ())))
                 for e in data.get("departs", []))


@lru_cache(maxsize=1)
def entries() -> tuple[Departure, ...]:
    return load()


@dataclass
class Verdict:
    """What one instrument's answer comes to on one case: 'agrees',
    'departs' (as its entry says), 'differs' (nothing explains it), 'drifts'
    (it is listed, and gives another answer than the one it is known for)
    or 'error'."""
    side: Q.Source
    member: Q.Source
    verdict: str
    detail: str = ""
    entry: Departure | None = None

    @property
    def bad(self) -> bool:
        return self.verdict in ("differs", "drifts", "error")


def verdicts(q: Q.Question, case: dict, answers: dict[str, D.Answer],
             table: tuple[Departure, ...] | None = None) -> list[Verdict]:
    """Every instrument's verdict against its own type, for the types two
    instruments or more answer for; none for one that gives no answer."""
    table = entries() if table is None else table
    out: list[Verdict] = []
    for side in q.sources:
        if len(side.members) < 2:
            continue
        entry = {m.key: next((e for e in table if e.question == q.key and e.source == m.key and e.holds_for(case)),
                             None) for m in side.members}
        speaking = [m for m in side.members if m.key in answers and answers[m.key].answered]
        common = next((m for m in speaking if entry[m.key] is None), None)
        for m in side.members:
            a, e = answers.get(m.key), entry[m.key]
            if a is not None and a.error:
                out.append(Verdict(side, m, "error", f"{m.label}: {a.error[:160]}", e))
            if m not in speaking:
                continue
            if e is not None:
                want = E.evaluate(e.answer, E.facts(case))
                out.append(Verdict(side, m, "departs" if E.same(a.key, want) else "drifts",
                                   "" if E.same(a.key, want) else f"{m.label} gives {a.show()}, not its known {E._show(want)}",
                                   e))
            elif m is common or a.key == answers[common.key].key:
                out.append(Verdict(side, m, "agrees"))
            else:
                out.append(Verdict(side, m, "differs",
                                   f"{m.label} gives {a.show()} ({m.who}), and {common.label} "
                                   f"{answers[common.key].show()} ({common.who})"))
    return out


def bad(q: Q.Question, case: dict, answers: dict[str, D.Answer]) -> list[Verdict]:
    return [v for v in verdicts(q, case, answers) if v.bad]


def markdown(run: D.Run) -> str:
    """A section a question: each instrument, how often it agrees or departs
    as known, and every case nothing explains."""
    lines = [f"# Within a document type, seed {run.seed}", ""]
    for q in run.questions:
        if not any(len(s.members) > 1 for s in q.sources):
            continue
        rows = [(r, verdicts(q, r.case, r.answers)) for r in run.rows[q.key]]
        lines += [f"## {q.title} — {sum(v.bad for _, vs in rows for v in vs)} unexplained", "",
                  "| type | instrument | agrees | departs as known | unexplained | silent |", "|---|---|---|---|---|---|"]
        for side in q.sources:
            for m in side.members if len(side.members) > 1 else ():
                mine = [v for _, vs in rows for v in vs if v.member.key == m.key]
                n = {k: sum(v.verdict == k for v in mine) for k in ("agrees", "departs")}
                lines.append(f"| {side.label} | {m.label} | {n['agrees']} | {n['departs']} | "
                             f"{sum(v.bad for v in mine)} | {len(rows) - len(mine)} |")
        for r, vs in rows:
            for v in vs:
                if v.bad:
                    lines.append(f"\n- {r.cid}, {v.verdict}: {v.detail}, at "
                                 + ("; ".join(D.diff_facts(q, r.case)) or "the simplest case"))
        used = {id(v.entry): v.entry for _, vs in rows for v in vs if v.verdict == "departs"}
        lines += [""] + [f"- {next(m.label for s in q.sources for m in s.members if m.key == e.source)} "
                         f"departs ({e.kind}): {e.reason}" for e in used.values()] + [""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("-n", type=int, default=12, help="random cases a question")
    ap.add_argument("--only", default="rights", help="rights, or one question's key")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--no-bounds", dest="bounds", action="store_false",
                    help="random cases only: leave out the boundary cases `l4 coverage` finds")
    args = ap.parse_args(argv)
    D.ensure_lean()
    run = D.Run(args.seed, args.n, args.only, args.workers, bounds=args.bounds)
    run.go()
    text = markdown(run)
    path = D.OUT / f"within-{args.seed}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text)
    n = sum(len(bad(q, r.case, r.answers)) for q in run.questions for r in run.rows[q.key])
    print(f"{n} unexplained; written {path.relative_to(D.ROOT)}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
