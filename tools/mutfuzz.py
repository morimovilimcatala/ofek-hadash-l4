#!/usr/bin/env python3
"""Mutation check of the fuzzers: would either of them notice a mistake?

    python3 tools/mutfuzz.py                    # every rights question
    python3 tools/mutfuzz.py --only daycare     # one question
    python3 tools/mutfuzz.py -m 4 --seed 3      # fewer changes a module, another draw

It makes one small mistake at a time in a copy of an instrument's L4 (a
number one higher, a comparison that lets its bound in or keeps it out),
answers the fuzzers' own cases with the changed copy, and asks whether
the diff fuzz (tools/difffuzz.py) would now show a new disagreement, the
comparison within a document type (tools/difffuzz_within.py) an instrument
that departs from its type, or the invariant fuzz (tools/invfuzz.py) a new
failure. Each change ends as one of:

  caught by …  the diff fuzz, the within-type check, the invariant fuzz, or
               several of them
  missed       a document type's answer changed and nothing noticed
  hidden       the instrument's answer changed, but another instrument of
               its type answers first, so no type's answer moved, and the
               within-type check did not notice either
  not reached  no case the fuzzers draw reaches the changed line, though
               some value of the question's facts does
  out of reach no value of the question's facts reaches it (a value the
               question's expression fixes, a band's open end): not counted
  broken       the changed copy does not compile (not counted)

"missed", "hidden" and "not reached" are where the fuzzers are blind: the
first two need a check that would see the changed answer, the third a case
that reaches the line. Where a question root answers the question too (the
dismissal ones), it is asked again with the changed module, since it reads
it. `--without-within` counts as the check stood before the within-type
comparison. Only the rights are changed: a salary question reads the
root, which takes minutes to load, once a change.

The changes are made only in definitions the question's expression reaches
in that instrument's own module, so a line the question cannot reach is
not counted against the fuzzers. The real tree is never touched: each
change is a file in a library of its own under build/mutfuzz/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz as D  # noqa: E402
import difffuzz_questions as Q  # noqa: E402
import difffuzz_within as W  # noqa: E402
import invfuzz as I  # noqa: E402

ROOT = D.ROOT
OUT = ROOT / "build" / "mutfuzz"

# A comparison and the one it becomes: the bound let in, or kept out.
FLIP = {"AT LEAST": "GREATER THAN", "GREATER THAN": "AT LEAST",
        "AT MOST": "LESS THAN", "LESS THAN": "AT MOST"}
NUMBER = re.compile(r"(?<![\w.`'])(\d+(?:\.\d+)?)(?![\w.`'])")
NAME = re.compile(r"`([^`]+)`")


@dataclass
class Definition:
    name: str
    start: int        # first line (0-based) of the body
    end: int          # one past the last line
    uses: set[str]


@dataclass
class Mutant:
    question: str
    source: str       # the instrument's key in the question
    label: str        # the instrument, as the fuzz names it
    module: str
    line: int         # 1-based, in the module
    before: str
    after: str
    text: str = field(repr=False, default="")
    outcome: str = ""
    detail: str = ""

    def where(self) -> str:
        return f"{self.module}.l4:{self.line}"

    def what(self) -> str:
        return f"{self.before} → {self.after}"


# ------------------------------------------------------------ the module

def lean_text(module: str) -> str:
    return (D.LEAN_MODULES / f"{module}.l4").resolve().read_text(encoding="utf-8")


def definitions(text: str) -> dict[str, Definition]:
    """Each top-level definition: a DECIDE or a MEANS that starts in column
    0, with the lines indented under it."""
    lines = text.splitlines()
    out: dict[str, Definition] = {}
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"DECIDE `([^`]+)`", ln) or re.match(r"`([^`]+)`[^`]*\bMEANS\b", ln)
        if not m:
            i += 1
            continue
        j = i + 1
        while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        body = "\n".join(lines[i:j])
        out.setdefault(m.group(1), Definition(m.group(1), i, j, set(NAME.findall(body)) - {m.group(1)}))
        i = j
    return out


def reached(text: str, expr: str) -> list[Definition]:
    """The module's definitions the expression reaches, through each other."""
    defs = definitions(text)
    todo = [n for n in NAME.findall(expr) if n in defs]
    seen: dict[str, Definition] = {}
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen[n] = defs[n]
        todo += [u for u in defs[n].uses if u in defs and u not in seen]
    return sorted(seen.values(), key=lambda d: d.start)


def sites(text: str, defs: list[Definition]) -> list[tuple[int, int, int, str, str]]:
    """(line, start, end, before, after) for each change in the definitions'
    lines: a number one higher, a comparison flipped. Names, strings and
    comments are left alone."""
    lines = text.splitlines()
    out = []
    for d in defs:
        for n in range(d.start, d.end):
            ln = lines[n]
            code = ln.split("--", 1)[0]
            if code.lstrip().startswith("@"):
                continue
            # blank out names and strings, keeping the columns
            masked = re.sub(r"`[^`]*`|\"[^\"]*\"", lambda m: " " * len(m.group(0)), code)
            for k, v in FLIP.items():
                for m in re.finditer(rf"\b{k}\b", masked):
                    # "AT LEAST" is not "LESS THAN" inside "AT LEAST": the flips do not overlap
                    out.append((n, m.start(), m.end(), k, v))
            for m in NUMBER.finditer(masked):
                v = m.group(1)
                new = str(int(v) + 1) if "." not in v else str(round(float(v) * 1.1, 6))
                out.append((n, m.start(), m.end(), v, new))
    return out


def apply(text: str, site: tuple[int, int, int, str, str]) -> str:
    n, a, b, _, new = site
    lines = text.splitlines()
    lines[n] = lines[n][:a] + new + lines[n][b:]
    return "\n".join(lines) + "\n"


def sweep(q: Q.Question, cases: list[dict], limit: int = 400) -> dict[str, dict]:
    """Every whole number in each number's range, a position in steps of
    5%, every truth and choice: one fact at a time, on the simplest case
    and the first drawn ones."""
    simplest = q.simplest()
    out: dict[str, dict] = {}
    for base in [simplest, *cases[:3]]:
        for f in q.fields:
            if f.kind in ("bool", "enum"):
                vals = Q.edge_values(f)
            elif f.lo is not None and f.hi is not None:
                whole = isinstance(f.simplest, int) and not isinstance(f.simplest, bool)
                step = 1 if whole else 0.05
                n = int(round((f.hi - f.lo) / step))
                vals = [int(f.lo + k) if whole else round(f.lo + k * step, 4) for k in range(n + 1)]
            else:
                continue
            for v in vals:
                c = dict(base, **{f.name: v})
                out.setdefault(I.digest(c), c)
                if len(out) >= limit:
                    return out
    return out


# ------------------------------------------------------------- running

def library(m: Mutant) -> Path:
    """A library like build/l4-lean/modules with the module replaced by the
    changed copy: every other module a link to the real one."""
    if m.text == lean_text(m.module):
        return D.LEAN_MODULES
    key = hashlib.sha1(m.text.encode()).hexdigest()[:12]
    lib = OUT / "libs" / key
    with LIBS:
        return _build(m, lib)


LIBS = threading.Lock()


def _build(m: Mutant, lib: Path) -> Path:
    if (lib / f"{m.module}.l4").is_file():
        return lib
    tmp = lib.with_suffix(".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for f in D.LEAN_MODULES.iterdir():
        if f.name != f"{m.module}.l4":
            os.symlink(f.resolve(), tmp / f.name)
    (tmp / f"{m.module}.l4").write_text(m.text, encoding="utf-8")
    shutil.rmtree(lib, ignore_errors=True)
    tmp.rename(lib)
    return lib


def answer(m: Mutant, q: Q.Question, s: Q.Source, cases: dict[str, dict]) -> dict[str, D.Answer]:
    """The changed module's answer to each case, by its digest."""
    job = D.module_job(q, s, sorted(cases.items()), f"mut-{q.key}-{s.key}")
    text, tags = job.text()
    key = hashlib.sha256((STATE() + "\0" + m.text + "\0" + text).encode()).hexdigest()
    cached = OUT / "cache" / f"{key}.json"
    if cached.is_file():
        values = json.loads(cached.read_text())
    else:
        lib = library(m)
        src = OUT / "runs" / f"{key[:16]}.l4"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text, encoding="utf-8")
        env = dict(os.environ, JL4_LIBRARY_PATH=str(lib))
        r = subprocess.run(["l4", "run", "--json", str(src)], capture_output=True, text=True, env=env)
        values = D.by_line(r.stdout, r.stderr, text)
        if values.get("__fatal__") is None:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(values))
    fatal = values.get("__fatal__")
    line_of = [n for n, l in enumerate(text.splitlines(), 1) if l.startswith("#EVAL ")]
    out = {}
    for (_, _, cid), line in zip(tags, line_of):
        v = values.get(str(line))
        out[cid] = D.Answer(None, fatal or "no result") if v is None else D.Answer(v)
    return out


_state: list[str] = []


def STATE() -> str:
    if not _state:
        _state.append(D.tree_state())
    return _state[0]


# ---------------------------------------------------------- noticing

# What a change makes the sources answer: source -> case -> answer.
Changed = dict[str, dict[str, D.Answer]]


class Baseline:
    """One question's cases and answers as the two fuzzers see them now."""

    def __init__(self, q: Q.Question, seed: int, n: int, bounds: bool) -> None:
        self.q = q
        self.diff = D.Run(seed, n, q.key, workers=3, bounds=bounds)
        self.diff.go()
        self.inv = I.Run(seed, n, q.key, workers=3, bounds=bounds)
        self.inv.go()
        self.cases: dict[str, dict] = {}
        for r in self.diff.rows[q.key]:
            self.cases[I.digest(r.case)] = r.case
        for p in self.inv.probes:
            for qq, c in p.asks().values():
                if qq.key == q.key:
                    self.cases[I.digest(c)] = c
        self.inv_was = {id(p): {k: c.verdict for k, c in self.inv.checks(p).items()} for p in self.inv.probes}
        # each case's answers before any change, from either run
        self.before: dict[str, dict[str, D.Answer]] = {}
        for r in self.diff.rows[q.key]:
            self.before.setdefault(I.digest(r.case), {}).update(self.members(r))
        for (qk, d), ans in self.inv.answers.items():
            if qk == q.key:
                self.before.setdefault(d, {}).update(ans)

    def members(self, row: D.Row) -> dict[str, D.Answer]:
        keys = {m.key for m in self.q.asked()}
        return {k: v for k, v in row.answers.items() if k in keys}

    def sides(self, d: str, got: Changed | None = None) -> dict[str, Any]:
        """Each document type's answer to a case: its first instrument that
        answers, as the diff fuzz picks it (D.by_type); and the root's own,
        where a question root answers it."""
        ans = dict(self.before.get(d, {}))
        for skey, by_case in (got or {}).items():
            if d in by_case:
                ans[skey] = by_case[d]
        if any(m.key not in ans for m in self.q.asked()):
            return {}
        D.by_type(self.q, ans)
        return {s.key: ans[s.key].raw for s in self.q.sources if s.key in ans}

    def surfaces(self, got: Changed) -> list[str]:
        """The cases where the change reaches a document type's answer."""
        cases = {d for by_case in got.values() for d in by_case}
        return [d for d in cases if self.sides(d) and self.sides(d) != self.sides(d, got)]

    def changed_rows(self, got: Changed) -> list[tuple[D.Row, dict[str, D.Answer]]]:
        """The diff fuzz's cases the change moves an answer of, with the
        answers they now get."""
        out = []
        for r in self.diff.rows[self.q.key]:
            d, ans = I.digest(r.case), self.members(r)
            new = {k: by_case[d] for k, by_case in got.items()
                   if d in by_case and k in ans and ans[k].raw != by_case[d].raw}
            if new:
                out.append((r, {**ans, **new}))
        return out

    def diff_notices(self, got: Changed) -> list[str]:
        """The tries the diff fuzz would now show differently: a disagreement
        that appears or goes, or a disagreement it already shows that now
        shows the changed number."""
        out = []
        for r, ans in self.changed_rows(got):
            new = D.Row(r.cid, r.case, ans)
            D.by_type(self.q, new.answers, new.chosen)
            was, now = r.verdict(self.q), new.verdict(self.q)
            moved = any(new.answers.get(s.key) and r.answers.get(s.key)
                        and new.answers[s.key].raw != r.answers[s.key].raw for s in self.q.sources)
            if (was != now and "disagree" in (was, now)) or (now == "disagree" and moved):
                out.append(r.cid)
        return out

    def within_notices(self, got: Changed) -> list[str]:
        """The tries where an instrument now departs from its type."""
        out = []
        for r, ans in self.changed_rows(got):
            was = {v.member.key for v in W.bad(self.q, r.case, r.answers)}
            if any(v.member.key not in was for v in W.bad(self.q, r.case, ans)):
                out.append(r.cid)
        return out

    def inv_notices(self, got: Changed) -> list[str]:
        """The tries whose rule would now fail where it did not."""
        saved = {}
        for skey, by_case in got.items():
            for d, a in by_case.items():
                k = (self.q.key, d)
                if k in self.inv.answers and skey in self.inv.answers[k]:
                    saved.setdefault(k, self.inv.answers[k])
                    self.inv.answers[k] = dict(self.inv.answers[k], **{skey: a})
        try:
            out = []
            for p in self.inv.probes:
                was = self.inv_was[id(p)]
                for k, c in self.inv.checks(p).items():
                    if c.verdict == "fails" and was.get(k) != "fails":
                        out.append(f"{p.pid} ({p.inv.title})")
            return out
        finally:
            self.inv.answers.update(saved)


CAUGHT = "the diff fuzz", "the within-type check", "the invariant fuzz"


def outcome(diff: list, within: list, inv: list, surfaces: bool) -> str:
    by = [name for name, hits in zip(CAUGHT, (diff, within, inv)) if hits]
    return "caught by " + " and ".join(by) if by else "missed" if surfaces else "hidden"


def run(args: argparse.Namespace) -> list[Mutant]:
    D.ensure_lean()
    qs = [q for q in Q.all_questions() if q.area != "salary" and (args.only in ("all", q.key))]
    rng = random.Random(args.seed)
    mutants: list[tuple[Mutant, Baseline, Q.Source]] = []
    for q in qs:
        base = Baseline(q, args.seed, args.n, args.bounds)
        print(f"{q.key}: {len(base.cases)} cases", flush=True)
        for s in q.asked():
            try:
                text = lean_text(s.module)
            except OSError:
                continue
            defs, expr = D.render(s, q.simplest(), "x")
            here = sites(text, reached(text, "\n".join([*defs, expr])))
            for site in rng.sample(here, min(args.m, len(here))):
                mutants.append((Mutant(q.key, s.key, s.label, s.module, site[0] + 1, site[3], site[4],
                                       apply(text, site)), base, s))
    print(f"{len(mutants)} changes to try", flush=True)
    lock = threading.Lock()
    done = [0]

    def one(item: tuple[Mutant, Baseline, Q.Source]) -> None:
        m, base, s = item
        got = answer(m, base.q, s, base.cases)
        changed: Changed = {s.key: got}
        for root in base.q.sources:
            if root.governs and root is not s:  # it reads the changed module
                changed[root.key] = answer(m, base.q, root, base.cases)
        errors = [a.error for a in got.values() if a.error]
        if errors and len(errors) == len(got):
            m.outcome, m.detail = "broken", errors[0][:160]
        else:
            was = {d: base.before.get(d, {}).get(s.key) for d in got}
            moved = [d for d, a in got.items() if was[d] is not None and was[d].raw != a.raw]
            if not moved:
                # would any fact the question asks reach it? Sweep every
                # number across its whole range: a change nothing reaches is
                # out of the question's reach (a value its expression fixes,
                # a band's open end), not a gap in the fuzzers' cases
                wide = sweep(base.q, list(base.cases.values()))
                got_w = answer(m, base.q, s, wide)
                was_w = answer(Mutant(m.question, m.source, m.label, m.module, 0, "", "",
                                      lean_text(m.module)), base.q, s, wide)
                if any(was_w[d].raw != a.raw for d, a in got_w.items() if d in was_w):
                    m.outcome = "not reached"
                    d = next(d for d, a in got_w.items() if was_w[d].raw != a.raw)
                    m.detail = ("a case the fuzzers do not draw reaches it: "
                                + ("; ".join(D.diff_facts(base.q, wide[d])) or "the simplest case"))
                else:
                    m.outcome = "out of reach"
                    m.detail = "no value of the facts the question asks changes the answer"
            else:
                surfaces = bool(base.surfaces(changed))
                m.outcome = outcome(base.diff_notices(changed), base.within_notices(changed) if args.within else [],
                                    base.inv_notices(changed), surfaces)
                c = base.cases[moved[0]]
                m.detail = (f"{len(moved)} of {len(got)} answers changed, e.g. "
                            f"{was[moved[0]].show()} → {got[moved[0]].show()} at "
                            + ("; ".join(D.diff_facts(base.q, c)) or "the simplest case")
                            + ("" if surfaces else "; another instrument of its type answers first"))
        with lock:
            done[0] += 1
            print(f"[{done[0]}/{len(mutants)}] {m.where()} {m.what()}: {m.outcome}", flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(one, mutants))
    return [m for m, _, _ in mutants]


ORDER = ["missed", "hidden", "not reached", "out of reach"]


def markdown(ms: list[Mutant], seed: int) -> str:
    counted = [m for m in ms if m.outcome not in ("broken", "out of reach")]
    caught = [m for m in counted if m.outcome.startswith("caught")]
    lines = [f"# Mutation check of the fuzzers, seed {seed}", "",
             f"{len(counted)} changes, one at a time: {len(caught)} caught, "
             f"{sum(m.outcome == 'missed' for m in counted)} missed, "
             f"{sum(m.outcome == 'hidden' for m in counted)} hidden behind another instrument, "
             f"{sum(m.outcome == 'not reached' for m in counted)} not reached"
             + "".join(f" ({k} {why}, not counted)" for k, why in [
                 (sum(m.outcome == "out of reach" for m in ms), "out of reach of any fact the question asks"),
                 (sum(m.outcome == "broken" for m in ms), "did not compile")] if k)
             + ".", ""]
    by_q: dict[str, list[Mutant]] = {}
    for m in counted:
        by_q.setdefault(m.question, []).append(m)
    lines += ["| question | changes | caught | missed | hidden | not reached |", "|---|---|---|---|---|---|"]
    for qk, xs in by_q.items():
        lines.append(f"| {qk} | {len(xs)} | {sum(x.outcome.startswith('caught') for x in xs)} | "
                     f"{sum(x.outcome == 'missed' for x in xs)} | {sum(x.outcome == 'hidden' for x in xs)} | "
                     f"{sum(x.outcome == 'not reached' for x in xs)} |")
    for kind in [*ORDER, *sorted({m.outcome for m in ms} - {*ORDER, "broken"}), "broken"]:
        xs = [m for m in ms if m.outcome == kind]
        if not xs:
            continue
        lines += ["", f"## {kind} ({len(xs)})", "", "| question | instrument | where | change | what happened |",
                  "|---|---|---|---|---|"]
        for m in xs:
            lines.append(f"| {m.question} | {m.label} | {m.where()} | {m.what()} | {m.detail} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("-n", type=int, default=6, help="random cases a question, as the fuzzers draw them")
    ap.add_argument("-m", type=int, default=6, help="changes tried in each instrument")
    ap.add_argument("--only", default="all", help="all, or one rights question's key")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--without-within", dest="within", action="store_false",
                    help="leave the within-type comparison out of the count")
    ap.add_argument("--no-bounds", dest="bounds", action="store_false",
                    help="random cases only: leave out the boundary cases `l4 coverage` finds")
    args = ap.parse_args(argv)
    ms = run(args)
    md = OUT / f"report-{args.seed}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(markdown(ms, args.seed), encoding="utf-8")
    print(f"written {md.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
