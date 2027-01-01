"""One rule in two documents, explored from one state, and where the two part (tools/graphs.py).

A PAIR (data/graph-pairs.json) is a rule of one document and the rule of
another that says the same thing: a circular's and the agreement's it
carries out, the takanon's and the agreement's it repeats. It names the two
rules with their starting facts, and one vocabulary: the parties and the
acts both share, and what each document's L4 calls them.

For a pair:
  1. every history of up to `depth` steps is built from the shared acts and
     from the deadlines explore reports on EITHER side (each deadline, and
     the moment after it);
  2. each history is written as a #TRACE for both rules, and `l4 explore
     --from-trace` says where each rule stands after it: open, fulfilled or
     breached and by whom, which acts are open and as MUST, MAY or SHANT,
     and by when;
  3. the two standings, in the shared words, are compared. What is kept is
     the shortest histories after which they differ.

explore refuses an act whose operand is a number, so the amounts tried are
the pair's own `samples`, passed in the history. A breach that names nobody
(a duty with no LEST) is no difference from one that names who is in breach.

A pair's result is kept under build/graphs/pairs/<id>.json, keyed by both
modules as `make l4` keys them, the pair's own words and VERSION.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import graph_rules  # noqa: E402
import l4run  # noqa: E402

OUT = graph_rules.OUT
VERSION = "1"
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
# how a pair's clock counts, and how its moments are written
CLOCKS = {
    "day": lambda t: f"day {t}",
    "month": lambda t: f"month {t}",
    "school month": lambda t: f"month {t} ({MONTHS[(t + 7) % 12]})",                      # 1 is September
    "salary month": lambda t: f"{MONTHS[(t - 1) % 12]} {(t - 1) // 12} salary",           # the year times 12, and the month
}


class NoAnswer(Exception):
    """The compiler gave no graph for one side: its message."""


def first_name(s: str) -> str:
    m = re.search(r"`([^`]*)`", s)
    return m[1] if m else s.split(" ")[0]


def said(err: str) -> str:
    """What the compiler reported, without its log lines."""
    lines = [x.strip() for x in err.splitlines()]
    message = " ".join(x for x in lines if x and not re.match(r"(Info|Debug) \||(File|Hidden|Range|Source|Severity|Code):|\|?$", x))
    return message[-600:] or "no answer"


def unnamed(act: str) -> str:
    return f"«{act}»"                # a party or an act outside the pair's words


class Side:
    """One document's rule, and how the shared words map to its own."""

    def __init__(self, pair: dict, side: str, directory: Path):
        self.pair, self.side, self.dir = pair, side, directory
        spec = pair[side]
        self.module, self.rule = spec["module"], spec["rule"]
        self.party, self.acts = spec["party"], spec["acts"]
        self.imports = spec.get("imports", [])
        # a rule may reach a party through a function of its own ("the party that is" x)
        self.parties = {own: shared for shared, own in self.party.items()} | spec.get("party_written", {})
        self.shared_act = {own: shared for shared, own in self.acts.items() if own}
        self.start = spec.get("start", 0)             # this rule's own clock at the outset
        self.zero = pair["clock"].get("start", 0)     # the shared clock at the outset

    def own(self, t: int) -> int:
        return t - self.zero + self.start

    def shared(self, t: int) -> int:
        return t - self.start + self.zero

    def event(self, e: tuple) -> str | None:
        if e[0] == "wait":
            return f"    (WAITUNTIL {self.own(e[1])})"
        _, t, act, sample = e
        if not self.acts.get(act):
            return None                               # this document has no such act
        who = self.party[self.pair["actor"][act]]
        by = self.pair["samples"].get(act, {}).get(sample, {}).get(self.side, "")
        return f"    PARTY `{who}` DOES `{self.acts[act]}` {by} AT {self.own(t)}"

    def standings(self, histories: list[tuple], probing: bool = False) -> list[dict]:
        """Where the rule stands after each history."""
        f = self.dir / f"{self.side}.l4"
        head = "".join(f"IMPORT `{m}`\n" for m in [self.module, *self.imports])
        traces = ["\n".join([f"#TRACE {self.rule} AT {self.start} WITH",
                             *[x for x in map(self.event, h) if x]]) + "\n" for h in histories]
        f.write_text(head + "\n" + "\n".join(traces), encoding="utf-8")
        out, err = graph_rules.l4(["explore", "--from-trace", "--max-depth", "1", "--json", f.name], self.dir)
        got = graph_rules.as_list(out)
        if got is None or len(got) != len(histories):
            raise NoAnswer(f"{self.module}: {said(err)}")
        found = [self.read(x) for x in got]
        if not probing:
            for h, x, p in zip(histories, got, found):
                if p["status"] == "open" and p["due"] is None and any(
                        "not known" in u["why"] or "not worked out" in u["why"] for u in x["coverage"]["untried"]):
                    self.probe(h, p)
        return found

    def probe(self, h: tuple, p: dict) -> None:
        """explore does not work out a deadline that reads a rule's input; it
        is found by asking when waiting alone changes the standing."""
        now = h[-1][1] if h else self.zero
        as_it_stands = (p["status"], p["by"], p["open"])
        low, high = 0, None
        for step in (20, 1):
            waits = range(20, 401, 20) if step == 20 else range(low + 1, high + 1)
            after = self.standings([(*h, ("wait", now + k)) for k in waits], probing=True)
            changed = [k for k, q in zip(waits, after) if (q["status"], q["by"], q["open"]) != as_it_stands]
            if not changed:
                break
            high = changed[0]
            low = high - step
        if high is not None:
            p["due"] = now + high - 1

    def who(self, party: str) -> str:
        party = party.strip("`")
        return self.parties.get(party, unnamed(party))

    def what(self, act: str) -> str:
        return self.shared_act.get(first_name(act), unnamed(first_name(act)))

    def read(self, x: dict) -> dict:
        """explore's first state, in the pair's words."""
        state, cov = x["states"][0], x["coverage"]
        residual = state["residual"].strip()
        if state.get("breached") or "BREACHED" in residual[:20]:
            names = re.findall(r"BY `?([^`\n]+?)`?\s*(?:BECAUSE|\n|$)", residual)
            return {"status": "breached", "by": sorted({self.who(n) for n in names}), "open": [], "due": None}
        if residual.startswith("FULFILLED"):
            return {"status": "fulfilled", "by": [], "open": [], "due": None}
        offers, due = set(), None

        def offer(modal: str, party: str, act: str) -> None:
            offers.add((modal.replace("MUST NOT", "SHANT"), self.who(party), self.what(act)))

        for t in x["transitions"]:
            if t["from"] != 0:
                continue
            if t["kind"] == "tick":
                due = self.shared(t["deadline"])
                for w in t.get("whose", []):
                    offer(w["modal"], w["party"], w["action"])
            elif t["kind"] == "act":
                for m in t["modals"]:
                    offer(m, t["party"], t["act"])
        owed = [r["obligation"] for r in cov.get("refused", [])]
        for text in owed if offers or owed else [residual]:
            m = re.match(r"PARTY `?(.+?)`? (MUST NOT|MUST|MAY|SHANT) (`[^`]*`)", text)
            if m:
                offer(m[2], m[1], m[3])
        if not offers or any(q["bound"] == "depth" and q["limit"] == 0 for q in cov["stops"]):
            raise NoAnswer(f"{self.module}: explore did not open the position {residual[:200]}")
        return {"status": "open", "by": [], "open": sorted(map(list, offers)), "due": due}


def differs(a: dict, b: dict) -> bool:
    if a["status"] != b["status"]:
        return True
    if a["status"] == "breached":
        return bool(a["by"] and b["by"]) and a["by"] != b["by"]
    return a["open"] != b["open"] or a["due"] != b["due"]


def compare(pair: dict, beside: dict[str, str] | None = None) -> dict:
    """{"positions": every history with both standings, "differs": the shortest that part}
    `beside`: modules, by name, read from here and not from l4/ (the tests' small documents)."""
    (OUT / "runs").mkdir(parents=True, exist_ok=True)
    nodes, level, frontier = [], 0, [()]
    with tempfile.TemporaryDirectory(dir=OUT / "runs") as tmp, ThreadPoolExecutor(2) as two:
        for name, source in (beside or {}).items():
            (Path(tmp) / f"{name}.l4").write_text(source, encoding="utf-8")
        sides = [Side(pair, s, Path(tmp)) for s in ("a", "b")]
        while frontier and level <= pair["depth"]:
            following = []
            for h, a, b in zip(frontier, *two.map(lambda s: s.standings(frontier), sides)):
                nodes.append({"history": h, "a": a, "b": b, "differs": differs(a, b)})
                if a["status"] != "open" and b["status"] != "open":
                    continue
                now = h[-1][1] if h else pair["clock"].get("start", 0)
                dues = [d for d in (a["due"], b["due"]) if d is not None]
                moments = sorted({now} | {d + k for d in dues for k in (0, 1) if d + k >= now})
                for act in pair["actor"]:
                    for t in moments:
                        following += [(*h, ("do", t, act, s)) for s in pair["samples"].get(act) or [""]]
                following += [(*h, ("wait", d + 1)) for d in sorted(set(dues)) if d + 1 > now]
            frontier, level = following, level + 1
    parted = [n for n in nodes if n["differs"]]
    histories = {n["history"] for n in parted}
    shortest = [n for n in parted if not any(n["history"][:i] in histories for i in range(len(n["history"])))]
    return {"positions": [{"after": [say(pair, e) for e in n["history"]], "a": text(pair, n["a"]), "b": text(pair, n["b"]),
                           "kind": [n["a"]["status"], n["b"]["status"]], "differs": n["differs"]} for n in nodes],
            "differs": [{"after": "; ".join(say(pair, e) for e in n["history"]) or "the start",
                         "a": text(pair, n["a"]), "b": text(pair, n["b"])} for n in shortest]}


def say(pair: dict, e: tuple) -> str:
    when = CLOCKS[pair["clock"]["unit"]](e[1])
    if e[0] == "wait":
        return f"time passes to {when}"
    return f"{pair['actor'][e[2]]}: {e[2]}{f' ({e[3]})' if e[3] else ''} at {when}"


def text(pair: dict, p: dict) -> str:
    if p["status"] == "fulfilled":
        return "FULFILLED"
    if p["status"] == "breached":
        return "BREACH" + (" by " + ", ".join(p["by"]) if p["by"] else "")
    when = "no deadline" if p["due"] is None else "by " + CLOCKS[pair["clock"]["unit"]](p["due"])
    return "; ".join(f"{who} {modal} {act}" for modal, who, act in p["open"]) + f" ({when})"


def files(pair: dict) -> list[Path]:
    names = {n: p for p, n in graph_rules.import_names().items()}
    return [names[pair[s]["module"]] for s in ("a", "b")]


def kept(pair: dict, cid: str) -> tuple[dict, bool]:
    """(a pair's result, whether it was already there)"""
    words = {k: pair[k] for k in ("a", "b", "actor", "samples", "clock", "depth")}
    h = hashlib.sha256(json.dumps([VERSION, words, [l4run.key(f, cid) for f in files(pair)]],
                                  ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    dest = OUT / "pairs" / f"{pair['id']}.json"
    if dest.exists():
        old = json.loads(dest.read_text(encoding="utf-8"))
        if old["key"] == h:
            return old["result"], True
    try:
        result = compare(pair)
    except NoAnswer as e:
        return {"error": str(e), "positions": [], "differs": []}, False
    graph_rules.write(dest, {"key": h, "result": result})
    return result, False
