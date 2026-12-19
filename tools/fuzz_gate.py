#!/usr/bin/env python3
"""Both fuzzers on a fixed seed, failing on anything new (make fuzz-gate).

    python3 tools/fuzz_gate.py                 # check: exit 1 on anything new
    python3 tools/fuzz_gate.py --write         # record what is found now
    python3 tools/fuzz_gate.py --only rights   # leave out the salary root

It runs the diff fuzz (tools/difffuzz.py) and the invariant fuzz
(tools/invfuzz.py) on seed 7 with the random cases only: the boundary cases
`l4 coverage` adds come from a solver, which may pick other witnesses on
another machine, and a gate has to draw the same cases everywhere. What
they find is set against data/fuzz-known.json:

  a disagreement the diff fuzz shows, which data/difffuzz-expected.toml
  does not explain (an expected difference never counts), and
  a rule the invariant fuzz finds failing, which
  data/invfuzz-exceptions.toml does not except,

each by its question and the case's facts. Anything found that is not in
the record fails the run and is printed; something recorded that is no
longer found is printed as gone, and `--write` drops it. The record is
written by `--write` and read here, never edited by hand: a new entry in it
is a decision that the finding is known, made in the commit that writes it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz as D  # noqa: E402
import invfuzz as I  # noqa: E402

ROOT = D.ROOT
KNOWN = ROOT / "data" / "fuzz-known.json"
SEED = 7
DIFF_N = 6   # random cases a question in the diff fuzz
INV_N = 4    # in the invariant fuzz


def findings(only: str = "all", workers: int = 3) -> dict[str, str]:
    """What both fuzzers find now: key -> one line for a person."""
    D.ensure_lean()
    out: dict[str, str] = {}
    diff = D.Run(SEED, DIFF_N, only, workers, bounds=False)
    diff.go()
    for q in diff.questions:
        for r in diff.rows[q.key]:
            v = r.verdict(q)
            if v in ("disagree", "error"):
                answers = ", ".join(f"{s.label} {r.answers[s.key].show()}" for s in q.sources
                                    if s.key in r.answers and not s.governs)
                out[f"diff {q.key} {I.digest(r.case)}"] = (
                    f"diff fuzz, {q.title}: {v} ({answers}) at "
                    + ("; ".join(D.diff_facts(q, r.case)) or "the simplest case"))
    inv = I.Run(SEED, INV_N, only, workers, bounds=False)
    inv.go()
    for p in inv.probes:
        for k, c in inv.checks(p).items():
            if c.verdict in ("fails", "error"):
                out[f"inv {p.inv.key} {p.qkey} {I.digest(p.base)} {json.dumps(p.param, default=str)}"] = (
                    f"invariant fuzz, {p.inv.title}, {p.q.title}: {p.label()}, {c.verdict}: {c.detail} at "
                    + ("; ".join(D.diff_facts(p.q, p.base)) or "the simplest case"))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="record what is found now as known")
    ap.add_argument("--only", default="all", help="all, salary or rights")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args(argv)
    now = findings(args.only, args.workers)
    known: dict[str, str] = json.loads(KNOWN.read_text(encoding="utf-8"))["known"] if KNOWN.exists() else {}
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
    q = parts[1] if parts[0] == "diff" else parts[2]
    return "salary" if q.startswith(("pay:", "component:", "monthly", "helper:", "bundle:")) else "rights"


if __name__ == "__main__":
    sys.exit(main())
