"""Run the L4 toolchain over every .l4 file and keep what it says.

For each file under l4/ this writes, to build/l4/<same path>:

  .run.json      `l4 run --json`  — diagnostics and every #EVAL/#ASSERT result
  .render.html   `l4 render`      — L4's own rendering of the rules as a document
  .graph.dot     `l4 state-graph` — each regulative rule as a state diagram (GraphViz)

A root (l4/roots/*root.l4) and a tests file (l4/tests/) get the first only:
they are checked, not rendered. A library module with a tests file
(l4/tests/<name>-tests.l4) is checked through it (`tested_through`).

A file's outputs are keyed by its own bytes, the bytes of every module it
imports, transitively, wherever it lives (MMS-524: any file may import any
other), and the compiler's own identity, so a changed rule or a changed
compiler is a different key and a stale reading cannot be served. Nothing
else can change what `l4 run` says about a file: its neighbours in the
directory are not keyed, so adding a document re-checks that document and
what imports it, not the whole collection (2026-10-21: a merge of one batch
re-checked ~35 agreements, 9–15 minutes).

ONE CACHE FOR EVERY WORKTREE (MMS-617). Besides build/l4, each output set
is kept under its key in a store shared by every worktree of the repository
(`<git common dir>/l4-cache/`, or `$L4_CACHE`; `L4_CACHE=off` turns it off).
A check whose key is in the store is copied from it instead of compiled, so
a new worktree, or a branch just rebased onto main, compiles only the files
whose key no worktree has computed yet. The key is what makes sharing safe:
it already names everything that decides the outputs, and none of them
carries a path. An entry is written in a temporary directory and renamed
into place whole, so two runs sharing the store never see half of one. The
store only grows; deleting it is always safe and costs a cold run.

Every run has l4/modules/ on JL4_LIBRARY_PATH (tools/modules.py): the
compiler finds an import by its bare name, and that directory holds every
module under its one name.

The compiler is `$L4` if set, else `l4` on PATH. toolchain/L4_COMMIT pins the
legalese/l4-ide revision; toolchain/fetch-l4.sh installs Legalese's build of it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import modules  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
L4_DIR = ROOT / "l4"
OUT = ROOT / "build" / "l4"
FIXED_NOW = "2026-06-01T00:00:00Z"   # the corpus snapshot's date


def compiler() -> str:
    exe = os.environ.get("L4") or shutil.which("l4")
    if not exe:
        sys.exit("l4 not found: set $L4 or put it on PATH (toolchain/fetch-l4.sh)")
    return exe


def compiler_id(exe: str) -> str:
    h = hashlib.sha256(Path(exe).resolve().read_bytes()).hexdigest()[:16]
    return h


def files() -> list[Path]:
    """Every .l4 file but l4/modules/, which holds only links: each is a
    module's one name for IMPORT (tools/modules.py, MMS-776), and its target
    is run where it lives."""
    return sorted(p for p in L4_DIR.rglob("*.l4")
                  if not p.is_symlink() and p.parent != modules.MODULES)


IMPORT_RE = re.compile(r"^IMPORT\s+`?([^`\n]+?)`?\s*$", re.M)


def imported(path: Path) -> set[Path]:
    """Every file `path` imports, transitively, resolved the compiler's way:
    beside the importing file, then in l4/modules/. A library the compiler
    carries (prelude, daydate) is no file here and is keyed by the compiler."""
    seen: set[Path] = set()
    todo = [path]
    while todo:
        f = todo.pop()
        for name in IMPORT_RE.findall(f.read_text(encoding="utf-8")):
            for cand in (f.parent / f"{name}.l4", modules.MODULES / f"{name}.l4"):
                if cand.exists():
                    real = cand.resolve()
                    if real not in seen:
                        seen.add(real)
                        todo.append(cand)
                    break
    return seen


def key(path: Path, cid: str) -> str:
    """The compiler, the reference date every run is made at, and the bytes
    of the file and all it imports: a change to any one is a new key, so a
    stored result is never replayed for a run it was not made by (MMS-795:
    the reference date was once left out)."""
    h = hashlib.sha256(cid.encode())
    h.update(b"fixed-now\0" + FIXED_NOW.encode() + b"\0")
    for f in sorted({path.resolve()} | imported(path)):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    h.update(path.name.encode())
    return h.hexdigest()


def shared_store() -> Path | None:
    """The store every worktree shares: `$L4_CACHE`, or l4-cache/ in the
    repository's git common dir (the same directory from every worktree)."""
    env = os.environ.get("L4_CACHE")
    if env == "off":
        return None
    if env:
        return Path(env)
    try:
        r = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT,
                           capture_output=True, text=True)
    except OSError:
        return None
    return (ROOT / r.stdout.strip()).resolve() / "l4-cache" if r.returncode == 0 else None


STORE = shared_store()
PARTS = ("run", "render", "graph")


def stored(k: str) -> Path | None:
    return STORE / k[:2] / k if STORE else None


def fetch(out: dict[str, Path], k: str) -> bool:
    """Copy the outputs stored under `k` into this worktree's build/l4."""
    e = stored(k)
    if e is None or not e.is_dir():
        return False
    out["run"].parent.mkdir(parents=True, exist_ok=True)
    for part in PARTS:
        shutil.copyfile(e / part, out[part])
    out["key"].write_text(k)
    return True


def publish(out: dict[str, Path], k: str) -> None:
    """Store this worktree's outputs under `k`, whole or not at all."""
    e = stored(k)
    if e is None or e.exists() or not all(out[p].exists() for p in PARTS):
        return
    tmp = e.parent / f".tmp-{os.getpid()}-{threading.get_ident()}-{k[:12]}"
    try:
        tmp.mkdir(parents=True)
        for part in PARTS:
            shutil.copyfile(out[part], tmp / part)
        os.rename(tmp, e)
    except OSError:   # another run stored it first, or the store is not writable
        shutil.rmtree(tmp, ignore_errors=True)


def outputs(path: Path) -> dict[str, Path]:
    # by name, not with_suffix: a section file is "1.7.l4", and
    # with_suffix would read ".7" as the suffix and write "1.run.json"
    rel = path.relative_to(L4_DIR)
    stem = rel.name.removesuffix(".l4")
    d = OUT / rel.parent
    return {"run": d / f"{stem}.run.json",
            "render": d / f"{stem}.render.html",
            "graph": d / f"{stem}.graph.dot",
            "key": d / f"{stem}.key"}


BLOCK = re.compile(r"^File:\s*(?P<file>.*?)\n(?P<body>.*?)(?=^File:|\Z)", re.S | re.M)


def diagnostics(raw) -> list[dict]:
    """`l4 run --json` prints each diagnostic as the LSP's text block
    ("File: … Range: 71:5-71:8 … Severity: DiagnosticSeverity_Error …
    Message: …"); split them into {file, range, severity, message}."""
    out = []
    for item in raw or []:
        if isinstance(item, dict):
            out.append(item)
            continue
        text = str(item)
        blocks = list(BLOCK.finditer(text))
        if not blocks:
            out.append({"severity": "error", "range": None, "message": text.strip()})
            continue
        for b in blocks:
            body = b.group("body")
            rng = re.search(r"Range:\s*(\S+)", body)
            sev = re.search(r"Severity:\s*DiagnosticSeverity_(\w+)", body)
            msg = body.split("Message:", 1)[1] if "Message:" in body else body
            out.append({"file": b.group("file").strip(),
                        "range": rng.group(1) if rng else None,
                        "severity": (sev.group(1) if sev else "Error").lower(),
                        "message": "\n".join(l.strip() for l in msg.strip().splitlines()).strip()})
    return out


def own_warnings(data: dict, name: str) -> list[dict]:
    """The compiler's warnings about this file itself (an import's are its
    own file's to answer). A warning is refused like an error: the one kind
    the tree has carried is "AND and OR operators appear at the same
    indentation level", which is a grouping the reader cannot see."""
    return [d for d in data.get("diagnostics", [])
            if d.get("severity") == "warning" and d.get("file") in (None, name)]


def verdict(data: dict, name: str) -> bool:
    """The gate: the file checks, every #ASSERT holds, and the compiler
    warns about nothing in it."""
    return bool(data.get("l4_ok", data.get("ok"))) and all_asserts_hold(data) \
        and not own_warnings(data, name)


def all_asserts_hold(data: dict) -> bool:
    return all(str(r.get("value")).strip().lower() == "true"
               for r in data.get("results", []) if r.get("kind") == "assertion")


TESTS = L4_DIR / "tests"
ROOTS = L4_DIR / "roots"
# The ministry's simulator described in L4 (MMS-523), kept as reference
# material and not as law (MMS-776): no corpus text sits beside it, and it is
# checked through its tests file, as a library is.
SIMULATOR = L4_DIR / "reference" / "educalc"


def tested_through(path: Path) -> Path | None:
    """The tests file a library module (or the simulator's) is checked through, if it has one:
    l4/tests/<name>-tests.l4 imports it and holds every #EVAL and #ASSERT
    about it (the client, 2026-10-22: "assertions about a file should sit
    next to it, not be included in it"). Checking the module on its own as
    well would load it twice, and a root costs ~21 GB a load."""
    t = TESTS / f"{path.name.removesuffix('.l4')}-tests.l4"
    return t if path.parent in (L4_DIR / "lib", ROOTS, SIMULATOR) and t.exists() else None


def is_a_root(path: Path) -> bool:
    """A root (l4/roots/*root.l4, MMS-521): it imports whole families of
    instruments, so it is the heaviest check there is (the root: about a
    minute and 1.5 GB at l4-ide unstable; 25 minutes and 21 GB at the old
    pin, MMS-551). Its page is read
    off its source and its results (tools/roots.py); no text sits beside it
    for `l4 render`'s prose, and it declares no obligation for a state
    graph, so it is checked once and not rendered."""
    return path.parent == ROOTS and path.name.endswith("root.l4")


def is_a_root_or_its_tests(path: Path) -> bool:
    return is_a_root(path) or (path.parent == TESTS and path.name.endswith("root-tests.l4"))


def roots_checked() -> bool:
    """The roots are checked in every build again. They were checked on
    demand only while a root's check cost ~21 GB and 25 minutes (MMS-551);
    at l4-ide unstable it is about a minute and 1.5 GB (2026-10-22).
    L4_ROOTS=skip leaves them out of one run, for a quick local pass."""
    return os.environ.get("L4_ROOTS") != "skip"


def rendered(path: Path) -> bool:
    """Neither a root nor a tests file is rendered: no corpus text sits
    beside either for `l4 render`'s prose."""
    return not is_a_root(path) and path.parent != TESTS


# IMPORTS WITHOUT THEIR TESTS (2026-12-11, MMS-812). `l4 run` reports the
# #ASSERTs and #EVALs of the file it is given and of none it imports, yet it
# type-checks and evaluates every directive of every module the file
# imports; `l4 render` and `l4 state-graph` type-check them too, and render
# spends about half as long again on them (it does not evaluate them). Each
# module's directives are reported by its own run, so no other file's
# outputs depend on them. So each file is compiled against build/l4-lean/:
# l4/ with every directive of every module blanked, with the lines it runs
# on to and the annotations (`@ref`) right above it, which would otherwise
# be left attached to nothing; no line moves. The file itself is copied in
# whole. Measured 2026-12-11 at 17d951a, outputs byte for byte the same:
# circular תשפ"ג/4 (2,509 imported directives) run 213 s to 107, render 187
# to 107; root-tests (11,206) run 666 s to 378. A file whose lean run does
# not pass is run again against l4/, so a failure is reported as the real
# tree has it. What a lean run cannot see is an error in an import's own
# directive: that one fails the import's own run. L4_LEAN=off runs every
# file against l4/ alone.
LEAN = ROOT / "build" / "l4-lean"
DIRECTIVE = re.compile(r"^(\s*)#(ASSERT|EVAL|EVALTRACE|TRACE|CHECK)\b")


def lean_text(text: str, keep=lambda k: False) -> str:
    """`text` with each directive blanked, with the lines it runs on to
    (indented deeper than it, up to the next line that is not; a comment
    among them is kept) and the annotation lines right above it. Line
    numbers do not move. `keep(k)` keeps the k-th directive (from 1) as it
    is: a batch of a file's own directives (BATCHED)."""
    out: list[str] = []
    depth = None
    k = 0
    for line in text.split("\n"):
        m = DIRECTIVE.match(line)
        if m:
            k += 1
            if keep(k):
                depth = None
                out.append(line)
                continue
            depth = len(m.group(1))
            i = len(out) - 1
            while i >= 0 and out[i].lstrip().startswith("@"):
                out[i] = ""
                i -= 1
            out.append("")
            continue
        if depth is not None:
            stripped = line.strip()
            if not stripped:
                out.append(line)
                continue
            if len(line) - len(line.lstrip()) > depth:
                out.append(line if stripped.startswith("--") else "")
                continue
            depth = None
        out.append(line)
    return "\n".join(out)


def lean_on() -> bool:
    return os.environ.get("L4_LEAN") != "off"


def write_lean() -> None:
    """build/l4-lean/: every real .l4 file under l4/ in lean form, and
    l4/modules/'s links as they are (each points into the lean tree beside
    it). A file is rewritten only when its lean form changed."""
    for f in L4_DIR.rglob("*.l4"):
        dest = LEAN / f.relative_to(L4_DIR)
        if f.is_symlink():
            target = os.readlink(f)
            if dest.is_symlink() and os.readlink(dest) == target:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            dest.symlink_to(target)
            continue
        text = lean_text(f.read_text(encoding="utf-8"))
        if dest.is_file() and not dest.is_symlink() and dest.read_text(encoding="utf-8") == text:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
    real = {f.relative_to(L4_DIR) for f in L4_DIR.rglob("*.l4")}
    for f in list(LEAN.rglob("*.l4")):
        rel = f.relative_to(LEAN)
        if rel.parts[0] != "runs" and rel not in real:
            f.unlink()


class Compile:
    """Where one file's commands run: in l4/ (lean=False), or in a directory
    of its own under build/l4-lean/runs/ holding the file itself, whole,
    with build/l4-lean/modules/ on the library path. The compiler looks for
    an import beside the file, then on the library path, and every module is
    there under its one name (tools/modules.py), so it finds the same
    module either way, read lean."""

    def __init__(self, path: Path, exe: str, lean: bool):
        self.path, self.exe, self.lean, self.dir = path, exe, lean, None

    def __enter__(self):
        if self.lean:
            (LEAN / "runs").mkdir(parents=True, exist_ok=True)
            self.dir = Path(tempfile.mkdtemp(dir=LEAN / "runs"))
            shutil.copyfile(self.path, self.dir / self.path.name)
        return self

    def __exit__(self, *exc):
        if self.dir:
            shutil.rmtree(self.dir, ignore_errors=True)

    def __call__(self, *args: str) -> subprocess.CompletedProcess:
        cwd = self.dir if self.lean else self.path.parent
        env = {**os.environ, "JL4_LIBRARY_PATH": str(LEAN / "modules")} if self.lean else modules.env()
        return subprocess.run([self.exe, *args, self.path.name], cwd=cwd,
                              capture_output=True, text=True, env=env)


REGULATIVE = re.compile(r"\b(PARTY|MUST|MAY|SHANT|DO|HENCE|LEST|BREACH|FULFILLED)\b")


def run_one(path: Path, exe: str, cid: str) -> tuple[Path, bool, bool]:
    out = outputs(path)
    k = key(path, cid)
    if out["key"].exists() and out["key"].read_text() == k:
        ok = verdict(json.loads(out["run"].read_text()), path.name)
        clean = True
        if not out["graph"].exists():
            if not rendered(path):
                out["graph"].write_text("", encoding="utf-8")
            else:
                with Compile(path, exe, lean_on()) as c:
                    text, clean = graph(path, c)
                out["graph"].write_text(text, encoding="utf-8")
        if clean:
            publish(out, k)
        return path, ok, False
    if fetch(out, k):
        return path, verdict(json.loads(out["run"].read_text()), path.name), False
    out["run"].parent.mkdir(parents=True, exist_ok=True)
    data, killed_by, render, graph_text, failed = compile_one(path, exe, lean_on())
    if lean_on() and not data["ok"] and not killed_by:
        # a failure is reported as the real tree has it (a kill is no
        # verdict, and the real tree would only need more memory)
        data, killed_by, render, graph_text, failed = compile_one(path, exe, False)
        if data["ok"]:
            # the lean tree broke what the real one holds: a fault in
            # lean_text, never in the file; say so, the result stands
            print(f"note: {path.relative_to(ROOT)} failed against build/l4-lean "
                  f"and passed against l4/", file=sys.stderr, flush=True)
    out["run"].write_text(json.dumps(data, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    out["render"].write_text(render, encoding="utf-8")
    out["graph"].write_text(graph_text, encoding="utf-8")
    if failed and not killed_by:
        # a render or a state graph that failed or was killed is no
        # output of the file: its verdict stands, but the empty page is
        # neither kept nor published, so the next run makes it again
        # rather than replaying it (MMS-795)
        print(f"{path}: l4 {failed} failed; not kept", file=sys.stderr)
        out["key"].unlink(missing_ok=True)
        return path, bool(data.get("ok")), True
    if killed_by:
        # killed by a signal (the out-of-memory killer, 2026-11-12): not a
        # verdict on the file, so it is neither kept nor published, and the
        # next run checks the file again rather than replaying the kill
        out["key"].unlink(missing_ok=True)
        return path, False, True
    out["key"].write_text(k)
    publish(out, k)
    return path, bool(data.get("ok")), True


def compile_one(path: Path, exe: str, lean: bool) -> tuple[dict, int, str, str, str]:
    """`l4 run`, `l4 render` and `l4 state-graph` on one file: its run's
    record, the signal that killed the run (0 if none), the render, the
    graph, and which of render and state-graph failed ("" if neither)."""
    with Compile(path, exe, lean) as c:
        if batched(path):
            data, killed_by = run_in_batches(path, exe, lean)
        else:
            data, killed_by = run_record(path, c("run", "--json", f"--fixed-now={FIXED_NOW}"))
        data["diagnostics"] = diagnostics(data.get("diagnostics"))
        # each result keeps the line it came from, so a reader can find it by
        # its text when a later edit has moved it (the roots are checked on
        # demand, and their results outlive edits to their tests files)
        src = path.read_text(encoding="utf-8").splitlines()
        for res in data.get("results", []):
            m = re.match(rf"{re.escape(path.name)}:(\d+):", str(res.get("range", "")))
            if m and 0 < int(m.group(1)) <= len(src):
                res["line"] = src[int(m.group(1)) - 1].strip()
        # l4's own `ok` stays true when an #ASSERT comes back FALSE or the
        # compiler warns; the gate here is all three (`verdict`)
        data["l4_ok"] = bool(data.get("ok"))
        data["ok"] = verdict(data, path.name)
        if killed_by:
            data["ok"] = False
            data["diagnostics"] = list(data.get("diagnostics") or []) + [
                {"severity": "error", "message": f"killed by signal {killed_by}"}]
        if not rendered(path):
            return data, killed_by, "", "", ""
        rr = c("render", "--format", "html", f"--fixed-now={FIXED_NOW}")
        text, graphed = graph(path, c)
        failed = "render" if rr.returncode != 0 else "" if graphed else "state-graph"
        return data, killed_by, rr.stdout if rr.returncode == 0 else "", text, failed


def run_record(path: Path, r: subprocess.CompletedProcess) -> tuple[dict, int]:
    """`l4 run --json`'s record, and the signal that killed it (0 if none)."""
    killed_by = -r.returncode if r.returncode < 0 else 0
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        killed = f"killed by signal {killed_by}" if killed_by else ""
        data = {"file": path.name, "ok": False, "results": [],
                "diagnostics": [{"severity": "error",
                                 "message": (r.stdout + r.stderr).strip() or killed}]}
    return data, killed_by


def run_in_batches(path: Path, exe: str, lean: bool) -> tuple[dict, int]:
    """A BATCHED file's run: each batch of its directives in a run of its
    own, one after another, under the compacting collector, and the batches'
    records merged into one: every result, each diagnostic once, and `ok`
    only if every batch's is. A batch killed by a signal stops the run."""
    size = batched(path)[0]
    text = path.read_text(encoding="utf-8")
    count = sum(1 for line in text.split("\n") if DIRECTIVE.match(line))
    env = {**os.environ, "JL4_LIBRARY_PATH": str(LEAN / "modules")} if lean else modules.env()
    env["GHCRTS"] = (env.get("GHCRTS", "") + " -c").strip()
    merged: dict = {}
    seen: set[str] = set()
    for first in range(1, max(count, 1) + 1, size):
        last = first + size - 1
        (LEAN / "runs").mkdir(parents=True, exist_ok=True)
        d = Path(tempfile.mkdtemp(dir=LEAN / "runs"))
        try:
            (d / path.name).write_text(lean_text(text, lambda k: first <= k <= last),
                                        encoding="utf-8")
            r = subprocess.run([exe, "run", "--json", f"--fixed-now={FIXED_NOW}", path.name],
                               cwd=d, capture_output=True, text=True, env=env)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        data, killed_by = run_record(path, r)
        if not merged:
            merged = {**data, "results": [], "diagnostics": []}
        merged["ok"] = bool(merged.get("ok")) and bool(data.get("ok"))
        merged["results"] += data.get("results") or []
        for diag in data.get("diagnostics") or []:
            k = json.dumps(diag, sort_keys=True, ensure_ascii=False)
            if k not in seen:
                seen.add(k)
                merged["diagnostics"].append(diag)
        if killed_by:
            return merged, killed_by
    return merged, 0


NO_RULES = "No regulative rules found"


def graph(path: Path, c: Compile) -> tuple[str, bool]:
    """Every MUST/MAY/SHANT the file declares, as L4's own state diagram,
    and whether `l4 state-graph` answered: with a graph, or with its exit 1
    and "No regulative rules found in module", which is an empty graph and
    no failure (MMS-795). A file with no word of a regulative rule in it
    declares none, so it is not asked: 331 of the 766 rendered files at
    21d89ed, each a full type-check of the file and its imports."""
    if not REGULATIVE.search(path.read_text(encoding="utf-8")):
        return "", True
    g = c("state-graph")
    answered = g.returncode == 0 or (g.returncode > 0 and NO_RULES in g.stdout + g.stderr)
    return (g.stdout if g.returncode == 0 else ""), answered


# What a check costs is the source it compiles: the file and everything it
# imports. Measured at l4-ide unstable (17d951a), 2026-12-11, against the lean
# imports (build/l4-lean), as Linux's peak resident memory of `l4 run`:
#   the follow-up committee's annex (0.51 MB imported)     0.22 GB
#   the salary tables of 2015 (2.05 MB)                     2.22 GB
#   circular תשפ"ג/4 (3.67 MB)                               3.39 GB
#   ofek-hadash-root-tests (4.39 MB)                        3.79 GB
#   agreements-root-tests (7.60 MB)                         5.30 GB
#   circulars-root-tests (10.09 MB)                         5.26 GB
#   root-tests (16.49 MB)                                  8.03 GB (9.4 with its imports' tests)
# About 1 GB per MB up to 4 MB and well under half that above, so the
# estimate below sits over every point. The old flat 1.5 GB per MB put the
# root's tests at 25 GB, past the whole 16 GB runner, so it ran alone and
# held the other three cores idle (MMS-812).
# Each check still reserves what it is estimated to need out of the
# machine's memory, and one that needs more than all of it runs alone.
GB_BASE = 0.5
GB_PER_MB_FIRST = 1.0
GB_PER_MB_AFTER = 0.4
FIRST_MB = 4.0


# The checks too big for one process, run in batches (MMS-922). The salary
# root's tests peaked at 16.0 GB in one `l4 run` (l4 7c8a28c, lean imports,
# 20.12.2026), all of GitHub's 16 GB runner, which took the runner down: its
# imports hold 2.4 GB live, and every check forces more of them, which stays
# live to the end of the run (checks 11-40 hold 2.7 GB alone, 5.9 GB after
# checks 1-10 in one run; all 163, 14.8 GB). So each batch of a file's
# directives is its own `l4 run`, one after another, with every other
# directive blanked (`lean_text`'s `keep`, so no line moves), under GHC's
# compacting collector (`-c`), which holds about the live data where the
# default copying one holds twice it: checks 101-163 alone peak at 7.9 GB
# with it, 14.1 without, in 7:00 against 5:04. Their records are merged
# into the file's one record. The value is the batch's size and the
# estimate the scheduler reserves for one batch. The root's own tests joined
# them with the staffing procedures (MMS-947): in one run they peaked at
# 13.0 GB, and once past the 14 a container has, where the estimate is 9.8.
BATCHED = {"l4/tests/salary-root-tests.l4": (40, 9.0),
           "l4/tests/root-tests.l4": (40, 9.0)}


def batched(path: Path) -> tuple[int, float] | None:
    full = path.resolve()
    if not full.is_relative_to(ROOT):  # a file outside the tree, as a test writes
        return None
    return BATCHED.get(full.relative_to(ROOT).as_posix())


def estimated_gb(path: Path) -> float:
    if batched(path):
        return batched(path)[1]
    mb = sum(f.stat().st_size for f in imported(path) | {path.resolve()}) / 1e6
    return (GB_BASE + GB_PER_MB_FIRST * min(mb, FIRST_MB)
            + GB_PER_MB_AFTER * max(mb - FIRST_MB, 0.0))


def memory_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):
        return 8.0


def recorded_key(path: Path, cid: str) -> str:
    """The key build/l4 holds for `path` once it is up to date: its own, or,
    for a module checked through its tests file, its own and the tests
    file's (`record_through`)."""
    t = tested_through(path)
    return key(path, cid) + ("+" + key(t, cid) if t else "")


def unreported(path: Path, tests: Path) -> list[dict]:
    """A directive in a module checked through its tests file is evaluated
    and never reported: `l4 run` reports the #ASSERTs of the file it is
    given and of none it imports, and a FALSE one there exits 0 (checked
    at l4-ide 17d951a, 2026-12-11). So each is an error here; it
    belongs in the tests file."""
    return [{"file": path.name, "range": f"{n}:1-{n}:1", "severity": "error",
             "message": f"#{m.group(2)} in a module checked through "
                        f"{tests.relative_to(ROOT)}: its result is never reported, "
                        f"so it belongs in the tests file"}
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if (m := DIRECTIVE.match(line))]


def record_through(path: Path, tests: Path, cid: str) -> tuple[Path, bool, bool]:
    """A module checked through its tests file: the compiler checked it when
    the tests file imported it, so its outputs are what that check said of
    this file — its own diagnostics, no results (they are the tests').
    Its record is read off the tests file's check, so it is keyed by that
    file too: keyed by the module alone, it kept a failing record after the
    tests were fixed (MMS-617)."""
    out = outputs(path)
    k = recorded_key(path, cid)
    if out["key"].exists() and out["key"].read_text() == k:
        return path, verdict(json.loads(out["run"].read_text()), path.name), False
    t = json.loads(outputs(tests)["run"].read_text())
    own = [d for d in t.get("diagnostics", []) if str(d.get("file", "")).endswith(path.name)]
    own += unreported(path, tests)
    data = {"file": path.name, "checked through": str(tests.relative_to(ROOT)),
            "l4_ok": bool(t.get("l4_ok")) and not any(d.get("severity") == "error" for d in own),
            "results": [], "diagnostics": own}
    data["ok"] = verdict(data, path.name)
    out["run"].parent.mkdir(parents=True, exist_ok=True)
    out["run"].write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    out["render"].write_text("", encoding="utf-8")
    out["graph"].write_text("", encoding="utf-8")
    out["key"].write_text(k)
    return path, bool(data["ok"]), True


def is_kept(path: Path, cid: str) -> bool:
    out = outputs(path)
    k = key(path, cid)
    if out["key"].exists() and out["key"].read_text() == k:
        return True
    e = stored(k)
    return e is not None and e.is_dir()


def main(argv: list[str]) -> int:
    exe = compiler()
    cid = compiler_id(exe)
    if lean_on():
        write_lean()
    targets = [Path(a).resolve() for a in argv] or files()
    if not argv and not roots_checked():
        skipped = [p for p in targets if is_a_root_or_its_tests(p)]
        targets = [p for p in targets if not is_a_root_or_its_tests(p)]
        print(f"skip {len(skipped)} roots and their tests (L4_ROOTS=skip)", flush=True)
    jobs = int(os.environ.get("JOBS", os.cpu_count() or 2))
    budget = float(os.environ.get("L4_MEMORY_GB", memory_gb() - 2))
    bad = []
    # the roots last, and the heaviest first among the rest, so that the
    # light checks fill the memory the heavy ones leave
    # a module with a tests file is checked through it, after it
    through = {p: tested_through(p) for p in targets if tested_through(p)}
    for t in through.values():
        if t.resolve() not in targets:
            targets.append(t.resolve())
    order = sorted((p for p in targets if p not in through),
                   key=lambda p: (is_a_root(p), -estimated_gb(p)))

    def report(path, ok, fresh, seconds=None):
        rel = path.relative_to(ROOT)
        took = f" {seconds:.0f}s" if seconds is not None else ""
        print(f"{'ok ' if ok else 'ERR'} {'ran ' if fresh else 'kept'} {rel}{took}", flush=True)
        if not ok:
            bad.append(rel)

    # SCHEDULING (2026-12-11). Each worker takes the heaviest check still
    # waiting that fits the memory the running checks leave. Before, each
    # worker took the next check in order and then waited for it to fit, so
    # the three tests files that import the whole law (each estimated above
    # the budget) held three workers idle while the first ran: a cold run
    # began with about an hour on one core (MMS-812). A check estimated at
    # the whole budget still runs alone: while it is first in line, nothing
    # new starts. The checks already kept are read off first, in no turn.
    # Each line is printed when its check ends, with the seconds it took.
    lock = threading.Condition()
    # what the running checks hold, and how many run. Counted, not compared
    # to 0.0: the sum of fractional reservations does not return to exactly
    # 0, and a root waited on 2e-15 GB forever (2026-10-22)
    held = {"gb": 0.0, "running": 0}
    waiting: list[tuple[Path, float]] = []
    for p in order:
        if is_kept(p, cid):
            report(*run_one(p, exe, cid))
        else:
            waiting.append((p, min(estimated_gb(p), budget)))

    def take():
        with lock:
            while True:
                if not waiting:
                    return None
                if held["running"] == 0:
                    pick = 0
                elif waiting[0][1] >= budget:
                    pick = None   # the whole budget is next: let the rest drain
                else:
                    pick = next((i for i, (_, need) in enumerate(waiting)
                                 if held["gb"] + need <= budget + 1e-9), None)
                if pick is not None:
                    p, need = waiting.pop(pick)
                    held["gb"] += need
                    held["running"] += 1
                    return p, need
                lock.wait()

    def worker():
        while (job := take()) is not None:
            p, need = job
            t = time.monotonic()
            try:
                result = run_one(p, exe, cid)
            except Exception as e:  # noqa: BLE001 - the file's failure, not the run's
                print(f"{p.relative_to(ROOT)}: {e!r}", file=sys.stderr, flush=True)
                result = (p, False, True)
            finally:
                with lock:
                    held["gb"] -= need
                    held["running"] -= 1
                    if held["running"] == 0:
                        held["gb"] = 0.0
                    lock.notify_all()
            with lock:
                report(*result, time.monotonic() - t)

    threads = [threading.Thread(target=worker) for _ in range(max(1, jobs))]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for p, t in through.items():
        report(*record_through(p, t, cid))
    if bad:
        print(f"\n{len(bad)} file(s) did not check, had a failing #ASSERT or a compiler warning:")
        for b in bad:
            print("  ", b)
        return 1
    print(f"\n{len(targets)} file(s) check, every #ASSERT holds and nothing warns")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
