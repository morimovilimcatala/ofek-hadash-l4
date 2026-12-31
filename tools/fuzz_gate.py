#!/usr/bin/env python3
"""The fuzzers on a fixed seed, failing on anything new (make fuzz-gate);
and on a random one, every night (make fuzz-nightly).

    python3 tools/fuzz_gate.py                 # check: exit 1 on anything new
    python3 tools/fuzz_gate.py --write         # record what is found now
    python3 tools/fuzz_gate.py --only rights   # leave out the salary root
    python3 tools/fuzz_gate.py --random        # a seed nobody has drawn, printed
    python3 tools/fuzz_gate.py --random --seed 4711   # that night's draw again

It runs the diff fuzz (tools/difffuzz.py), the comparison within a document
type on the same answers (tools/difffuzz_within.py) and the invariant fuzz
(tools/invfuzz.py) on seed 7 with the random cases only: the boundary cases
`l4 coverage` adds come from a solver, which may pick other witnesses on
another machine, and a gate has to draw the same cases everywhere. What
they find is set against data/fuzz-known.json:

  a disagreement the diff fuzz shows, which data/difffuzz-expected.toml
  does not explain (an expected difference never counts),
  an instrument that departs from the others of its type, which
  data/difffuzz-within.toml does not explain, and
  a rule the invariant fuzz finds failing, which
  data/invfuzz-exceptions.toml does not except,

each by its question and the case's facts. Anything found that is not in
the record fails the run and is printed; something recorded that is no
longer found is printed as gone, and `--write` drops it. The record is
written by `--write` and read here, never edited by hand: a new entry in it
is a decision that the finding is known, made in the commit that writes it.

A disagreement that turns on a reading the lawyer is to review is held in
data/fuzz-waiting.toml instead, with the issue that asks him: it is printed as
waiting and is never new, on any seed, and nothing wider than it is held.

The random draw never writes and never reads "gone". Its cases are not the
record's, so a known difference comes back there on other facts: what it
finds is new only where the record holds nothing of the same kind, meaning
the same check on the same question between the same answers' sides. Its
first and last lines print the seed, and the command that draws it again.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz as D  # noqa: E402
import difffuzz_within as W  # noqa: E402
import invfuzz as I  # noqa: E402

ROOT = D.ROOT
KNOWN = ROOT / "data" / "fuzz-known.json"
SEED = 7
DIFF_N = 6   # random cases a question in the diff fuzz
INV_N = 4    # in the invariant fuzz
RANDOM_RIGHTS_N = 25  # a night's cases a question for the rights, which are cheap


def findings(only: str = "all", workers: int = 3, seed: int = SEED, diff_n: int = DIFF_N,
             inv_n: int = INV_N) -> dict[str, str]:
    """What the fuzzers find now: key -> one line for a person."""
    D.ensure_lean()
    out: dict[str, str] = {}
    diff = D.Run(seed, diff_n, only, workers, bounds=False)
    diff.go()
    for q in diff.questions:
        for r in diff.rows[q.key]:
            at = " at " + ("; ".join(D.diff_facts(q, r.case)) or "the simplest case")
            v = r.verdict(q)
            if v in ("disagree", "error"):
                answers = ", ".join(f"{s.label} {r.answers[s.key].show()}" for s in q.sources
                                    if s.key in r.answers and not s.governs)
                held = r.waits_on(q) if v == "disagree" else None
                what = f"diff fuzz, {q.title}: {v} ({answers}){at}"
                if held:
                    what = f"{', '.join(sorted({e.issue for e in held}))}: {what}"
                out[f"{'waiting' if held else 'diff'} {q.key} {I.digest(r.case)}"] = what
            for w in W.bad(q, r.case, r.answers):
                out[f"within {q.key} {w.member.key} {I.digest(r.case)}"] = (
                    f"within the {w.side.label}, {q.title}: {w.detail}{at}")
    inv = I.Run(seed, inv_n, only, workers, bounds=False)
    inv.go()
    for p in inv.probes:
        for k, c in inv.checks(p).items():
            if c.verdict in ("fails", "error"):
                out[f"inv {p.inv.key} {p.qkey} {I.digest(p.base)} {json.dumps(p.param, default=str)}"] = (
                    f"invariant fuzz, {p.inv.title}, {p.q.title}: {p.label()}, {c.verdict}: {c.detail} at "
                    + ("; ".join(D.diff_facts(p.q, p.base)) or "the simplest case"))
    return out


def kind(key: str) -> str:
    """What a finding is about, its case left out: the check and the
    question (and the rule, or the instrument)."""
    parts = key.split()
    return " ".join(parts[:2] if parts[0] == "diff" else parts[:3])


def waiting(found: dict[str, str]) -> dict[str, str]:
    """The findings data/fuzz-waiting.toml holds: disagreements a reading the
    lawyer is to review makes. Printed with their issue, never new."""
    return {k: v for k, v in found.items() if k.startswith("waiting ")}


def random_draw(only: str, workers: int, seed: int | None) -> int:
    """One draw nobody has checked: exit 1 on a kind of finding the record
    does not hold. The rights take many more cases than the salary, whose
    every case costs a pass over the root."""
    seed = random.SystemRandom().randrange(1_000, 1_000_000) if seed is None else seed
    again = f"python3 tools/fuzz_gate.py --random --seed {seed}" + ("" if only == "all" else f" --only {only}")
    print(f"seed {seed}; draw it again with: {again}", flush=True)
    found: dict[str, str] = {}
    if only in ("all", "rights"):
        found |= findings("rights", workers, seed, RANDOM_RIGHTS_N, RANDOM_RIGHTS_N)
    if only in ("all", "salary"):
        found |= findings("salary", workers, seed)
    known = {kind(k) for k in read_known()}
    held = waiting(found)
    new = {k: v for k, v in found.items() if k not in held and kind(k) not in known}
    for k in sorted(found):
        print(f"{'NEW' if k in new else 'waiting' if k in held else 'known kind'}: {found[k]}")
    print(f"seed {seed}: {len(found)} found, {len(new)} of a kind the record does not hold")
    if new:
        print(f"draw it again with: {again}")
    return 1 if new else 0


def read_known() -> dict[str, str]:
    return json.loads(KNOWN.read_text(encoding="utf-8"))["known"] if KNOWN.exists() else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="record what is found now as known")
    ap.add_argument("--only", default="all", help="all, salary or rights")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--random", action="store_true", help="a random draw, set against the record's kinds of finding")
    ap.add_argument("--seed", type=int, default=None, help="with --random: the seed to draw, to repeat a night's")
    args = ap.parse_args(argv)
    if args.seed is not None and not args.random:
        ap.error("--seed goes with --random: the gate's own seed is fixed")
    if args.random:
        if args.write:
            ap.error("a random draw is never the record")
        return random_draw(args.only, args.workers, args.seed)
    now = findings(args.only, args.workers)
    for k, v in sorted(waiting(now).items()):
        print(f"waiting: {v}")
        del now[k]
    known = read_known()
    others: dict[str, str] = {}
    if args.only != "all":
        # a partial run speaks only for its own questions
        others = {k: v for k, v in known.items() if _area(k) != args.only}
        known = {k: v for k, v in known.items() if _area(k) == args.only}
    if args.write:
        record = {
            "about": "What tools/fuzz_gate.py finds on seed 7 that is known: written by "
                     "`python3 tools/fuzz_gate.py --write`, never by hand. A finding not listed here "
                     "fails the run.",
            "known": dict(sorted({**others, **now}.items())),
        }
        KNOWN.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"recorded {len(now)} known findings in {KNOWN.relative_to(ROOT)}")
        return 0
    new = sorted(set(now) - set(known))
    gone = sorted(set(known) - set(now))
    for k in gone:
        print(f"gone (no longer found; `--write` drops it): {known[k]}")
    for k in new:
        print(f"NEW: {now[k]}")
    print(f"{len(now)} found, {len(new)} new, {len(gone)} gone")
    return 1 if new else 0


def _area(key: str) -> str:
    """'salary' or 'rights', for a key's question."""
    parts = key.split()
    q = parts[2] if parts[0] == "inv" else parts[1]
    return "salary" if q.startswith(("pay:", "component:", "monthly", "helper:", "bundle:")) else "rights"


if __name__ == "__main__":
    sys.exit(main())
