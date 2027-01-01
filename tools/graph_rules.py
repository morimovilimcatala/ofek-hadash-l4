"""The rules of every collection and the graph `l4 explore` gives each (tools/graphs.py).

A RULE here is a definition that says what a party MUST, MAY or SHANT do: one
whose GIVETH is a DEONTIC, or whose body opens with PARTY. `collect` reads
them off the source, by collection, with a few values for each input (every
case of a type, the numbers the rule itself writes), because `l4 explore`
starts from a rule whose inputs are given.

Each module's rules are then explored on their own, in two calls and a
follow-up:

  starts   `l4 lts` from every sampled input; inputs after which the rule
           stands the same are one start.
  graph    `l4 explore` from each start: every position the rule can reach.
  follow   explore refuses an act with an open amount or text ("no finite set
           of values"). At each position where it did, the act is done with
           the value the rule's own PROVIDED asks for, and the graph goes on.

A module's result is kept under build/graphs/rules/<module>.json, keyed as
`make l4` keys its own (the file, all it imports, the compiler) plus this
file's VERSION, so a run explores only what changed.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import l4run  # noqa: E402
import modules  # noqa: E402

ROOT = l4run.ROOT
OUT = ROOT / "build" / "graphs"
VERSION = "1"
# the page's collections, in its order, and where each one's rules are
COLLECTIONS = {
    "circulars": ["circulars", "circulars-sachar", "circulars-tnai-sherut", "shared/circulars"],
    "agreements": ["agreements", "shared/agreements"],
    "takanon": ["takanon", "shared/takanon"],
    "takam": ["takam", "shared/takam"],
    "laws": ["laws"],
    "procedures": ["procedures", "shared/procedures"],
    "letters": ["letters"],
}
# one start's bounds: what is past them is marked as cut, never as the end
BOUNDS = ["--max-states", "1500", "--max-depth", "30", "--max-instants", "24"]
STARTS, EXPLORE = 150, 200        # seconds a call may take
MOST_STARTS = 40                  # sampled inputs per rule
MOST_FOLLOWED = 60                # positions per module where a refused act is done by value
NAME = r"`[^`]+`"
PARTY = r"(?:`[^`]+`|\w+)"


# --- reading the rules off the source -----------------------------------

def bare(text: str) -> str:
    """The source without its comments and descriptions."""
    return "\n".join(re.sub(r"(^|\s)(--|@desc).*$", "", x) for x in text.split("\n"))


def sources(collection: str) -> list[Path]:
    return [p for d in COLLECTIONS[collection]
            for p in sorted((l4run.L4_DIR / d).rglob("*.l4")) if not p.is_symlink()]


@lru_cache(None)
def import_names() -> dict[Path, str]:
    """{file: the name it is imported by}: a dotted takanon section's dashed one."""
    out: dict[Path, str] = {}
    for name, path in modules.wanted()[0].items():
        if "." not in name:
            out[path] = name
    return out


@lru_cache(None)
def types() -> dict[str, list[tuple[str, str, str]]]:
    """{type name: [(module, IS ONE OF or HAS, its body)]}"""
    out: dict[str, list] = {}
    pattern = re.compile(r"^DECLARE\s+(`[^`]+`|\w+)\s+(IS ONE OF|HAS)\s*\n?"
                         r"((?:.*\n?)(?:[ \t]+.*\n?|\n(?=[ \t]+`))*)", re.M)
    for p in l4run.files():
        for m in pattern.finditer(bare(p.read_text(encoding="utf-8"))):
            out.setdefault(m[1].strip("`"), []).append((p.stem, m[2], m[3]))
    return out


def fields(body: str) -> list[tuple[str, str]]:
    return [(a, b.strip()) for a, b in re.findall(
        r"(`[^`]+`|\b[a-z]\w*)\s+IS\s+(?:AN?\s+)?"
        r"((?:LIST OF (?:AN? )?|MAYBE (?:AN? )?)?(?:`[^`]+`|[A-Z]\w+|\w+))", body)]


def cases(body: str) -> list[list[str]]:
    """The constructors of an IS ONE OF, each with the fields it HAS."""
    out, last = [], None
    for line in body.split("\n"):
        has = re.match(r"\s*(`[^`]+`|\w+)\s+HAS\b(.*)$", line)
        if has:
            last = [has[1], has[2]]
            out.append(last)
        elif line.strip() and re.fullmatch(r"(\s*(`[^`]+`|\w+)\s*,?)+", line):
            for c in re.findall(r"`[^`]+`|\w+", line):
                last = [c, ""]
                out.append(last)
        elif last is not None:
            last[1] += "\n" + line
    return out


def values(kind: str, module: str, body: str, depth: int = 0) -> list[str] | None:
    """A few values of a type for the rule `body`, or None where none can be made."""
    kind = kind.strip()
    if kind == "BOOLEAN":
        return ["TRUE", "FALSE"]
    if kind == "NUMBER":
        written = sorted({int(x) for x in re.findall(r"(?<![\w.`/])(\d{1,5})(?![\w.`/%])", body)} | {1})
        years = [n for n in written if 1990 <= n <= 2030]
        others = [n for n in written if n not in years and n not in (1, 100)]
        return [str(n) for n in years[:2]] + ["1", "100"] + [str(n) for n in others[:3]]
    if kind == "STRING":
        return list(dict.fromkeys(re.findall(r'(?:EQUALS|IS)\s+("(?:[^"\\]|\\.)*")', body)))[:4] or ['"x"']
    if kind == "DATE":
        return ["(DATE_FROM_DMY 1 9 2020)", "(DATE_FROM_DMY 1 9 2024)"]
    if kind == "TIME":
        return ["(Time 8 0 0)"]
    if kind.startswith("LIST OF"):
        v = values(re.sub(r"LIST OF (AN? )?", "", kind), module, body, depth + 1)
        return ["(LIST " + v[0] + ")"] if v else ["EMPTY"]
    if kind.startswith("MAYBE"):
        v = values(re.sub(r"MAYBE (AN? )?", "", kind), module, body, depth + 1)
        return (["(JUST " + v[0] + ")"] if v else []) + ["NOTHING"]
    declared = types().get(kind.strip("`"))
    if not declared or depth > 4:
        return None
    _, form, inside = next((d for d in declared if d[0] == module), declared[0])
    if form == "IS ONE OF":
        out = []
        for case, rest in cases(inside):
            parts = [values(t, module, body, depth + 1) for _, t in fields(rest)]
            if all(parts):
                out.append(case if not parts else "(" + case + " " + " ".join(v[0] for v in parts) + ")")
        return out or None
    parts = [values(t, module, body, depth + 1) for _, t in fields(inside)]
    if not parts or not all(parts):
        return None
    name = kind if kind.startswith("`") or " " not in kind else f"`{kind}`"
    first = [v[0] for v in parts]
    rows = [first, [v[1] if len(v) > 1 and v[0] == "TRUE" else v[0] for v in parts]]
    for i, v in enumerate(parts):                   # one field moved at a time
        rows += [first[:i] + [x] + first[i + 1:] for x in v[1:3]]
    return ["(" + name + " OF " + ", ".join(r) + ")" for r in rows][:24 if depth == 0 else 3]


def rules_of(path: Path) -> list[dict]:
    """The rules a file defines, each with the starts to explore it from."""
    raw = path.read_text(encoding="utf-8").split("\n")
    lines = bare("\n".join(raw)).split("\n")
    name = import_names().get(path.resolve(), path.stem)
    out, i = [], 0
    while i < len(lines):
        m = re.match(r"^(DECIDE\s+)?(`[^`]+`)(.*)$", lines[i])
        if not m:
            i += 1
            continue
        end = i + 1
        while end < len(lines) and (not lines[end].strip() or lines[end][0] in " \t"):
            end += 1
        top = i
        while top > 0 and re.match(r"^(GIVEN|GIVETH|@|\s+[`\w])", lines[top - 1]):
            top -= 1
        head, body = "\n".join(lines[top:i]), "\n".join(lines[i:end])
        if "DEONTIC" in head or ("GIVETH" not in head and re.search(r"^\s*[\(\s]*PARTY\b", body, re.M)
                                 and re.search(r"\b(MUST|MAY|SHANT|DO)\b", body)):
            given = re.sub(r"@(desc|ref|export).*", "", re.split(r"\bGIVETH\b", head)[0]).replace("GIVEN", "")
            inputs = [values(t, path.stem, body) for _, t in fields(given)]
            starts = []
            if all(v is not None for v in inputs):
                combos = list(itertools.islice(itertools.product(*inputs), 4000))
                if len(combos) > MOST_STARTS:
                    combos = [combos[int(k * len(combos) / MOST_STARTS)] for k in range(MOST_STARTS)]
                starts = [" ".join((m[2], *c)) for c in combos]
            out.append({"module": name, "file": path.relative_to(ROOT).as_posix(), "line": i + 1,
                        "name": m[2], "body": body, "refs": refs(raw, i), "starts": starts})
        i = end
    return out


def refs(lines: list[str], i: int) -> list[str]:
    """The @ref of the rule defined on line i, or the nearest one above it."""
    out: list[str] = []
    for j in range(i, max(-1, i - 14), -1):
        if "@ref" in lines[j]:
            out += re.findall(r"(?:akn|law):(\S+)", lines[j])
        elif out and j < i - 3 and not lines[j].startswith(("GIV", "@", " ", "--")):
            break
    for j in range(i, -1, -1):
        if out:
            break
        out = re.findall(r"(?:akn|law):(\S+)", lines[j])
    return list(dict.fromkeys(out))


@lru_cache(None)
def collect() -> dict[str, list[dict]]:
    """{collection: its rules}"""
    return {c: [r for p in sources(c) for r in rules_of(p)] for c in COLLECTIONS}


# --- exploring them -----------------------------------------------------

def l4(args: list[str], directory: Path, timeout: int | None = None) -> tuple[str | None, str]:
    """(stdout, stderr) of one run with every module's lean form on the
    library path, so an import's own directives are not evaluated again;
    stdout is None where the call ran out of time."""
    env = {**os.environ, "JL4_LIBRARY_PATH": str(l4run.LEAN / "modules")}
    try:
        r = subprocess.run([l4run.compiler(), *args], cwd=directory, capture_output=True, text=True,
                           env=env, timeout=timeout)
        return r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return None, "timeout"


def as_list(out: str | None) -> list[dict] | None:
    try:
        d = json.loads(out or "")
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, list) else [d]


def many(args: list[str], directory: Path, module: str, traces: list[str], timeout: int) -> list[tuple[dict | None, str]]:
    """One answer per trace, in one call; where the call fails, each half on
    its own, down to the trace that fails alone."""
    f = directory / "traces.l4"
    f.write_text(f"IMPORT `{module}`\n\n" + "\n".join(traces), encoding="utf-8")
    out, err = l4([args[0], "--json", f.name, *args[1:]], directory, timeout)
    got = as_list(out)
    if got is not None and len(got) == len(traces):
        return [(x, "") for x in got]
    if len(traces) == 1:
        return [(None, err[-400:] or "no answer")]
    half = len(traces) // 2
    return (many(args, directory, module, traces[:half], timeout)
            + many(args, directory, module, traces[half:], timeout))


def standing(x: dict) -> str:
    act = lambda a: (a.get("modal"), a.get("party"), a["action"])  # noqa: E731
    return json.dumps([x["standing"]["status"], sorted(map(act, x["owed"])),
                       sorted(json.dumps(a["then"], sort_keys=True) for a in x["advancing"])], ensure_ascii=False)


def explore(rules: list[dict]) -> dict:
    """One module's graphs: {rule name: {"graphs": [...], "starts": n, "settled at the start": n}}"""
    module = rules[0]["module"]
    out = {r["name"]: {"starts": len(r["starts"]), "fulfilled": 0, "failed": "", "graphs": []} for r in rules}
    (OUT / "runs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT / "runs") as tmp:
        d = Path(tmp)
        calls = [(r["name"], c) for r in rules for c in r["starts"]]
        keep, seen = [], set()
        answers = many(["lts"], d, module, [f"#TRACE {c} AT 0 WITH\n" for _, c in calls], STARTS) if calls else []
        for (name, call), (x, why) in zip(calls, answers):
            if x is None:
                out[name]["failed"] = why
            elif x["standing"]["status"] == "fulfilled":
                out[name]["fulfilled"] += 1
            elif (name, standing(x)) not in seen:
                seen.add((name, standing(x)))
                keep.append((name, call))
        graphs = many(["explore", *BOUNDS], d, module, [f"#TRACE {c} AT 0 WITH\n" for _, c in keep], EXPLORE) if keep else []
        kept = []
        for (name, call), (x, why) in zip(keep, graphs):
            if x is None:
                out[name]["failed"] = why
            else:
                kept.append({"call": call, "graph": x, "follow": []})
                out[name]["graphs"].append(kept[-1])
        follow(module, d, kept)
    for r in out.values():
        r["graphs"] = [joined(g) for g in r["graphs"]]
    return out


def joined(g: dict) -> dict:
    """explore's graph with what followed each refused act grafted on:
    nodes [standing, residual], edges [from, to, what happened]."""
    nodes, edges = [], []

    def add(x: dict) -> int:
        at = len(nodes)
        for s in x["states"]:
            r = s["residual"].strip()
            kind = "breached" if s.get("breached") or "BREACHED" in r[:20] else "fulfilled" if r.startswith("FULFILLED") else "open"
            nodes.append([kind, re.sub(r"\s+", " ", r)[:420]])
        edges.extend([t["from"] + at, t["to"] + at, t["label"]] for t in x["transitions"] if t["from"] != t["to"])
        return at

    add(g["graph"])
    for f in g["follow"]:
        at = add(f["graph"])
        edges.append([f["state"], at, f"PARTY {f['party']} DOES {f['act']} {' '.join(f['values'])}"])
    return {"call": g["call"], "nodes": nodes, "edges": edges,
            "cut": bool(g["graph"]["coverage"]["refused"]) and not g["follow"]}


# --- an act explore refuses, done by value ------------------------------

def balanced(s: str, i: int) -> str | None:
    """The bracketed group that starts at s[i], or the one token there."""
    if s[i] != "(":
        m = re.match(r'`[^`]+`(\'s `[^`]+`)*|"(?:[^"\\]|\\.)*"|[\w.\-]+', s[i:])
        return m[0] if m else None
    depth, name, text = 0, False, False
    for j in range(i, len(s)):
        ch = s[j]
        if ch == '"' and s[j - 1] != "\\" and not name:
            text = not text
        elif ch == "`" and not text:
            name = not name
        elif not name and not text:
            depth += (ch == "(") - (ch == ")")
            if depth == 0:
                return s[i:j + 1]
    return None


def operands(s: str, i: int) -> tuple[list[str], int]:
    stop = re.compile(r"PROVIDED|WITHIN|BEFORE|HENCE|LEST|\)|\n\s*(R?AND|R?OR)\b|R(AND|OR)\b")
    out: list[str] = []
    while i < len(s):
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s) or stop.match(s, i):
            break
        g = balanced(s, i)
        if not g:
            break
        out.append(g)
        i += len(g)
    return out, i


def tries(residual: str, party: str, act: str) -> list[list[str]]:
    """Values for the operands of a refused act, those its PROVIDED names first."""
    m = re.search(re.escape(f"PARTY {party} ") + r"(?:MUST NOT|MUST|MAY|SHANT|DO) " + re.escape(f"`{act}`"), residual)
    if not m:
        return []
    ops, i = operands(residual, m.end())
    p = re.match(r"\s*PROVIDED\s*", residual[i:])
    guard = (balanced(residual, i + p.end()) or "") if p else ""
    choice = []
    for o in ops:
        if re.match(r'^(".*"|[\d.]+|TRUE|FALSE)$', o):
            choice.append([o])
            continue
        named = []
        for word, form in (("EQUALS", "{}"), ("AT LEAST", "{}"), ("GREATER THAN", "({} PLUS 1)"),
                           ("AT MOST", "{}"), ("IS", "{}"), ("LESS THAN", "({} MINUS 1)")):
            for k in re.finditer(r"(?<![\w`])" + re.escape(o) + r"\s+(?:IS\s+)?" + word + r"\s+", guard):
                g = balanced(guard, k.end())
                if g:
                    named.append(form.format(g))
        named += [k[1] for k in re.finditer(r"(\([^()]*\)|[\w.]+|`[^`]+`)\s+EQUALS\s+" + re.escape(o) + r"(?![\w`])", guard)]
        no = re.search(r"NOT\s+\(?" + re.escape(o) + r"(?![\w`])(?!\s+(EQUALS|AT|IS|GREATER|LESS))", guard)
        choice.append(named + (["FALSE"] if no else ["TRUE"])
                      + ["1", '"x"', "(DATE_FROM_DMY 1 9 2024)", "1000000", "0", "EMPTY"])
    if not choice:
        return []
    rows = [[c[min(k, len(c) - 1)] for c in choice] for k in range(max(map(len, choice)))]
    if len(choice) > 1:       # operands of different types: their first choices against each other
        rows += [list(r) for r in itertools.islice(itertools.product(*[c[:4] for c in choice]), 40)]
    return [list(r) for r in dict.fromkeys(map(tuple, rows))][:24]


def follow(module: str, d: Path, graphs: list[dict]) -> None:
    """Do each refused act at each position that owes it, and explore on."""
    todo = []
    for g in graphs:
        for s in g["graph"]["states"]:
            if s["terminal"] or s["breached"]:
                continue
            for r in g["graph"]["coverage"]["refused"]:
                party = re.match(r"PARTY (`[^`]+`|\w+) ", r["obligation"])[1]
                rows = tries(s["residual"], party, r["constructor"])
                if rows:
                    todo.append((g, s, party, r["constructor"], rows))
    asked = []
    for g, s, party, act, rows in todo[:MOST_FOLLOWED]:
        now = max([0] + [int(n) for p in s["path"] for n in re.findall(r"(?:AT|WAITUNTIL OF|WAITUNTIL) \(?(-?\d+)", p)])
        before = "".join("    " + (p if p.startswith("PARTY") else "(" + p.replace("WAITUNTIL OF", "WAITUNTIL") + ")") + "\n"
                         for p in s["path"])
        for row in rows:
            asked.append((g, s, party, act, row,
                          f"#TRACE {g['call']} AT 0 WITH\n{before}    PARTY {party} DOES `{act}` {' '.join(row)} AT {now}"))
    answers = without_type_errors(module, d, [a[-1] for a in asked]) if asked else {}
    done = set()
    for k, x in sorted(answers.items()):
        g, s, party, act, row, _ = asked[k]
        if (id(g), s["id"], act) in done or not x["states"] or x["coverage"].get("passedOver"):
            continue
        first, owed = x["states"][0], f"`{act}`"
        # taken when the duty is discharged or broken, not when the value fell short of it
        if (not first["breached"] and not first["residual"].startswith("FULFILLED")
                and first["residual"].count(owed) >= s["residual"].count(owed)):
            continue
        done.add((id(g), s["id"], act))
        g["follow"].append({"state": s["id"], "party": party, "act": act, "values": row, "graph": x})


def without_type_errors(module: str, d: Path, traces: list[str]) -> dict[int, dict]:
    """explore's answers to the traces that type-check. A value of the wrong
    type is an error that names its line, so those traces are dropped and the
    rest asked again."""
    live = list(range(len(traces)))
    for _ in range(8):
        lines, owner = [f"IMPORT `{module}`", ""], {}
        for k in live:
            for line in [*traces[k].split("\n"), ""]:
                lines.append(line)
                owner[len(lines)] = k
        (d / "follow.l4").write_text("\n".join(lines) + "\n", encoding="utf-8")
        out, err = l4(["explore", "--from-trace", "--json", "follow.l4", *BOUNDS], d, STARTS)
        got = as_list(out)
        if got is not None:
            return dict(zip(live, got))
        bad = {owner[int(n)] for n in re.findall(r"Range:\s+(\d+):", err) if int(n) in owner}
        live = [k for k in live if k not in bad]
        if not bad or not live:
            break
    return {}


def kept(rules: list[dict], cid: str) -> tuple[dict, bool]:
    """(a module's graphs, whether they were already there), explored now
    where the module, an import of it or this tool changed."""
    path = ROOT / rules[0]["file"]
    dest = OUT / "rules" / f"{rules[0]['module']}.json"
    k = f"{l4run.key(path, cid)}-{VERSION}"
    if dest.exists():
        old = json.loads(dest.read_text(encoding="utf-8"))
        if old["key"] == k:
            return old["rules"], True
    new = explore(rules)
    write(dest, {"key": k, "rules": new})
    return new, False


def write(dest: Path, data) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dest)
