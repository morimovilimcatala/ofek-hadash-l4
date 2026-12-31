#!/usr/bin/env python3
"""Differential fuzzing of the L4: where do the collections disagree?

    python3 tools/difffuzz.py                 # the interactive explorer
    python3 tools/difffuzz.py --seed 11 -n 20 # another draw, more cases
    python3 tools/difffuzz.py --report        # no screen: tables + markdown
    python3 tools/difffuzz.py --only rights   # skip the (slow) salary root
    python3 tools/difffuzz.py --mcp URL --mcp-deployment NAME  # a deployed L4

It draws made-up cases and asks each DOCUMENT TYPE (agreements, takanon,
circulars, statutes) the same question (tools/difffuzz_questions.py: the pay
items, the salary components and the month's salary through the root's
views, one per type; the rights and obligations through the provisions that
speak to them, each type's answer its latest instrument that answers), and
lays the answers side by side, one answer a type; the instruments of one type
are set against each other by tools/difffuzz_within.py. A case where two types
that answered give different answers is a DISAGREEMENT; the root's weighed
answer is shown beside them and not counted, but on a right where the types
agree and it is another. A disagreement every pair of which data/difffuzz-expected.toml
names, a difference the law expects because one type governs the other
(tools/difffuzz_expected.py), is shown as EXPECTED, with its reason, and not
counted either. For a teacher paid by the Ofek Hadash tables, the 3%, 2008
and 2011 supplements are compared together, as one figure
(`bundle:folded-supplements`, Q.folded_bundle): the tables fold them in and
the takanon pays them on top, one fact that would otherwise show as three
differences; their own questions leave those cases to the bundle ('elsewhere',
not counted). A disagreement is a lead, not a finding: two provisions may speak to
different people (each source says whom), or the difference may be a defect
in the text or in our L4. Read the rows before filing anything.

What it runs: `l4 run --json` on scratch files under build/difffuzz/, against
build/l4-lean/ (tools/l4run.py's lean tree: the imports' own #ASSERT and
#EVAL lines blanked, which halves a load). Every answer is cached by the
scratch file's text and the L4 tree's state, so a second run of the same seed
on the same tree is instant and a changed tree re-asks everything. The salary
questions share one file importing the root, which takes minutes and several
GB to load; everything else runs a few files at a time beside it.

MCP mode (`--mcp URL`, tools/difffuzz_mcp.py) asks a deployment of the root
through an L4 MCP server's `evaluate` tool instead of `l4 run`: the pay items
only, since the rights are read from modules a deployment does not export.

Shrinking (`m` in the explorer, `--shrink` in the report): a disagreement's
facts are walked back toward each question's simplest case, field by field,
keeping only the changes that keep the same two sources disagreeing, so what
is left is the smallest set of facts the disagreement needs.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import difffuzz_questions as Q  # noqa: E402
from difffuzz_mcp import McpJob, McpTarget  # noqa: E402
import difffuzz_bounds as B  # noqa: E402
import difffuzz_expected as E  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "difffuzz"
CACHE = OUT / "cache"
TIMINGS = OUT / "timings.json"
LEAN_MODULES = ROOT / "build" / "l4-lean" / "modules"


# ----------------------------------------------------------------- answers

@dataclass
class Answer:
    raw: str | None            # what l4 printed; None when the run failed
    error: str = ""

    @property
    def nothing(self) -> bool:
        return self.raw == "NOTHING"

    @property
    def answered(self) -> bool:
        return self.raw is not None and not self.nothing and not self.error

    @property
    def key(self) -> Any:
        """A comparable form: an exact Fraction, a bool, or the text."""
        if not self.answered:
            return None
        s = self.raw.removeprefix("JUST OF ").strip()
        if s in ("TRUE", "FALSE"):
            return s == "TRUE"
        try:
            return Fraction(s.strip("()"))
        except (ValueError, ZeroDivisionError):
            return s

    def show(self) -> str:
        if self.error:
            return "error"
        if self.raw is None:
            return "…"
        if self.nothing:
            return "—"
        k = self.key
        if isinstance(k, bool):
            return "yes" if k else "no"
        if isinstance(k, Fraction):
            if k.denominator == 1:
                return f"{k.numerator:,}"
            return f"{float(k):,.2f}"
        return str(k)


def parse_value(v: Any) -> str:
    return v if isinstance(v, str) else json.dumps(v)


# ------------------------------------------------------------ running l4

def tree_state() -> str:
    """The L4 tree's state, for the cache key: HEAD's tree of l4/ and any
    uncommitted change to it."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD:l4"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
        diff = subprocess.run(["git", "diff", "HEAD", "--", "l4"], cwd=ROOT, capture_output=True,
                              text=True).stdout
        return head + hashlib.sha256(diff.encode()).hexdigest()[:16]
    except (OSError, subprocess.CalledProcessError):
        return "no-git"


def ensure_lean() -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import l4run  # noqa: E402
    l4run.write_lean()


class Timings:
    """How long each kind of job took, for the progress bars' estimates."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        try:
            self.data: dict[str, float] = json.loads(TIMINGS.read_text())
        except (OSError, ValueError):
            self.data = {}

    def estimate(self, kind: str, evals: int) -> float:
        base = self.data.get(kind)
        if base is None:
            base = 210.0 if kind == "root" else 8.0
        return base + 0.05 * evals

    def record(self, kind: str, seconds: float, evals: int) -> None:
        with self.lock:
            old = self.data.get(kind)
            new = max(1.0, seconds - 0.05 * evals)
            self.data[kind] = new if old is None else 0.5 * old + 0.5 * new
            TIMINGS.parent.mkdir(parents=True, exist_ok=True)
            TIMINGS.write_text(json.dumps(self.data, indent=1, sort_keys=True))


TIMES = Timings()


@dataclass
class Job:
    """One scratch file: its imports, its definitions, and its #EVALs, each
    tagged with whatever the caller wants back."""
    name: str
    kind: str                     # "root" or a module name, for the timings
    imports: list[str]
    defs: list[str] = field(default_factory=list)
    evals: list[tuple[Any, str]] = field(default_factory=list)
    started: float | None = None
    estimate: float = 0.0
    done: bool = False
    cached: bool = False
    seconds: float = 0.0

    def text(self) -> tuple[str, list[Any]]:
        lines = ["IMPORT prelude"] + [f"IMPORT `{m}`" for m in self.imports] + [""]
        for d in self.defs:
            lines += d.splitlines() + [""]
        tags_at: dict[int, Any] = {}
        for tag, expr in self.evals:
            tags_at[len(lines) + 1] = tag
            lines.append(f"#EVAL {expr}")
        return "\n".join(lines) + "\n", [tags_at[k] for k in sorted(tags_at)]

    def progress(self) -> float:
        if self.done:
            return 1.0
        if self.started is None:
            return 0.0
        return min(0.97, (time.time() - self.started) / max(1.0, self.estimate))


def run_job(job: Job | McpJob, state: str) -> dict[Any, Answer]:
    if isinstance(job, McpJob):
        return {t: Answer(raw, err) for t, (raw, err) in job.target.run(job).items()}
    text, tags = job.text()
    digest = hashlib.sha256((state + "\0" + text).encode()).hexdigest()
    cached = CACHE / f"{digest}.json"
    job.estimate = TIMES.estimate(job.kind, len(tags))
    if cached.is_file():
        job.started = time.time()
        values = json.loads(cached.read_text())
        job.cached = True
    else:
        gate = ROOT_GATE if job.kind == "root" else NO_GATE
        with gate:
            job.started = time.time()
            values = ask_l4(job, text, state)
        if values.get("__fatal__") is None:
            CACHE.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(values))
    job.done = True
    fatal = values.get("__fatal__")
    out: dict[Any, Answer] = {}
    line_of = [n for n, l in enumerate(text.splitlines(), 1) if l.startswith("#EVAL ")]
    for tag, line in zip(tags, line_of):
        v = values.get(str(line))
        out[tag] = Answer(None, fatal or "no result") if v is None else Answer(v)
    return out


# One root at a time, across every run: a load takes several GB.
ROOT_GATE = threading.Semaphore(1)
NO_GATE = threading.Semaphore(64)


# The root's file is asked in batches of its #EVALs, each its own `l4 run`
# under GHC's compacting collector (MMS-922). Asked whole, the diff fuzz's
# 510 and the invariant fuzz's 1,050 questions each ran past 16 GB: the
# root's imports hold about 2.4 GB live, and every answer forces more of
# them, which stays live to the end of the run, so GitHub's 16 GB runner
# went down. A batch of 100 peaked at 11.1 GB (6.4 GB live) in 7:13 under
# `-c`, l4 7c8a28c, 20.12.2026. The other #EVALs are blanked, so no line
# moves and each answer is keyed by its own line, as in one run.
# The whole gate then ran in 1:44 with a peak of 11.3 GB, the same 8
# findings as the record. Each batch's answers are cached on their own.
ROOT_BATCH = 100


def ask_l4(job: Job, text: str, state: str = "") -> dict[str, Any]:
    _, tags = job.text()
    src = OUT / "runs" / f"{job.name}.l4"
    src.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, JL4_LIBRARY_PATH=str(LEAN_MODULES))
    lines = text.split("\n")
    evals = [i for i, line in enumerate(lines) if line.startswith("#EVAL ")]
    if job.kind == "root" and len(evals) > ROOT_BATCH:
        env["GHCRTS"] = (env.get("GHCRTS", "") + " -c").strip()
        batches = [set(evals[i:i + ROOT_BATCH]) for i in range(0, len(evals), ROOT_BATCH)]
    else:
        batches = [set(evals)]
    values: dict[str, Any] = {}
    for keep in batches:
        part = "\n".join(line if i in keep or not line.startswith("#EVAL ") else ""
                         for i, line in enumerate(lines))
        # each batch's answers are kept, so a run cut off part-way resumes
        kept = CACHE / f"batch-{hashlib.sha256((state + chr(0) + part).encode()).hexdigest()}.json"
        if len(batches) > 1 and kept.is_file():
            values.update(json.loads(kept.read_text()))
            continue
        src.write_text(part, encoding="utf-8")
        r = subprocess.run(["l4", "run", "--json", str(src)], capture_output=True, text=True, env=env)
        got = by_line(r.stdout, r.stderr, part)
        if len(batches) > 1 and "__fatal__" not in got:
            CACHE.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps(got))
        if "__fatal__" in got:
            values = got
            break
        values.update(got)
    src.write_text(text, encoding="utf-8")
    job.seconds = time.time() - job.started
    TIMES.record(job.kind, job.seconds, len(tags))
    return values


RANGE = re.compile(r":(\d+):\d+")


def by_line(stdout: str, stderr: str, text: str) -> dict[str, Any]:
    """{line of the #EVAL: printed value}, or {"__fatal__": message}."""
    try:
        d = json.loads(stdout)
    except ValueError:
        return {"__fatal__": (stderr or stdout).strip()[-600:] or "l4 printed nothing"}
    out: dict[str, Any] = {}
    for r in d.get("results", []):
        m = RANGE.search(r.get("range", ""))
        if m and "value" in r:
            out[m.group(1)] = parse_value(r["value"])
    if not d.get("ok") and not out:
        return {"__fatal__": first_error(stdout)}
    return out


def first_error(stdout: str) -> str:
    m = re.search(r"Message:\s*(.+?)(?:\n\s*\n|$)", stdout, re.S)
    return (m.group(1) if m else stdout)[-600:].strip()


# --------------------------------------------------------------- emitting

def render(source: Q.Source, case: dict, tag: str) -> tuple[list[str], str]:
    """(definitions, expression) for one source over one case; records the
    expression writes are hoisted to definitions named after `tag`."""
    recs = Q.collect_records()
    expr = source.expr(case)

    def named(text: str) -> str:  # a record may hold another
        return re.sub(r"`fuzz record @(\d+)`", lambda m: f"`fuzz record {tag} {m.group(1)}`", text)

    return [f"`fuzz record {tag} {j}` MEANS\n    {named(rec)}" for j, rec in enumerate(recs)], named(expr)


def salary_job(cases: list[tuple[str, dict]], wanted: list[tuple[Q.Question, Q.Source]], name: str) -> Job:
    """One root file: every case's helpers, and every (question, source)
    asked of each case. Tags are (question key, source key, case id)."""
    job = Job(name, "root", ["root", "salary-root"])
    for k, (cid, case) in enumerate(cases):
        job.defs.append(Q.salary_prelude(k, case))
        for q, s in wanted:
            job.evals.append(((q.key, s.key, cid), s.expr(case).replace("{k}", str(k))))
    return job


def mcp_job(target: McpTarget, cases: list[tuple[str, dict]], wanted: list[tuple[Q.Question, Q.Source]],
            name: str) -> McpJob:
    """The salary file's questions, asked of a deployment: each pay item
    (its question's title is the item's L4 name) through each view."""
    view = {k: v for k, v, _, _ in Q.VIEWS}
    job = McpJob(name, target)
    for cid, case in cases:
        for q, s in wanted:
            job.calls.append(((q.key, s.key, cid), q.title, Q.teaching_case_json(case, view[s.key])))
    return job


def module_job(q: Q.Question, s: Q.Source, cases: list[tuple[str, dict]], name: str) -> Job:
    job = Job(name, s.module, [s.module, *s.extra])
    for cid, case in cases:
        tag = re.sub(r"\W", "x", cid)
        defs, expr = render(s, case, tag)
        job.defs += defs
        job.evals.append(((q.key, s.key, cid), expr))
    return job


def bundle(q: Q.Question, parts: list[Row]) -> dict[str, Answer]:
    """A bundle's answers (Q.folded_bundle): for each source, the sum of its
    answers to the parts, where every part has answered; NOTHING where it
    answers none of them; an error where one is an error or not a number."""
    out: dict[str, Answer] = {}
    for s in q.sources:
        got = [r.answers.get(s.key) for r in parts]
        if len(got) != len(q.parts) or any(a is None for a in got):
            continue
        errors = [a.error for a in got if a.error]
        spoken = [a.key for a in got if a.answered]
        if errors:
            out[s.key] = Answer(None, errors[0])
        elif not spoken:
            out[s.key] = Answer("NOTHING")
        elif not all(isinstance(k, Fraction) for k in spoken):
            out[s.key] = Answer(None, "a part's answer is not a number")
        else:
            out[s.key] = Answer(str(sum(spoken, Fraction(0))))
    return out


# ------------------------------------------------------------------ a run

def by_type(q: Q.Question, answers: dict[str, Answer], chosen: dict[str, str] | None = None) -> None:
    """Add each document type's answer to `answers`, once all its
    instruments have answered: the first that answers, in the type's
    precedence (Q.by_type); NOTHING where none does."""
    for side in q.sources:
        if not side.members or not all(m.key in answers for m in side.members):
            continue
        speaking = [m for m in side.members if answers[m.key].answered]
        if speaking:
            answers[side.key] = answers[speaking[0].key]
            if chosen is not None:
                chosen[side.key] = speaking[0].label
        else:
            errors = [answers[m.key].error for m in side.members if answers[m.key].error]
            answers[side.key] = Answer(None, errors[0]) if errors else Answer("NOTHING")


STANDING_STYLE = {"governs": "", "agrees": "", "above": "red bold", "yields": "red bold", "": "dim"}


def markup(style: str, text: str) -> str:
    """A table cell in rich markup. An empty style is no markup at all:
    "[]text[/]" leaves "[/]" with nothing to close, and rich refuses it."""
    return f"[{style}]{text}[/]" if style else text


@dataclass
class Row:
    """One case of one question: its facts and every source's answer."""
    cid: str
    case: dict
    answers: dict[str, Answer] = field(default_factory=dict)
    shrunk: dict | None = None
    shrinking: bool = False
    pair: tuple[str, str] | None = None
    chosen: dict[str, str] = field(default_factory=dict)  # type -> the instrument that answered

    def verdict(self, q: Q.Question) -> str:
        """'pending', 'agree', 'disagree', 'expected', 'error', 'silent' or
        'elsewhere'. 'expected' is a disagreement every pair of which the
        expected list (data/difffuzz-expected.toml) explains; 'elsewhere' a
        case another question compares (`Q.Question.elsewhere`: the folded
        supplements of a teacher paid by the Ofek Hadash tables are compared
        together, in their bundle), never counted here."""
        if q.elsewhere and q.elsewhere(self.case):
            return "elsewhere"
        live = [s for s in q.sources if not s.governs]
        if any(s.key not in self.answers for s in live):
            return "pending"
        keys = {self.answers[s.key].key for s in live if self.answers[s.key].answered}
        if len(keys) > 1:
            return "expected" if self.expected(q) else "disagree"
        if self.root_alone(q):
            return "disagree"
        if any(self.answers[s.key].error for s in live):
            return "error"
        return "agree" if keys else "silent"

    def root_alone(self, q: Q.Question) -> bool:
        """The types that answered a right agree, and the question root's
        answer is none of theirs: it chooses among them, so it has nothing
        to say that no type says. (The salary root's answer is one of its
        views' by construction, or a sum of several items' and so of none.)"""
        if q.area == "salary":
            return False
        by_type, weighed = self._typed(q)
        return (weighed is not None and weighed is not E.NO_ROOT
                and len(set(by_type.values())) == 1 and weighed not in by_type.values())

    def expected(self, q: Q.Question) -> list[E.Entry] | None:
        """The expected list's entries that explain this case's differences,
        or None where one is left unexplained."""
        return E.explain(q.key, self.case, *self._typed(q))

    def waits_on(self, q: Q.Question) -> list[E.Entry] | None:
        """The entries of data/fuzz-waiting.toml that hold this case's
        differences until the lawyer settles a reading, or None."""
        return E.waits_on(q.key, self.case, *self._typed(q))

    def why_not_expected(self, q: Q.Question) -> list[str]:
        """For a disagreement the expected list names: whether the sources'
        amounts drifted from their known rule or the calculator chose
        another answer (E.diagnose)."""
        return E.diagnose(q.key, self.case, *self._typed(q))

    def _typed(self, q: Q.Question) -> tuple[dict[str, Any], Any]:
        """Each answering type's answer, and the root's weighed answer: None
        where the root gave none, E.NO_ROOT for a question it does not weigh."""
        by_type = {s.collection: self.answers[s.key].key for s in q.sources
                   if not s.governs and s.key in self.answers and self.answers[s.key].answered}
        roots = [s for s in q.sources if s.governs]
        if not roots:
            return by_type, E.NO_ROOT
        weighed = next((self.answers[s.key].key for s in roots
                        if s.key in self.answers and self.answers[s.key].answered), None)
        return by_type, weighed

    # The order the root weighs the collections in (l4/roots/precedence.l4):
    # the takanon yields to an agreement and a circular (its introduction),
    # a circular never out-ranks the agreement it carries out unless its term
    # is in the employee's favour (§22, as far as §29 lets it), and a
    # statute's floor is weighed last.
    RANK = ("agreement", "circular", "takanon")

    def reference(self, q: Q.Question) -> tuple[Any, str | None, str]:
        """The answer the others are read against, the source that gives
        it and why: the root's weighed answer where the question has one,
        otherwise the highest-ranked type that answered, raised to a
        statute's floor. Never the majority: three circulars outvoting an
        agreement do not make the agreement the odd one out."""
        live = {s.key: s for s in q.sources if s.key in self.answers and self.answers[s.key].answered}
        for s in q.sources:
            if s.governs and s.key in live:
                return self.answers[s.key].key, s.key, "the root's weighed answer"
        ref: tuple[Any, str | None, str] = (None, None, "")
        for coll in self.RANK:
            s = next((s for s in q.sources if s.collection == coll and s.key in live and not s.governs), None)
            if s is not None:
                why = {"agreement": "an agreement governs: the takanon yields to it and a circular "
                                    "never out-ranks it",
                       "circular": "no agreement speaks: the takanon yields to the circular",
                       "takanon": "the takanon speaks alone"}[coll]
                ref = (self.answers[s.key].key, s.key, why)
                break
        floors = [s for s in q.sources if s.collection == "statute" and s.key in live
                  and isinstance(self.answers[s.key].key, Fraction)]
        for s in floors:
            v = self.answers[s.key].key
            if ref[0] is None or (isinstance(ref[0], Fraction) and v > ref[0]):
                ref = (v, s.key, "a statute's floor is above it (§21)")
        return ref

    def standing(self, q: Q.Question, skey: str) -> str:
        """Where a source's answer stands against the reference: 'governs',
        'agrees', 'above' (a circular giving more than the agreement: a
        term in the employee's favour, which §22 lets stand as far as §29
        does), 'yields' (it gives another answer and gives way), or ''
        where it gave none."""
        a = self.answers.get(skey)
        if a is None or not a.answered:
            return ""
        ref, rkey, _ = self.reference(q)
        if skey == rkey:
            return "governs"
        if a.key == ref:
            return "agrees"
        s = next(s for s in q.sources if s.key == skey)
        rs = next((x for x in q.sources if x.key == rkey), None)
        if (s.collection == "circular" and rs is not None and rs.collection == "agreement"
                and isinstance(a.key, Fraction) and isinstance(ref, Fraction) and a.key > ref):
            return "above"
        return "yields"

    def majority(self, q: Q.Question) -> Any:
        c = Counter(self.answers[s.key].key for s in q.sources
                    if not s.governs and s.key in self.answers and self.answers[s.key].answered)
        return c.most_common(1)[0][0] if c else None

    def disagreeing_pair(self, q: Q.Question) -> tuple[str, str] | None:
        live = [s for s in q.sources if not s.governs and s.key in self.answers and self.answers[s.key].answered]
        for a in live:
            for b in live:
                if a.key < b.key and self.answers[a.key].key != self.answers[b.key].key:
                    return a.key, b.key
        return None

    def below_floor(self, q: Q.Question) -> list[str]:
        """Sources whose number is below a statute's, for a right."""
        if q.area != "right":
            return []
        floors = [self.answers[s.key].key for s in q.sources
                  if s.collection == "statute" and s.key in self.answers
                  and isinstance(self.answers[s.key].key, Fraction)]
        if not floors:
            return []
        floor = max(floors)
        return [s.key for s in q.sources if s.collection != "statute" and s.key in self.answers
                and isinstance(self.answers[s.key].key, Fraction) and self.answers[s.key].key < floor]


class Run:
    """A seed's draw, its jobs and their answers. Thread-safe enough for a
    UI reading while workers write: rows are filled in place."""

    def __init__(self, seed: int, n: int, only: str = "all", workers: int = 3,
                 on_change: Callable[[], None] | None = None, derived: bool = False,
                 mcp: McpTarget | None = None, bounds: bool = False) -> None:
        self.seed, self.n, self.workers, self.mcp, self.bounds = seed, n, workers, mcp, bounds
        self.phase = "planning"
        everything = Q.all_questions()
        if mcp:  # a deployment exports the pay items' rule, nothing else
            everything = [q for q in everything if q.area == "salary" and not q.derived]
        self.questions = [q for q in everything
                          if (only == "all" or only == q.key
                              or (only == "salary" and q.area == "salary")
                              or (only == "rights" and q.area != "salary"))
                          and (derived or not q.derived or only == q.key)]
        # the salary file asks every salary question, shown or not: one root
        # load answers them all, and the file (so the cache) stays the same
        self.shared = ([q for q in everything if q.shared]
                       if any(q.shared or q.parts for q in self.questions) else [])
        if mcp:
            self.shared = [q for q in self.questions if not q.parts]
        self.bundles = [q for q in self.questions if q.parts]
        self.rows: dict[str, list[Row]] = {}
        self.jobs: list[Job] = []
        self.on_change = on_change or (lambda: None)
        self.state = tree_state()
        self.log: list[str] = []
        self.started = time.time()
        self.lock = threading.Lock()
        salary_cases = self.draw(Q.SALARY_FIELDS, "salary")
        for q in {q.key: q for q in self.questions + self.shared}.values():
            cases = salary_cases if q.shared or q.parts else self.draw(q.fields, q.key)
            if not (q.shared or q.parts):
                # a right's cases also take each fact to its edges (e0, e1, …)
                cases += [(f"e{k}", c) for k, c in enumerate(Q.edge_cases(q.fields, [c for _, c in cases]))]
            self.rows[q.key] = [Row(cid, c) for cid, c in cases]

    def draw(self, fields: list[Q.Field], salt: str) -> list[tuple[str, dict]]:
        rng = random.Random(f"{self.seed}:{salt}")
        out = []
        for k in range(self.n):
            out.append((f"#{k}", {f.name: f.draw(rng) for f in fields}))
        return out

    def say(self, line: str) -> None:
        with self.lock:
            self.log.append(f"{time.strftime('%H:%M:%S')}  {line}")
        self.on_change()

    # -- the jobs

    def plan(self, extra: list[tuple[Q.Question, Row]] | None = None) -> list[tuple[Job, Callable]]:
        """The jobs that answer every row with no answers yet."""
        planned = []
        salary = self.shared
        rows_by_case: dict[str, tuple[dict, list[Row]]] = {}
        for q in salary:
            for r in self.rows[q.key]:
                if not r.answers:
                    rows_by_case.setdefault(r.cid, (r.case, []))[1].append(r)
        if rows_by_case:
            cases = [(cid, c) for cid, (c, _) in rows_by_case.items()]
            wanted = [(q, s) for q in salary for s in q.sources]
            job = self.salary_job(cases, wanted, f"salary-{self.seed}-{len(self.jobs)}")
            planned.append((job, self.fill))
        for q in self.questions:
            if q.shared or q.parts:
                continue
            pending = [(r.cid, r.case) for r in self.rows[q.key] if not r.answers]
            if not pending:
                continue
            for s in q.asked():
                planned.append((module_job(q, s, pending, f"{q.key}-{s.key}-{self.seed}-{len(self.jobs)}"),
                                self.fill))
        return planned

    def salary_job(self, cases: list[tuple[str, dict]], wanted: list[tuple[Q.Question, Q.Source]],
                   name: str) -> Job | McpJob:
        if self.mcp:
            return mcp_job(self.mcp, cases, wanted, name)
        return salary_job(cases, wanted, name)

    def fill(self, answers: dict[Any, Answer]) -> None:
        touched = set()
        for (qkey, skey, cid), a in answers.items():
            for r in self.rows.get(qkey, []):
                if r.cid == cid:
                    r.answers[skey] = a
                    touched.add((qkey, id(r)))
        byq = {q.key: q for q in self.questions}
        for qkey, rows in self.rows.items():
            if qkey in byq:
                for r in rows:
                    if (qkey, id(r)) in touched:
                        by_type(byq[qkey], r.answers, r.chosen)
        self.add_up()

    def add_up(self) -> None:
        """Each bundle's rows, from its parts' rows of the same case."""
        for q in self.bundles:
            for r in self.rows[q.key]:
                parts = [p for k in q.parts for p in self.rows.get(k, []) if p.cid == r.cid]
                r.answers.update(bundle(q, parts))

    def execute(self, planned: list[tuple[Job, Callable]]) -> None:
        with self.lock:
            self.jobs += [j for j, _ in planned]
        heavy = [p for p in planned if p[0].kind == "root"]
        light = [p for p in planned if p[0].kind != "root"]

        def go(p: tuple[Job, Callable]) -> None:
            job, sink = p
            try:
                sink(run_job(job, self.state))
            except Exception as exc:  # a job's failure is its rows' error
                job.done = True
                _, tags = job.text()
                sink({t: Answer(None, repr(exc)) for t in tags})
            if job.kind == "root" and not job.cached:
                self.say(f"the salary root answered in {job.seconds / 60:.1f} min")
            self.on_change()

        with cf.ThreadPoolExecutor(1) as hx, cf.ThreadPoolExecutor(self.workers) as lx:
            futs = [hx.submit(go, p) for p in heavy] + [lx.submit(go, p) for p in light]
            for f in cf.as_completed(futs):
                f.result()

    def add_bounds(self) -> None:
        """Add each rights question's boundary cases (difffuzz_bounds)."""
        asked = [q for q in self.questions if q.area != "salary" and not q.shared]
        if not asked:
            return
        self.say("finding boundary cases with `l4 coverage` (cached after the first run)")

        def tick(line: str) -> None:
            if line.startswith("coverage gave"):
                self.say(line)
            self.phase = line
            self.on_change()
        found = B.boundary_cases(asked, LEAN_MODULES, CACHE, self.state, max(2, self.workers), tick)
        with self.lock:
            for q in asked:
                self.rows[q.key] += [Row(cid, c) for cid, c in found.get(q.key, [])]
        self.phase = "planning"
        self.say(f"{sum(len(v) for v in found.values())} boundary cases added")

    def go(self) -> None:
        if self.bounds:
            self.add_bounds()
        if self.mcp:
            self.say(f"asking {self.mcp.deployment} at {self.mcp.url} over MCP: the pay items only")
        self.say(f"seed {self.seed}: {len(self.questions)} questions × {self.n} cases")
        self.execute(self.plan())
        v = [r.verdict(q) for q in self.questions for r in self.rows[q.key]]
        self.say(f"done in {(time.time() - self.started) / 60:.1f} min: {v.count('disagree')} disagreeing cases"
                 f", {v.count('expected')} expected")

    def progress(self) -> tuple[float, str]:
        jobs = list(self.jobs)
        if not jobs:
            return 0.0, self.phase
        weight = sum(max(1.0, j.estimate or TIMES.estimate(j.kind, len(j.evals))) for j in jobs)
        done = sum(j.progress() * max(1.0, j.estimate or TIMES.estimate(j.kind, len(j.evals))) for j in jobs)
        running = [j for j in jobs if j.started and not j.done]
        left = max((j.estimate - (time.time() - j.started) for j in running), default=0)
        label = f"{sum(j.done for j in jobs)}/{len(jobs)} files"
        if running:
            label += f" · ~{max(0, left) / 60:.0f} min left" if left > 90 else f" · ~{max(0, left):.0f} s left"
        return done / weight, label

    def ask(self, q: Q.Question, case: dict, cid: str) -> Row:
        """Ask every source of q about one case (the explorer's edit)."""
        row = Row(cid, case)
        self.rows[q.key].append(row)
        self.on_change()
        if q.parts:  # ask its parts, which the bundle adds up
            parts = [p for p in self.shared if p.key in q.parts]
            for p in parts:
                self.rows[p.key].append(Row(cid, case))
            plan = [(self.salary_job([(cid, case)], [(p, s) for p in parts for s in p.sources],
                                     f"ask-{q.key[:20]}-{int(time.time())}"), self.fill)]
        elif q.shared:
            job = self.salary_job([(cid, case)], [(q, s) for s in q.sources], f"ask-{q.key[:20]}-{int(time.time())}")
            plan = [(job, self.fill)]
        else:
            plan = [(module_job(q, s, [(cid, case)], f"ask-{q.key}-{s.key}-{int(time.time())}"), self.fill)
                    for s in q.asked()]
        self.execute(plan)
        return row

    # -- shrinking

    def shrink(self, q: Q.Question, row: Row, rounds: int = 12) -> dict:
        """Walk row.case toward q's simplest case while the same two sources
        go on disagreeing. Each round asks every single-field step at once
        (a reset to the simplest value, or halfway there for a number), takes
        all the steps that kept the disagreement together if that keeps it,
        and otherwise the one step that leaves fewest fields away from the
        simplest case."""
        pair = row.disagreeing_pair(q)
        if pair is None or q.parts:  # a bundle is shrunk through its parts
            return row.case
        row.pair, row.shrinking = pair, True
        self.on_change()
        sources = [m for s in q.sources if s.key in pair for m in (s.members or (s,))]
        simplest = q.simplest()
        current = dict(row.case)

        def off(c: dict) -> int:
            return sum(1 for f in q.fields if c[f.name] != simplest[f.name])

        def holds(answers: dict[str, Answer]) -> bool:
            a, b = (answers.get(k) for k in pair)
            return bool(a and b and a.answered and b.answered and a.key != b.key)

        for rnd in range(rounds):
            steps: list[tuple[str, dict]] = []
            for f in q.fields:
                v, s0 = current[f.name], simplest[f.name]
                if v == s0:
                    continue
                c = dict(current)
                c[f.name] = s0
                steps.append((f"{f.name}={s0}", c))
                if f.kind in ("int", "num") and isinstance(v, (int, float)) and abs(v - s0) > 1:
                    mid = (v + s0) / 2
                    mid = round(mid) if f.kind == "int" else round(mid, 2)
                    # halfway there, and one unit nearer: a threshold is
                    # found by the unit step once halving overshoots it
                    for w in {mid, v - 1 if v > s0 else v + 1}:
                        if w not in (v, s0):
                            c = dict(current)
                            c[f.name] = w
                            steps.append((f"{f.name}={w}", c))
            if not steps:
                break
            together = dict(current)
            for _, c in steps:
                for f in q.fields:
                    if c[f.name] != current[f.name] and c[f.name] == simplest[f.name]:
                        together[f.name] = c[f.name]
            trial = steps + [("together", together)]
            results = self.ask_many(q, sources, [(f"s{rnd}.{i}", c) for i, (_, c) in enumerate(trial)])
            kept = [(trial[i][1]) for i in range(len(trial)) if holds(results[f"s{rnd}.{i}"])]
            if not kept:
                break
            if holds(results[f"s{rnd}.{len(trial) - 1}"]):
                current = together
            else:
                current = min(kept, key=lambda c: (off(c), sum(abs(float(c[f.name]) - float(simplest[f.name]))
                                                              for f in q.fields if f.kind in ("int", "num"))))
            self.say(f"shrink {q.key} {row.cid}: round {rnd + 1}, {off(current)} facts left")
            row.shrunk = current
            self.on_change()
            if off(current) == 0:
                break
        row.shrunk, row.shrinking = current, False
        self.on_change()
        return current

    def ask_many(self, q: Q.Question, sources: list[Q.Source], cases: list[tuple[str, dict]]) -> dict[str, dict[str, Answer]]:
        out: dict[str, dict[str, Answer]] = {cid: {} for cid, _ in cases}

        def sink(answers: dict[Any, Answer]) -> None:
            for (_, skey, cid), a in answers.items():
                out[cid][skey] = a

        if q.shared:
            plan = [(self.salary_job(cases, [(q, s) for s in sources], f"shrink-{int(time.time() * 1000)}"), sink)]
        else:
            plan = [(module_job(q, s, cases, f"shrink-{q.key}-{s.key}-{int(time.time() * 1000)}"), sink)
                    for s in sources]
        self.execute(plan)
        for answers in out.values():
            by_type(q, answers)
        return out


# ------------------------------------------------------------ the report

def fmt_fact(f: Q.Field, v: Any) -> str:
    if f.kind == "bool":
        return "yes" if v else "no"
    if f.kind == "date":
        return f"{v.month}/{v.year}"
    if f.kind == "enum":
        v = str(v)
        for heb, tr in (('תשע"ב', "tashab"), ('תשע"ג', "tashag"), ('תשע"ד', "tashad")):
            v = v.replace(heb, tr)
        return v.removeprefix("the ").removeprefix("a ").removeprefix("an ")
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{v:,}" if isinstance(v, int) else str(v)


def diff_facts(q: Q.Question, case: dict) -> list[str]:
    s = q.simplest()
    return [f"{f.label} = {fmt_fact(f, case[f.name])}" for f in q.fields if case[f.name] != s[f.name]]


def markdown(run: Run) -> str:
    lines = [f"# L4 diff fuzz, seed {run.seed}", "",
             f"{len(run.questions)} questions × {run.n} cases, "
             + (f"asked of the deployment `{run.mcp.deployment}` at {run.mcp.url} over MCP."
                if run.mcp else f"tree `{run.state[:12]}`."), ""]
    for q in run.questions:
        rows = run.rows[q.key]
        bad = [r for r in rows if r.verdict(q) == "disagree"]
        known = [r for r in rows if r.verdict(q) == "expected"]
        away = [r for r in rows if r.verdict(q) == "elsewhere"]
        lines += [f"## {q.title} ({q.hebrew}) — {len(bad)}/{len(rows)} disagree"
                  + (f", {len(known)} expected" if known else ""), ""]
        if q.note:
            lines += [q.note, ""]
        if away:
            lines += [f"{len(away)} cases compared elsewhere ({q.elsewhere_note}).", ""]
        rows = [r for r in rows if r not in away] or rows
        heads = [s.label for s in q.sources]
        lines += ["| case | " + " | ".join(heads) + " | facts |", "|" + "---|" * (len(heads) + 2)]
        for r in (bad or rows[:3]):
            cells = [r.answers[s.key].show() if s.key in r.answers else "…" for s in q.sources]
            facts = "; ".join(diff_facts(q, r.shrunk or r.case)) or "the simplest case"
            lines.append(f"| {r.cid}{' (shrunk)' if r.shrunk else ''} | " + " | ".join(cells) + f" | {facts} |")
        listed = [(r.cid, w) for r in bad for w in r.why_not_expected(q)]
        if listed:
            lines += ["", "Listed in data/difffuzz-expected.toml for these facts, and still a disagreement:", ""]
            lines += [f"- {cid}: {w}" for cid, w in listed]
        if known:
            why: dict[E.Entry, list[str]] = {}
            for r in known:
                for e in r.expected(q) or []:
                    why.setdefault(e, []).append(r.cid)
            lines += ["", "Expected, and not counted (data/difffuzz-expected.toml):", ""]
            lines += [f"- {' '.join(cids)}: {' / '.join(sorted(e.between))}, the {e.governs} answer stands. {e.reason}"
                      for e, cids in why.items()]
        lines += ["", "Who each source speaks to: " + "; ".join(f"{s.label}: {s.who}" for s in q.sources), ""]
    return "\n".join(lines)


def report(args: argparse.Namespace) -> int:
    from rich.console import Console
    from rich.live import Live
    from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
    from rich.table import Table

    con = Console()
    run = Run(args.seed, args.n, args.only, args.workers, derived=args.derived, mcp=mcp_target(args),
              bounds=args.bounds)
    prog = Progress(TextColumn("[bold]{task.description}"), BarColumn(), TextColumn("{task.fields[label]}"),
                    TimeElapsedColumn(), console=con)
    task = prog.add_task(f"asking the L4 (seed {args.seed})", total=1.0, label="")
    stop = threading.Event()

    def tick() -> None:
        while not stop.is_set():
            p, label = run.progress()
            prog.update(task, completed=p, label=label)
            time.sleep(0.5)

    with Live(prog, console=con, refresh_per_second=4):
        t = threading.Thread(target=tick, daemon=True)
        t.start()
        run.go()
        if args.shrink:
            for q in run.questions:
                bad = [r for r in run.rows[q.key] if r.verdict(q) == "disagree"]
                if bad and not q.shared and not q.parts:
                    run.shrink(q, bad[0])
        stop.set()
        prog.update(task, completed=1.0, label="done")
    for q in run.questions:
        rows = run.rows[q.key]
        bad = [r for r in rows if r.verdict(q) == "disagree"]
        known = sum(r.verdict(q) == "expected" for r in rows)
        away = sum(r.verdict(q) == "elsewhere" for r in rows)
        tbl = Table(title=f"{q.title} — {len(bad)}/{len(rows)} disagree" + (f", {known} expected" if known else "")
                    + (f", {away} compared elsewhere" if away else ""),
                    title_justify="left")
        tbl.add_column("case")
        for s in q.sources:
            tbl.add_column(s.label, justify="right", style="bold" if s.governs else "")
        tbl.add_column("facts")
        for r in bad[:6]:
            cells = []
            for s in q.sources:
                a = r.answers.get(s.key)
                txt = a.show() if a else "…"
                style = "dim" if not a or not a.answered else STANDING_STYLE[r.standing(q, s.key)]
                cells.append(markup(style, txt))
            tbl.add_row(r.cid, *cells, "; ".join(diff_facts(q, r.shrunk or r.case))[:80])
        con.print(tbl)
    md = OUT / f"report-{args.seed}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(markdown(run), encoding="utf-8")
    con.print(f"[dim]written {md.relative_to(ROOT)}[/]")
    return 0


# ----------------------------------------------------------- the explorer

def mcp_target(args: argparse.Namespace) -> McpTarget | None:
    if not getattr(args, "mcp", None):
        return None
    return McpTarget(args.mcp, args.mcp_deployment, args.mcp_function, args.mcp_token_env,
                     workers=max(4, args.workers * 2), cache=CACHE)


def explorer(args: argparse.Namespace) -> int:
    from difffuzz_tui import FuzzApp
    FuzzApp(args).run()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("-n", type=int, default=12, help="cases per question")
    ap.add_argument("--only", default="all",
                    help="all, salary, rights, or one question's key (age-hours, daycare, …)")
    ap.add_argument("--workers", type=int, default=3, help="module files run at once beside the root")
    ap.add_argument("--report", action="store_true", help="no screen: print tables, write markdown")
    ap.add_argument("--shrink", action="store_true", help="with --report: shrink each rights disagreement")
    ap.add_argument("--derived", action="store_true",
                    help="also show the salary components and the month's salary, built from the pay items")
    ap.add_argument("--no-bounds", dest="bounds", action="store_false",
                    help="random cases only: skip the boundary cases `l4 coverage` finds for the rights questions")
    ap.add_argument("--mcp", metavar="URL", default=os.environ.get("DIFFFUZZ_MCP_URL"),
                    help="ask a deployed root over MCP instead of `l4 run` (the pay items only)")
    ap.add_argument("--mcp-deployment", default=os.environ.get("DIFFFUZZ_MCP_DEPLOYMENT", "root"),
                    help="the deployment of l4/roots/root.l4 (default: root, `l4 deploy`'s name for it)")
    ap.add_argument("--mcp-function", default="pay item amount", help="the exported rule asked")
    ap.add_argument("--mcp-token-env", default="L4_MCP_TOKEN",
                    help="the environment variable holding a bearer token, if the server wants one")
    args = ap.parse_args(argv)
    if not args.mcp:
        ensure_lean()
    return report(args) if args.report else explorer(args)


if __name__ == "__main__":
    sys.exit(main())
