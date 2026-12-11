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
import threading
from concurrent.futures import ThreadPoolExecutor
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
                clean = write_graph(path, exe, out["graph"])
        if clean:
            publish(out, k)
        return path, ok, False
    if fetch(out, k):
        return path, verdict(json.loads(out["run"].read_text()), path.name), False
    out["run"].parent.mkdir(parents=True, exist_ok=True)
    cwd = path.parent
    r = subprocess.run([exe, "run", "--json", f"--fixed-now={FIXED_NOW}",
                        path.name], cwd=cwd, capture_output=True, text=True, env=modules.env())
    killed_by = -r.returncode if r.returncode < 0 else 0
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError:
        killed = f"killed by signal {killed_by}" if killed_by else ""
        data = {"file": path.name, "ok": False, "results": [],
                "diagnostics": [{"severity": "error",
                                 "message": (r.stdout + r.stderr).strip() or killed}]}
    data["diagnostics"] = diagnostics(data.get("diagnostics"))
    # each result keeps the line it came from, so a reader can find it by
    # its text when a later edit has moved it (the roots are checked on
    # demand, and their results outlive edits to their tests files)
    src = path.read_text(encoding="utf-8").splitlines()
    for r in data.get("results", []):
        m = re.match(rf"{re.escape(path.name)}:(\d+):", str(r.get("range", "")))
        if m and 0 < int(m.group(1)) <= len(src):
            r["line"] = src[int(m.group(1)) - 1].strip()
    # l4's own `ok` stays true when an #ASSERT comes back FALSE or the
    # compiler warns; the gate here is all three (`verdict`)
    data["l4_ok"] = bool(data.get("ok"))
    data["ok"] = verdict(data, path.name)
    if killed_by:
        data["ok"] = False
        data["diagnostics"] = list(data.get("diagnostics") or []) + [
            {"severity": "error", "message": f"killed by signal {killed_by}"}]
    out["run"].write_text(json.dumps(data, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    if not rendered(path):
        out["render"].write_text("", encoding="utf-8")
        out["graph"].write_text("", encoding="utf-8")
    else:
        rr = subprocess.run([exe, "render", "--format", "html",
                             f"--fixed-now={FIXED_NOW}", path.name],
                            cwd=cwd, capture_output=True, text=True, env=modules.env())
        out["render"].write_text(rr.stdout if rr.returncode == 0 else "",
                                 encoding="utf-8")
        graphed = write_graph(path, exe, out["graph"])
        if rr.returncode != 0 or not graphed:
            # a render or a state graph that failed or was killed is no
            # output of the file: its verdict stands, but the empty page is
            # neither kept nor published, so the next run makes it again
            # rather than replaying it (MMS-795)
            failed = "render" if rr.returncode != 0 else "state-graph"
            print(f"{path}: l4 {failed} failed; not kept",
                  file=sys.stderr)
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


NO_RULES = "No regulative rules found"


def write_graph(path: Path, exe: str, dest: Path) -> bool:
    """Every MUST/MAY/SHANT the file declares, as L4's own state diagram.
    True when `l4 state-graph` answered: with a graph, or with its exit 1
    and "No regulative rules found in module", which is an empty graph and
    no failure; False when it failed or was killed."""
    g = subprocess.run([exe, "state-graph", path.name], cwd=path.parent,
                       capture_output=True, text=True, env=modules.env())
    dest.write_text(g.stdout if g.returncode == 0 else "", encoding="utf-8")
    return g.returncode == 0 or (g.returncode > 0 and NO_RULES in g.stdout + g.stderr)


# What a check costs is the source it compiles: the file and everything it
# imports. Measured at l4-ide unstable (c9a3fe3), 2026-10-22, as Linux's peak
# resident memory:
#   the completion agreement of 2012 (0.26 MB imported)   0.62 GB
#   circular תש"ף/1 (0.38 MB)                              0.76 GB
#   the agreement of 19.3.2017 (0.74 MB)                   1.46 GB
#   the root (2.03 MB)                                    ≤1.53 GB
# under 1.5 GB per MB. (At the old pin it was ~10 GB per MB, the root 21 GB,
# and a fixed number of checks at once stopped GitHub's 16 GB runner twice.)
# Each check still reserves what it is estimated to need out of the
# machine's memory, and one that needs more than all of it runs alone.
GB_PER_MB_IMPORTED = 1.5
GB_BASE = 0.5


def estimated_gb(path: Path) -> float:
    size = sum(f.stat().st_size for f in imported(path) | {path.resolve()})
    return GB_BASE + GB_PER_MB_IMPORTED * size / 1e6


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
    lock = threading.Condition()
    # what the running checks hold, and how many run: a check larger than
    # the budget waits until none runs. Counted, not compared to 0.0 — the
    # sum of fractional reservations does not return to exactly 0, and a
    # root waited on 2e-15 GB forever (2026-10-22)
    held = {"gb": 0.0, "running": 0}

    def check(p: Path):
        if is_kept(p, cid):
            return run_one(p, exe, cid)
        need = min(estimated_gb(p), budget)
        with lock:
            lock.wait_for(lambda: held["running"] == 0 or held["gb"] + need <= budget + 1e-9)
            held["gb"] += need
            held["running"] += 1
        try:
            return run_one(p, exe, cid)
        finally:
            with lock:
                held["gb"] -= need
                held["running"] -= 1
                if held["running"] == 0:
                    held["gb"] = 0.0
                lock.notify_all()

    def report(path, ok, fresh):
        rel = path.relative_to(ROOT)
        print(f"{'ok ' if ok else 'ERR'} {'ran ' if fresh else 'kept'} {rel}", flush=True)
        if not ok:
            bad.append(rel)

    with ThreadPoolExecutor(jobs) as pool:
        for path, ok, fresh in pool.map(check, order):
            report(path, ok, fresh)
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
