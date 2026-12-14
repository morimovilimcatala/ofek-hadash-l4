"""Boolean rules over a list that no other rule applies (MMS-777).

Takanon §1.12's not-both rule (class education and subject and
qualifications are not held together) was encoded and asserted, and neither
salary sum called it, so both allowances were added if both were given. Each
`#ASSERT` tested a rule alone, so nothing asked whether a rule that limits a
function's inputs is applied by the function.

This sweep finds the class. A rule is in it when it is declared with
`GIVEN … IS A LIST OF …`, `GIVETH A BOOLEAN`, outside `l4/tests/`, and no line of `l4/` outside
`l4/tests/`, a comment or a `#` directive names it. Most such rules are not
gaps: some are properties of the encoding's own tables (`invariant`), and
some are the question the text asks of a case and the answer itself
(`answer`). A `limit` on what a case holds is a gap until a rule applies
it. data/unapplied-predicates.toml says which each one is, and why;
tests/test_unapplied.py holds it to the sweep, both ways, and holds the
count of limits exactly.

    python3 tools/unapplied.py        # every one, file:line and name
"""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
L4 = ROOT / "l4"
RECORD = ROOT / "data/unapplied-predicates.toml"
KINDS = ("invariant", "answer", "limit")

DECL = re.compile(r"^DECIDE\s+`([^`]+)`|^`([^`]+)`\s+MEANS")
LIST = re.compile(r"IS A LIST OF\s", re.M)
GIVETH = re.compile(r"GIVETH\s+(.+)")


def sources() -> list[Path]:
    """Every L4 file once: l4/modules/ holds only links to them."""
    return sorted(p for p in L4.rglob("*.l4")
                  if p.relative_to(L4).parts[0] != "modules" and not p.is_symlink())


def _header(lines: list[str], i: int) -> str:
    """The lines above a declaration, up to a blank line or a heading."""
    out, j = [], i - 1
    while j >= 0 and lines[j].strip() and not DECL.match(lines[j]) and not lines[j].startswith("§"):
        out.append(lines[j])
        j -= 1
    return "\n".join(reversed(out))


def predicates(files: list[Path] | None = None) -> dict[str, tuple[Path, int]]:
    """name -> (file, line) of each boolean rule taking a list."""
    out = {}
    for p in files or sources():
        lines = p.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = DECL.match(line)
            if not m:
                continue
            head = _header(lines, i)
            giveth = GIVETH.search(head)
            if "GIVEN" in head and giveth and "BOOLEAN" in giveth.group(1) and LIST.search(head):
                out[m.group(1) or m.group(2)] = (p, i + 1)
    return out


def unapplied() -> dict[str, tuple[Path, int]]:
    """The predicates no rule outside the tests names."""
    files = sources()
    preds = predicates(files)
    named: set[str] = set()
    for p in files:
        if p.relative_to(L4).parts[0] == "tests":
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.lstrip()
            if s.startswith(("#", "--")):
                continue
            names = re.findall(r"`([^`]+)`", line)
            if DECL.match(line):
                names = names[1:]  # the name being declared is no use of it
            named.update(names)
    return {n: w for n, w in preds.items()
            if n not in named and w[0].relative_to(L4).parts[0] != "tests"}


def record() -> dict[str, dict]:
    return tomllib.loads(RECORD.read_text(encoding="utf-8"))


if __name__ == "__main__":
    rows = unapplied()
    for n, (p, ln) in sorted(rows.items(), key=lambda kv: (str(kv[1][0]), kv[1][1])):
        print(f"{p.relative_to(ROOT)}:{ln}\t{n}")
    print(f"{len(rows)} boolean rule(s) over a list that no rule applies", file=sys.stderr)
