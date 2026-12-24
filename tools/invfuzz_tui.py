"""The explorer tools/invfuzz.py opens: each rule on each question on the
left, its tries on the right with the result of each, and one try's cases
before and after, its answers and its shrunk case below them.

    ↑↓ / enter   move, open a pair or a probe
    tab          next pane
    d            show every try / only the failing ones
    m            shrink the try under the cursor to the facts it needs
    e            edit the try's case and check it again
    r / s        a new seed / a seed you type
    x            write the markdown report
    q            quit
"""
from __future__ import annotations

import argparse
import threading
import time
from typing import Any

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import DataTable, Footer, Header, ProgressBar, RichLog, Static

import difffuzz as D
import invfuzz as I
from difffuzz_tui import STACKED_CSS, EditScreen, SeedScreen, free_width, header_width, stack

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
VERDICT = {"holds": ("✓", "green"), "fails": ("✗", "bold white on red"), "excepted": ("§", "bold black on yellow"),
           "silent": ("·", "dim"), "pending": ("…", "yellow"), "error": ("!", "bold magenta")}
INV_STYLE = {"seniority": "cyan", "position": "green", "sum": "yellow", "later": "magenta", "nonneg": "blue",
             "roles": "bright_cyan", "more-roles": "bright_green"}


def verdict_cell(c: I.Check) -> Text:
    mark, style = VERDICT[c.verdict]
    # at the column's left edge, under its header's first letter, as every
    # other column's text is: a one-cell mark centred under an even-length
    # header can only miss its middle by half a cell
    return Text(mark, style=style, justify="left")


class InvApp(App):
    TITLE = "L4 invariant fuzz"
    CSS = """
    Screen {layout: vertical;}
    #main {height: 1fr;}
    #left {width: 72; border-right: tall $primary-background;}
    #pairs {height: 1fr;}
    #right {width: 1fr;}
    #probes {height: 1fr; min-height: 8;}
    #detail {height: 1fr; border-top: tall $primary-background; padding: 0 1;}
    #bar {height: 1; padding: 0 1; background: $boost;}
    #bar ProgressBar {width: 1fr;}
    #bar Bar {width: 1fr;}
    #runinfo {width: auto; padding: 0 1 0 2;}
    #log {height: 7; border-top: tall $primary-background;}
    DataTable > .datatable--cursor {background: $accent 40%;}
    """ + STACKED_CSS
    BINDINGS = [
        Binding("d", "toggle_all", "all/failing"),
        Binding("m", "shrink", "shrink"),
        Binding("e", "edit", "edit & check"),
        Binding("r", "reseed", "new seed"),
        Binding("s", "set_seed", "seed…"),
        Binding("x", "export", "report"),
        Binding("q", "quit", "quit"),
    ]

    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__()
        self.args = args
        self.dirty = threading.Event()
        self.only_bad = True
        self.pair: tuple[str, str] | None = None
        self.run_: I.Run | None = None

    # -- layout

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield DataTable(id="pairs", cursor_type="row", zebra_stripes=True)
            with Vertical(id="right"):
                yield DataTable(id="probes", cursor_type="row", zebra_stripes=True, header_height=2)
                yield VerticalScroll(Static(id="detail-body"), id="detail")
        with Horizontal(id="bar"):
            yield ProgressBar(total=1000, show_eta=False, id="progress")
            yield Static(id="runinfo")
        yield RichLog(id="log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        pt = self.query_one("#pairs", DataTable)
        pt.add_column(" ", key="st", width=2)
        pt.add_column("rule", key="inv", width=22)
        pt.add_column("question", key="q", width=30)
        pt.add_column(Text("failing", justify="right"), key="bad", width=7)
        stack(self, self.size.width)
        self.start(self.args.seed)
        self.set_interval(0.4, self.tick)

    def on_resize(self, ev) -> None:
        stack(self, ev.size.width)
        self.call_after_refresh(self.draw_probes)

    @staticmethod
    def key_of(inv: I.Invariant, qkey: str) -> str:
        return f"{inv.key}|{qkey}"

    def start(self, seed: int) -> None:
        self.args.seed = seed
        self.run_ = I.Run(seed, self.args.n, self.args.only, self.args.workers, on_change=self.dirty.set,
                          bounds=self.args.bounds)
        self.sub_title = f"seed {seed} · {self.args.n} cases a question · tree {self.run_.state[:9]}"
        pt = self.query_one("#pairs", DataTable)
        pt.clear()
        pairs = self.run_.pairs()
        for inv, q, _ in pairs:
            # rows grow to the text: a rule or a question wraps at its words
            pt.add_row(" ", Text(inv.title, style=INV_STYLE[inv.key]), Text(q.title), "",
                       key=self.key_of(inv, q.key), height=None)
        if pairs and (self.pair is None or self.pair not in {(i.key, q.key) for i, q, _ in pairs}):
            self.pair = (pairs[0][0].key, pairs[0][1].key)
        self.query_one("#log", RichLog).write(Text.from_markup(
            f"[bold]seed {seed}[/]: {len(self.run_.probes)} tries of {len(pairs)} rules on questions. "
            "The salary checks wait on the root, which loads in a few minutes; the rights answer as they go."))
        self.go(self.run_)
        self.dirty.set()

    @work(thread=True, exclusive=False)
    def go(self, run: I.Run) -> None:
        run.go()

    # -- refresh

    def tick(self) -> None:
        run = self.run_
        if run is None:
            return
        p, label = run.progress()
        self.query_one("#progress", ProgressBar).update(progress=round(p * 1000))
        el = time.time() - run.started
        self.query_one("#runinfo", Static).update(Text.assemble(
            (label, "bold"), f"  ·  {int(el // 60)}:{int(el % 60):02d} elapsed"))
        spin = SPIN[int(time.time() * 8) % len(SPIN)]
        pt = self.query_one("#pairs", DataTable)
        for inv, q, probes in run.pairs():
            v = [run.verdict(p) for p in probes]
            bad, pend, err = v.count("fails"), v.count("pending"), v.count("error")
            if pend:
                st = Text(spin, style="yellow")
            elif bad:
                st = Text("✗", style="bold red")
            elif err:
                st = Text("!", style="bold magenta")
            elif "excepted" in v:
                st = Text("§", style="bold yellow")
            else:
                st = Text("✓", style="bold green")
            try:
                pt.update_cell(self.key_of(inv, q.key), "st", st)
                pt.update_cell(self.key_of(inv, q.key), "bad",
                               Text(f"{bad}/{len(probes)}", style="bold red" if bad else "dim", justify="right"))
            except Exception:
                pass
        log = self.query_one("#log", RichLog)
        while run.log:
            with run.lock:
                line = run.log.pop(0)
            log.write(line)
        if self.dirty.is_set():
            self.dirty.clear()
            self.draw_probes()

    def current_pair(self) -> tuple[I.Invariant, Any, list[I.Probe]]:
        return next((i, q, ps) for i, q, ps in self.run_.pairs() if (i.key, q.key) == self.pair)

    def shown(self) -> list[I.Probe]:
        _, _, probes = self.current_pair()
        if not self.only_bad:
            return probes
        return [p for p in probes if self.run_.verdict(p) in ("fails", "error", "pending") or p.origin == "edit"]

    def draw_probes(self) -> None:
        if self.pair is None:
            return
        inv, q, _ = self.current_pair()
        pt = self.query_one("#probes", DataTable)
        keep = pt.cursor_row
        pt.clear(columns=True)
        probes = self.shown()
        sources = probes[0].sources() if probes else []
        marks = [("⚑ " if p.shrunk else ("⟳ " if p.shrinking else "")) + p.pid for p in probes]
        steps = [p.label() for p in probes]
        # every column as wide as what it holds, its header wrapping at its
        # words, and the case taking what is left, wrapped: nothing is cut
        widths = [max([3] + [len(m) for m in marks]), max([len("changed")] + [len(x) for x in steps])]
        widths += [header_width(s.label) for s in sources]
        pt.add_column("try", key="probe", width=widths[0])
        pt.add_column("what changed", key="step", width=widths[1])
        for s, w in zip(sources, widths[2:]):
            pt.add_column(Text(s.label), key=s.key, width=w)
        pt.add_column("case", key="facts", width=free_width(pt, widths))
        for p, m, step in zip(probes, marks, steps):
            checks = self.run_.checks(p)
            facts = "; ".join(D.diff_facts(q, p.base)) or "the simplest case"
            pt.add_row(Text(m, style="bold"), Text(step),
                       *[verdict_cell(checks[s.key]) for s in sources],
                       Text(facts, style="dim"), key=f"{p.pid}|{id(p)}", height=None)
        if probes:
            pt.move_cursor(row=min(max(keep, 0), len(probes) - 1))
        self.draw_detail()

    def current(self) -> I.Probe | None:
        probes = self.shown()
        pt = self.query_one("#probes", DataTable)
        if not probes or pt.cursor_row is None or pt.cursor_row >= len(probes):
            return None
        return probes[pt.cursor_row]

    def draw_detail(self) -> None:
        inv, q, _ = self.current_pair()
        p = self.current()
        body = self.query_one("#detail-body", Static)
        head = Text.assemble((inv.title, f"bold {INV_STYLE[inv.key]}"), "  ·  ", (q.title, "bold"),
                             (f"   [{q.unit}]", "dim"))
        why = Text(inv.why, style="dim italic")
        if p is None:
            body.update(Group(head, why, Text("Nothing fails here. d shows every try.", style="green")))
            return
        checks = self.run_.checks(p)
        got = self.run_.got(p)
        cites: list[Text] = []
        asks = p.asks()
        verdict = self.run_.verdict(p)
        _, vstyle = VERDICT[verdict]
        tbl = Table(box=None, padding=(0, 1), show_header=True, header_style="dim")
        tbl.add_column("")
        # the mark under a header of its own, at its left edge like the try list's
        tbl.add_column("check", width=5)
        for label in asks:
            tbl.add_column(I.SHOWN.get(label, label), justify="right")
        tbl.add_column("why", style="dim", ratio=1)
        for s in p.sources():
            c = checks[s.key]
            cells = []
            for label in asks:
                a = got.get(label, {}).get(s.key)
                cells.append(Text(a.show() if a else "…", style="bold" if c.verdict == "fails" else ""))
            note = c.detail or ""
            if c.exceptions:
                e = c.exceptions[0]
                note = f"§ {e.reason}"
                # a corpus key is one long word: on lines of its own, folded
                # where it must break rather than cut short
                cites = [Text(f"  {x}", style="dim", overflow="fold") for x in e.cites]
            tbl.add_row(s.label, verdict_cell(c), *cells, note)
        facts = Table(box=None, padding=(0, 1), show_header=True, header_style="dim")
        facts.add_column("fact")
        for label in asks:
            facts.add_column(I.SHOWN.get(label, label), justify="right")
        if p.shrunk is not None:
            facts.add_column("shrunk to", style="bold yellow")
        simplest = q.simplest()
        cases = {label: case for label, (_, case) in asks.items()}
        for f in q.fields:
            vals = [cases[label].get(f.name) for label in asks]
            moved = len({repr(v) for v in vals}) > 1 or vals[0] != simplest[f.name]
            st = "bold" if moved else "dim"
            cols = [Text(f.label, style=st)] + [Text(D.fmt_fact(f, v), style=st) for v in vals]
            if p.shrunk is not None:
                sv = p.shrunk[0][f.name]
                cols.append(Text(D.fmt_fact(f, sv) if sv != simplest[f.name] else "·",
                                 style="bold yellow" if sv != simplest[f.name] else "dim"))
            facts.add_row(*cols)
        parts: list[Any] = [head, why, Text.assemble(f"try {p.pid} · {p.label()} · {p.origin}  ",
                                                     (f" {verdict} ", vstyle), "   ",
                                                     (self.run_.governs(p), "dim"))]
        if p.shrunk is not None:
            case, prm = p.shrunk
            left = D.diff_facts(q, case)
            shown = I.Probe(p.inv, p.qkey, p.pid, case, prm).label()
            parts.append(Text.assemble(("⚑ minimal case: ", "bold yellow"),
                                       "; ".join(left) if left else "the simplest case itself",
                                       f"  ·  {shown}", ("   (still failing)", "dim")))
        elif p.shrinking:
            parts.append(Text("⟳ shrinking… each round asks every one-fact step at once", style="yellow"))
        parts += [Text(""), tbl]
        if cites:
            parts += [Text("The provisions that say so:", style="dim"), *cites]
        parts += [Text(""), facts]
        if q.note:
            parts += [Text(""), Text(q.note, style="dim italic")]
        body.update(Group(*parts))

    # -- events

    @on(DataTable.RowHighlighted, "#pairs")
    def pick_pair(self, ev: DataTable.RowHighlighted) -> None:
        if ev.row_key and ev.row_key.value:
            inv, qkey = ev.row_key.value.split("|", 1)
            if (inv, qkey) != self.pair:
                self.pair = (inv, qkey)
                self.query_one("#probes", DataTable).move_cursor(row=0)
                self.draw_probes()

    @on(DataTable.RowSelected, "#pairs")
    def open_pair(self) -> None:
        self.query_one("#probes", DataTable).focus()

    @on(DataTable.RowHighlighted, "#probes")
    def pick_probe(self) -> None:
        self.draw_detail()

    def action_toggle_all(self) -> None:
        self.only_bad = not self.only_bad
        self.notify("every try" if not self.only_bad else "only the failing tries")
        self.draw_probes()

    def action_shrink(self) -> None:
        p = self.current()
        if p is None or self.run_.verdict(p) != "fails":
            self.notify("Pick a failing try to shrink.", severity="warning")
            return
        if p.q.shared:
            self.notify("Shrinking a salary try loads the root once a round: minutes each.", timeout=6)
        self.shrink(p)

    @work(thread=True)
    def shrink(self, p: I.Probe) -> None:
        self.run_.shrink(p)

    def action_edit(self) -> None:
        p = self.current()
        if p is None:
            _, _, probes = self.current_pair()
            p = probes[0] if probes else None
        if p is None:
            return

        def back(out: dict | None) -> None:
            if out is not None:
                self.only_bad = True
                self.edit(p, out)

        self.push_screen(EditScreen(p.q, p.base), back)

    @work(thread=True)
    def edit(self, p: I.Probe, case: dict) -> None:
        new = self.run_.edit(p, case)
        self.run_.say(f"{new.pid}: {self.run_.verdict(new)}")

    def action_reseed(self) -> None:
        self.start(self.args.seed + 1)

    def action_set_seed(self) -> None:
        self.push_screen(SeedScreen(), lambda s: s is not None and self.start(s))

    def action_export(self) -> None:
        path = I.OUT / f"report-{self.run_.seed}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(I.markdown(self.run_), encoding="utf-8")
        self.notify(f"written {path.relative_to(I.ROOT)}")
