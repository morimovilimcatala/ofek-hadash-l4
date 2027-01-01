"""Every collection's rules as one graph, and the rules two collections share compared.

    make graphs                          # explore what changed, compare, check, write the page
    python3 tools/graphs.py --pairs ID…  # those pairs only: where each side stands, and the check
    python3 tools/graphs.py --record     # write what each pair shows now into the data file

`l4 explore` walks every position a rule can reach. This runs it on every
rule (an obligation, a permission or a prohibition) of the circulars, the
agreements, the takanon, the Takam, the statutes, the staffing procedures
and the letters (tools/graph_rules.py), and joins each collection's rules
under one root: build/graphs/index.html shows any two side by side.

Where two documents carry the same rule, a circular and the agreement it
carries out, the two are explored from the same state and compared
(tools/graph_pairs.py). Those pairs are data/graph-pairs.json. Matching a
rule with another is a reading, made by a person; so is the verdict on each
difference. An entry holds

  a, b       the two rules: the module, the rule with its starting facts,
             and its own names for the shared parties and acts (a party the
             L4 reaches through a function: `party_written`)
  actor      who does each shared act; `samples`, the amounts tried for an
             act with an open operand; `clock`, `depth`
  verdict    why the two differ, or null where they do not (VERDICTS), and
             `why`, in a sentence
  differs    the shortest histories after which they part, and where each
             side then stands: written by --record, never by hand

THE CHECK FAILS ONLY ON SOMETHING NEW: a pair that differs with no verdict;
a pair whose recorded difference changed or went away; a pair whose rule is
no longer there, or no longer takes those facts. A rule no pair names is
listed, never failed. Answer a failure by reading both texts: correct the L4
where it is wrong, or set the verdict and its `why` and run --record.

A rule one collection uses from another (the circular's L4 points to the
agreement's own rule) is one rule, and is shown in both graphs with no pair.
A rule no pair names, whose words are nonetheless printed in another
collection, is marked on the page and counted: PRINTED is the share of its
clause's word triples found in one document there; `also_printed` adds the
ones a person found written in other words.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph_pairs  # noqa: E402
import graph_rules  # noqa: E402
import l4run  # noqa: E402
import laws  # noqa: E402

ROOT = l4run.ROOT
OUT = graph_rules.OUT
DATA = ROOT / "data" / "graph-pairs.json"
PAGE = ROOT / "tools" / "graphs.html"
TITLES = {"circulars": "Circulars", "agreements": "Agreements", "takanon": "Takanon", "takam": "Takam",
          "laws": "Statutes", "procedures": "Staffing procedures", "letters": "Letters"}
VERDICTS = {
    "the texts differ": "the two documents say different things",
    "a reason": "they differ and do not disagree: one is later, or sets a different step",
    "our L4 is wrong": "the texts agree and one encoding does not follow its text; to be corrected",
    "the same meaning": "the texts agree and the L4 writes them in two ways",
}
PRINTED = 0.6


def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    """One pair to a line, so a change to one is a one-line diff."""
    rows = [f'  {json.dumps(p, ensure_ascii=False)}' for p in data["pairs"]]
    also = [f'  {json.dumps(p, ensure_ascii=False)}' for p in data["also_printed"]]
    DATA.write_text('{\n "pairs": [\n' + ",\n".join(rows) + '\n ],\n "also_printed": [\n' + ",\n".join(also) + "\n ]\n}\n",
                    encoding="utf-8")


# --- the check ----------------------------------------------------------

def problem(pair: dict, result: dict | None, known: set[tuple[str, str]]) -> str | None:
    """What is new about a pair, or None."""
    for side in ("a", "b"):
        name = rule_name(pair[side]["rule"])
        if (pair[side]["module"], name) not in known:
            return f"the rule {name} is no longer in {pair[side]['module']}"
    if result is None:
        return None
    if result.get("error"):
        return f"one side could not be explored: {result['error'].splitlines()[0][:300]}"
    now, recorded = result["differs"], pair["differs"]
    if now and not pair["verdict"]:
        return "the two rules differ, and no verdict is recorded"
    if recorded and not now:
        return f"the recorded difference is gone (verdict: {pair['verdict']})"
    if now != recorded:
        return f"the difference is not the one recorded (verdict: {pair['verdict']})"
    return None


def rule_name(rule: str) -> str:
    return re.match(graph_rules.NAME, rule)[0]


def report(pair: dict, result: dict | None, what: str) -> list[str]:
    lines = [f"- {pair['topic']} ({pair['id']}): {what}"]
    recorded = {d["after"]: d for d in pair["differs"]}
    for d in (result or {}).get("differs", [])[:3]:
        if recorded.get(d["after"]) != d:
            lines += [f"    after {d['after']}", f"      {pair['a']['module']}: {d['a']}", f"      {pair['b']['module']}: {d['b']}"]
    for d in pair["differs"][:3]:
        if d not in (result or {}).get("differs", []):
            lines += [f"    recorded: after {d['after']}", f"      {pair['a']['module']}: {d['a']}",
                      f"      {pair['b']['module']}: {d['b']}"]
    return lines


# --- a rule's words in another collection -------------------------------

def triples(text: str) -> list[tuple]:
    words = re.findall(r"[א-ת]{2,}|\d+", text)
    return list(zip(words, words[1:], words[2:]))


@lru_cache(None)
def document(stem: str) -> dict:
    path = corpus()[stem]
    root = ET.parse(path).getroot()
    return {"": root, **{e.get("eId"): e for e in root.iter() if e.get("eId")}}


@lru_cache(None)
def corpus() -> dict[str, Path]:
    return {p.stem: p for p in sorted((ROOT / "corpus").rglob("*.xml"))}


def words(e) -> str:
    return " ".join("".join(e.itertext()).split())


def clause(rule: dict) -> str:
    """The text a rule's @ref names."""
    path = Path(rule["file"])
    if path.parts[1] == "laws":
        return " ".join(str(s) for k in rule["refs"] for s in laws.load(path.stem)["section"]
                        if str(s.get("num")) == k.split("/")[0])
    stem = next((s for s in (path.stem, *reversed(path.parts)) if s in corpus()), None)
    if not stem:
        return ""
    found, doc = [], document(stem)
    for k in rule["refs"]:
        m = re.match(r"(.*)/p(\d+)$", k)
        e = doc.get(m[1] if m else k)
        if e is None:
            continue
        inside = [p for p in e.iter() if p.tag.endswith("}p") and not p.get("eId")] if m else []
        found.append(words(inside[int(m[2]) - 1] if m and int(m[2]) <= len(inside) else e))
    return " ".join(found)


def collection_of(path: Path) -> str | None:
    parts = path.relative_to(ROOT / "corpus").parts
    if "tables" in parts:
        return None
    return next((c for c in graph_rules.COLLECTIONS if any(x in parts for x in (c, *graph_rules.COLLECTIONS[c]))), None)


def printed(rules: dict[str, list[dict]]) -> dict[tuple[str, str], list[str]]:
    """{(module, rule): the collections one document of which prints its clause}"""
    where: dict[tuple, set] = defaultdict(set)
    for stem, path in corpus().items():
        c = collection_of(path)
        for t in triples(words(document(stem)[""])) if c else ():
            where[t].add((c, stem))
    for name in laws.all_laws():
        for t in triples(json.dumps(laws.load(name), ensure_ascii=False, default=str)):
            where[t].add(("laws", name))
    out = {}
    for c, rs in rules.items():
        for r in rs:
            ts = triples(clause(r)[:2500])
            if len(ts) < 4:
                continue
            hits = Counter(d for t in ts for d in where.get(t, ()) if d[0] != c)
            out[r["module"], r["name"]] = sorted({d[0] for d, n in hits.items() if n / len(ts) >= PRINTED})
    return out


def pointers(rules: dict[str, list[dict]]) -> list[tuple[str, str, dict]]:
    """A rule of one collection that a file of another names as its own:
    [(the collection that uses it, the file's module, the rule)]"""
    out = []
    by_name: dict[str, dict[str, list]] = {c: defaultdict(list) for c in rules}
    for c, rs in rules.items():
        for r in rs:
            by_name[c][r["name"]].append(r)
    for user, owner in (("circulars", "agreements"), ("takanon", "agreements"), ("procedures", "takanon")):
        for path in graph_rules.sources(user):
            source = path.read_text(encoding="utf-8")
            own = {r["name"] for r in rules[user] if r["file"] == path.relative_to(ROOT).as_posix()}
            for name in sorted(set(re.findall(r"`[^`\n]+`", source)) - own):
                same = by_name[owner].get(name, [])
                out += [(user, path.stem, r) for r in same if len(same) == 1 or f"`{r['module']}`" in source]
    return out


# --- one graph per collection -------------------------------------------

def branches(data: dict, rules: dict, graphs: dict, results: dict) -> tuple[dict, list]:
    """{collection: its rules' graphs}, and the rules two collections share."""
    of = {(r["module"], r["name"]): (c, r) for c, rs in rules.items() for r in rs}
    out: dict[str, list] = {c: [] for c in rules}
    shared, matched = [], set()
    for p in data["pairs"]:
        keys = [(p[s]["module"], rule_name(p[s]["rule"])) for s in ("a", "b")]
        if not all(k in of for k in keys) or results[p["id"]].get("error"):
            continue
        verdict = p["verdict"] or ("not read yet" if results[p["id"]]["differs"] else "the same")
        positions = results[p["id"]]["positions"]
        at = {tuple(n["after"]): i for i, n in enumerate(positions)}
        edges = [[at[tuple(n["after"][:-1])], i, n["after"][-1]] for i, n in enumerate(positions) if n["after"]]
        shared.append({"id": p["id"], "topic": p["topic"], "verdict": verdict, "why": p["why"], "a": of[keys[0]][0], "b": of[keys[1]][0]})
        for s, k in zip(("a", "b"), keys):
            matched.add(k)
            out[of[k][0]].append({"id": p["id"], "topic": p["topic"], "module": k[0], "line": of[k][1]["line"], "edges": edges,
                                  "nodes": [[n["kind"][s == "b"], n[s], verdict if n["differs"] or verdict != "the texts differ" and p["verdict"] else "the same"]
                                            for n in positions]})
    for user, module, r in pointers(rules):
        found = graphs[r["module"]][r["name"]]["graphs"]
        if not found:
            continue
        owner = of[r["module"], r["name"]][0]
        key = f"{module} uses {r['module']} {r['line']}"
        shared.append({"id": key, "topic": r["name"].strip("`"), "verdict": "the same", "a": user, "b": owner,
                       "why": "Our L4 of one uses the other's own rule."})
        matched.add((r["module"], r["name"]))
        for c, m in ((user, module), (owner, r["module"])):
            out[c].append({"id": key, "topic": r["name"].strip("`"), "module": m, "line": r["line"], "edges": found[0]["edges"],
                           "nodes": [[*n, "the same"] for n in found[0]["nodes"]]})
    elsewhere = printed(rules)
    for p in data["also_printed"]:
        elsewhere.setdefault((p["module"], p["rule"]), []).append(p["in"])
    for c, rs in rules.items():
        for r in rs:
            if (r["module"], r["name"]) in matched:
                continue
            for g in graphs[r["module"]][r["name"]]["graphs"]:
                out[c].append({"topic": r["name"].strip("`"), "module": r["module"], "line": r["line"], "edges": g["edges"],
                               "nodes": g["nodes"], "printed": elsewhere.get((r["module"], r["name"]), [])})
    return out, shared


def tree(b: dict) -> tuple[dict, dict]:
    """A graph as a tree from its start: {position: what it leads to first}, {position: its width}"""
    after: dict[int, list[int]] = defaultdict(list)
    for x, y, _ in b["edges"]:
        after[x].append(y)
    children: dict[int, list[int]] = defaultdict(list)
    order, seen = [0], {0}
    for x in order:
        for y in after[x]:
            if y not in seen:
                seen.add(y)
                children[x].append(y)
                order.append(y)
    width: dict[int, int] = {}
    for x in reversed(order):
        width[x] = max(1, sum(width[y] for y in children[x]))
    return children, width


def places(children: dict, width: dict, offset: float) -> dict[int, tuple[float, int]]:
    """{position: (where along the circle, how many steps out)}"""
    out, todo = {}, [(0, offset, 0)]
    while todo:
        x, low, steps = todo.pop()
        out[x] = (low + width[x] / 2, steps)
        for y in children[x]:
            todo.append((y, low, steps + 1))
            low += width[y]
    return out


def drawn(collections: dict, shared: list, part: float = 0.45) -> dict:
    """Lines and dots per collection. A rule two collections share has one
    place, the same in every graph; those take `part` of the circle, and the
    rest follow by document."""
    trees = {c: [tree(b) for b in bs] for c, bs in collections.items()}
    widest: dict[str, float] = defaultdict(float)
    for c, bs in collections.items():
        for b, (_, width) in zip(bs, trees[c]):
            if b.get("id"):
                widest[b["id"]] = max(widest[b["id"]], width[0])
    slot, total = {}, 0.0
    for s in shared:
        slot[s["id"]] = total
        total += widest[s["id"]] + 0.6

    def ring(steps: int) -> float:
        return 1500 + 150 * (steps if steps < 7 else 7 + math.log(steps - 6))

    def point(angle: float, r: float) -> tuple[float, float]:
        return round(r * math.cos(angle), 1), round(r * math.sin(angle), 1)

    out = {}
    for c, bs in collections.items():
        lines, dots, at = [], [], 0.0
        alone = sum(w[0] + 0.6 for b, (_, w) in zip(bs, trees[c]) if not b.get("id")) or 1
        angles = []
        for b, (children, width) in zip(bs, trees[c]):
            if b.get("id"):
                place = places(children, width, slot[b["id"]])
                angles.append({i: (2 * math.pi * part * u / (total or 1) - math.pi / 2, n) for i, (u, n) in place.items()})
            else:
                place = places(children, width, at)
                at += width[0] + 0.6
                angles.append({i: (2 * math.pi * (part + 0.01 + (0.985 - part) * u / alone) - math.pi / 2, n)
                               for i, (u, n) in place.items()})
        groups = defaultdict(list)
        for k, b in enumerate(bs):
            groups[b.get("id") or b["module"]].append(k)
        for key, ks in groups.items():
            middle = point(sum(angles[k][0][0] for k in ks) / len(ks), 825)
            lines.append([0, 0, *middle, -1, 0])
            dots.append([*middle, 5, bs[ks[0]]["topic"] if bs[ks[0]].get("id") else key, -1])
            for k in ks:
                where = {i: point(a, ring(n)) for i, (a, n) in angles[k].items()}
                lines.append([*middle, *where[0], -1, 0])
                lines += [[*where[x], *where[y], k, y] for x, y, _ in bs[k]["edges"] if x in where and y in where]
                dots += [[*where[i], 9 if bs[k].get("id") else 4.5, k, i] for i in where]
        out[c] = {"lines": lines, "dots": dots}
    return out


def write_page(collections: dict, shared: list, counts: dict) -> None:
    figures = drawn(collections, shared)
    graphs = {c: {"title": TITLES[c], "counts": counts[c], **figures[c],
                  "rules": [{"t": b["topic"], "m": b["module"], "l": b["line"], "id": b.get("id"), "p": b.get("printed", []),
                             "n": [[n[0][0], n[1][:300], *n[2:]] for n in b["nodes"]], "e": b["edges"]} for b in bs]}
              for c, bs in collections.items()}
    data = json.dumps({"graphs": graphs, "shared": shared, "order": list(graph_rules.COLLECTIONS)},
                      ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    (OUT / "index.html").write_text(PAGE.read_text(encoding="utf-8").replace("/*DATA*/", data), encoding="utf-8")


# --- the command --------------------------------------------------------

def compare_all(pairs: list[dict], known: set, cid: str, jobs: int, say=print) -> dict[str, dict]:
    """{pair id: its result}; a pair whose rule is gone is not explored."""
    there = [p for p in pairs if all((p[s]["module"], rule_name(p[s]["rule"])) in known for s in ("a", "b"))]
    out, new = {}, 0
    with ThreadPoolExecutor(jobs) as pool:
        for p, (r, old) in zip(there, pool.map(lambda p: graph_pairs.kept(p, cid), there)):
            out[p["id"]] = r
            new += not old
    say(f"{len(there)} pairs compared, {new} of them now and {len(there) - new} unchanged since the last run")
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pairs", nargs="+", metavar="ID", help="only these pairs; no graphs and no page")
    parser.add_argument("--record", action="store_true", help="write what each pair shows now into data/graph-pairs.json")
    args = parser.parse_args(argv)
    began = time.time()
    jobs = int(os.environ.get("JOBS", os.cpu_count() or 2))
    data = load()
    pairs = [p for p in data["pairs"] if not args.pairs or p["id"] in args.pairs]
    unknown = set(args.pairs or []) - {p["id"] for p in pairs}
    if unknown:
        sys.exit(f"no such pair: {', '.join(sorted(unknown))}")
    cid = l4run.compiler_id(l4run.compiler())
    l4run.write_lean()
    rules = graph_rules.collect()
    known = {(r["module"], r["name"]) for rs in rules.values() for r in rs}
    results = compare_all(pairs, known, cid, jobs)
    summary = []
    if not args.pairs and not args.record:
        by_module = defaultdict(list)
        for rs in rules.values():
            for r in rs:
                by_module[r["module"]].append(r)
        graphs, new = {}, 0
        with ThreadPoolExecutor(jobs) as pool:
            for m, (g, old) in zip(by_module, pool.map(lambda rs: graph_rules.kept(rs, cid), by_module.values())):
                graphs[m] = g
                new += not old
        print(f"{len(by_module)} modules explored, {new} of them now and {len(by_module) - new} unchanged since the last run")
        collections, shared = branches(data, rules, graphs, results)
        counts = {c: {"rules": len(rules[c]), "states": sum(len(b["nodes"]) for b in bs), "arrows": sum(len(b["edges"]) for b in bs)}
                  for c, bs in collections.items()}
        write_page(collections, shared, counts)
        summary = table(rules, collections, shared, counts, graphs)
    if args.record:
        for p in pairs:
            if p["id"] not in results or results[p["id"]].get("error"):
                continue
            p["differs"] = results[p["id"]]["differs"]
            if p["verdict"] and not p["differs"]:
                print(f"{p['id']}: no difference any more, so its verdict ({p['verdict']}) is taken out")
                p["verdict"], p["why"] = None, ""
        save(data)
        print(f"wrote {DATA.relative_to(ROOT)}")
    found = [(p, results.get(p["id"]), what) for p in pairs if (what := problem(p, results.get(p["id"]), known))]
    verdicts = Counter(p["verdict"] or "the same" for p in pairs)
    summary += [f"{len(pairs)} pairs of rules: " + ", ".join(f"{n} {v}" for v, n in verdicts.most_common())]
    if found:
        summary += ["", f"NEW: {len(found)} to read"] + [x for f in found for x in report(*f)]
    else:
        summary += ["Nothing new: every difference is the one recorded, with its verdict."]
    print("\n".join(summary))
    print(f"{time.time() - began:.0f} s")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("```\n" + "\n".join(summary) + "\n```\n")
    return 1 if found else 0


def table(rules: dict, collections: dict, shared: list, counts: dict, graphs: dict) -> list[str]:
    out = [f"{'':20} {'rules':>6} {'states':>7} {'arrows':>7} {'shared':>7} {'printed elsewhere':>18} {'only there':>11}"]
    for c, bs in collections.items():
        own = {(r["module"], r["name"].strip("`")) for r in rules[c]}
        in_pair = {(b["module"], b["line"]) for b in bs if b.get("id")}
        both = sum((r["module"], r["line"]) in in_pair for r in rules[c])
        also = len({(b["module"], b["topic"]) for b in bs if b.get("printed")})
        n = counts[c]
        out.append(f"{TITLES[c]:20} {n['rules']:6,} {n['states']:7,} {n['arrows']:7,} {both:7,} {also:18,} {len(own) - both - also:11,}")
    failed = [f"{m}: {name}" for m, rs in graphs.items() for name, g in rs.items() if g["failed"] and not g["graphs"]]
    none = sum(not r["starts"] for rs in rules.values() for r in rs)
    out += [f"{none} rules have an input no value could be made for, and {len(failed)} could not be explored"]
    out += [f"  {f}" for f in failed[:20]]
    return out


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
