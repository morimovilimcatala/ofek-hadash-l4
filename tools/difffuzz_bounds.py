"""Boundary cases for the diff fuzz, found by `l4 coverage`.

A random draw lands on a threshold only by luck: an age of 50 out of 40-70,
a twelfth month out of thirty-six. `l4 coverage` asks the solver for an input
that realises each bucket of every decision in a file, and its witnesses sit
on the thresholds the text draws (49, 50, 51 around "AT LEAST 50"). So each
source module of a rights question is covered once, the numbers its witnesses
give the inputs that stand for one of the question's facts are kept (inside
the fact's range), and each becomes a case of its own: the simplest case with
that one fact moved, and again with each yes-or-no fact flipped.

`l4 explore` is the other finder l4 has, and it does not fit here: it walks
the states a contract (a regulative rule) can reach through events, while the
fuzz asks value rules for an answer to a case. `coverage` is the one that
proposes inputs.

A module's report is cached by the L4 tree's state, the module and the
compiler's version, so only the first run pays for the solver. A module whose coverage runs past
LIMIT seconds adds no cases, and the run says which.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from collections.abc import Callable
from typing import Any

import difffuzz_questions as Q

# Which of a module's input names stand for which of the fuzz's facts. The
# names are the encoders', so one fact goes by several; a name that matches
# nothing is a decision the question does not ask about, and is left out.
ALIASES: dict[str, str] = {
    "age": r"^age$",
    "year of seniority": r"seniority|^years in teaching$|^the year of teaching|^whole years of teaching",
    "children under five": r"^children under",
    "position fraction": r"^position( fraction)?$|^share of a position$|^total position$",
    "age of the child": r"^age of the (adopted )?child$",
    "position base hours": r"^weekly hours$|^position base hours$",
    "months of work": r"^months of work",
    "complexity level": r"^complexity( level)?$|^level$",
    "age of the youngest child": r"youngest child|^child's age$",
    "year of work": r"^the year of work",
    "years of service": r"^years of (work|service)$|^years worked continuously$",
    "days since it ended": r"^days since the (period|absence|fertility)",
    "months with the employer": r"^months with the employer$",
    "which child the treatment is towards": r"^which of her children",
}

# How long one module may take; past it the module adds no cases (and says so).
LIMIT = 300

NUMBER = re.compile(r"-?\d+(\.\d+)?")


def l4_version() -> str:
    try:
        return subprocess.run(["l4", "--version"], capture_output=True, text=True, check=False).stdout.strip()
    except OSError:
        return "no-l4"


def coverage(module: str, modules: Path, cache: Path, state: str, version: str) -> dict:
    """`l4 coverage --json --all` of one module, cached."""
    key = hashlib.sha256(f"{state}\0{version}\0{module}".encode()).hexdigest()[:24]
    hit = cache / f"coverage-{key}.json"
    if hit.exists():
        return json.loads(hit.read_text())
    env = dict(os.environ, JL4_LIBRARY_PATH=str(modules))
    report: dict = {"decisions": [], "error": "no output"}
    # every witness first; a file too big for that gets the first witnesses
    for extra, limit in ((["--all"], LIMIT), ([], LIMIT)):
        try:
            r = subprocess.run(["l4", "coverage", "--json", *extra, "--timeout", "5",
                                str(modules / f"{module}.l4")],
                               capture_output=True, text=True, env=env, timeout=limit, check=False)
        except subprocess.TimeoutExpired:
            report = {"decisions": [], "error": f"coverage ran past {limit} s"}
            continue
        try:
            report = json.loads(r.stdout)
            break
        except json.JSONDecodeError:
            report = {"decisions": [], "error": (r.stderr.strip().splitlines() or ["no output"])[-1]}
    cache.mkdir(parents=True, exist_ok=True)
    tmp = hit.with_suffix(".tmp")
    tmp.write_text(json.dumps(report))
    tmp.replace(hit)
    return report


def witnessed(report: dict) -> dict[str, set[float]]:
    """Every number a witness gives each input."""
    out: dict[str, set[float]] = {}
    for dec in report.get("decisions", []):
        for bucket in dec.get("buckets", []):
            for w in bucket.get("witnesses", []):
                for name, v in w.get("inputs", {}).items():
                    if isinstance(v, str) and NUMBER.fullmatch(v.strip()):
                        out.setdefault(name, set()).add(float(v))
    return out


def values_for(q: Q.Question, reports: list[dict]) -> dict[str, list[Any]]:
    """The boundary values of each of q's number facts, inside its range."""
    out: dict[str, list[Any]] = {}
    for f in q.fields:
        pattern = ALIASES.get(f.name)
        if f.kind not in ("int", "num") or not pattern:
            continue
        found: set[float] = set()
        for rep in reports:
            for name, vs in witnessed(rep).items():
                if re.search(pattern, name):
                    found |= vs
        lo = f.lo if f.lo is not None else float("-inf")
        hi = f.hi if f.hi is not None else float("inf")
        keep = sorted(v for v in found if lo <= v <= hi and v != f.simplest)
        if f.kind == "int":
            keep = sorted({int(v) for v in keep if v == int(v)})
        if keep:
            out[f.name] = keep
    return out


def cases_for(q: Q.Question, values: dict[str, list[Any]]) -> list[tuple[str, dict]]:
    """A case per boundary value, on the simplest case and on each flip of a
    yes-or-no fact; ids b0, b1, …"""
    bases = [q.simplest()]
    for f in q.fields:
        if f.kind == "bool":
            bases.append({**q.simplest(), f.name: not f.simplest})
    out, seen = [], set()
    for name, vs in values.items():
        for base in bases:
            for v in vs:
                case = {**base, name: v}
                key = json.dumps(case, sort_keys=True, default=str)
                if key not in seen:
                    seen.add(key)
                    out.append((f"b{len(out)}", case))
    return out


def boundary_cases(questions: list[Q.Question], modules: Path, cache: Path, state: str,
                   workers: int = 4, say: Callable[[str], None] = lambda s: None
                   ) -> dict[str, list[tuple[str, dict]]]:
    """Each rights question's boundary cases, by its key."""
    asked = [q for q in questions if q.area != "salary" and not q.shared]
    mods = sorted({s.module for q in asked for s in q.asked() if s.module})
    version = l4_version()
    reports: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(max(1, workers)) as ex:
        futs = {ex.submit(coverage, m, modules, cache, state, version): m for m in mods}
        for k, fut in enumerate(cf.as_completed(futs), 1):
            m = futs[fut]
            try:
                reports[m] = fut.result()
            except Exception as exc:  # a module the solver cannot cover adds no cases
                reports[m] = {"decisions": [], "error": repr(exc)}
            say(f"coverage {k}/{len(mods)}: {m}")
    for m in mods:
        if reports[m].get("error"):
            say(f"coverage gave {m} no cases: {reports[m]['error']}")
    out = {}
    for q in asked:
        vals = values_for(q, [reports[s.module] for s in q.asked() if s.module in reports])
        out[q.key] = cases_for(q, vals)
    return out
