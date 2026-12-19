"""The explorer tools/difffuzz.py opens: questions on the left, the case
table and one case's answers on the right, the run's progress below.

    ↑↓ / enter   move, open a question or a case
    tab          next pane
    d            show every case / only the disagreeing ones
    m            shrink the case under the cursor to the facts it needs
    e            edit the case under the cursor and ask again
    r / s        a new seed / a seed you type
    x            write the markdown report
    q            quit
"""
from __future__ import annotations

import argparse
import threading
import time
from datetime import date
from typing import Any

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, ProgressBar, RichLog,
                             Select, Static, Switch)

import difffuzz as D
import difffuzz_questions as Q

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
AREA = {"salary": ("₪", "yellow"), "right": ("R", "cyan"), "obligation": ("O", "magenta")}
COLL = {"root": ("law", "bold cyan"), "statute": ("statute", "bright_blue"), "takanon": ("takanon", "green"),
        "agreement": ("agreement", "yellow"), "circular": ("circular", "magenta")}


def cell(row: D.Row, q: Q.Question, s: Q.Source) -> Text:
    a = row.answers.get(s.key)
    if a is None:
        return Text("…", style="dim")
    txt = a.show()
    if a.error:
        return Text(txt, style="bold magenta")
    if not a.answered:
        return Text(txt, style="dim")
    if s.governs:
        return Text(txt, style="bold cyan")
    verdict = row.verdict(q)
    st = row.standing(q, s.key)
    if verdict != "disagree":
        return Text(txt + (" ★" if st == "governs" and verdict == "expected" else ""), style="green")
    if s.key in row.below_floor(q):
        return Text(f"{txt} ↓", style="bold red")
    # coloured by precedence, never by the majority: the type that governs is
    # the reference (★), a circular above the agreement is a term §22 may let
    # stand (↑), and only a source that gives way is red
    mark = " ◆" if row.pair and s.key in row.pair else ""
    return {"governs": Text(f"{txt} ★{mark}", style="bold black on green"),
            "agrees": Text(txt + mark, style="green"),
            "above": Text(f"{txt} ↑{mark}", style="bold black on yellow"),
            "yields": Text(txt + mark, style="bold red")}[st]


class SeedScreen(ModalScreen[int | None]):
    CSS = "SeedScreen {align: center middle;} #box {width: 40; height: auto; border: thick $accent; padding: 1 2; background: $panel;}"

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Label("Seed to draw from")
            yield Input(placeholder="e.g. 42", type="integer", id="seed")

    @on(Input.Submitted)
    def done(self, ev: Input.Submitted) -> None:
        self.dismiss(int(ev.value) if ev.value.strip() else None)

    def key_escape(self) -> None:
        self.dismiss(None)


class EditScreen(ModalScreen[dict | None]):
    """Every fact of a question, prefilled from a case."""
    CSS = """
    EditScreen {align: center middle;}
    #box {width: 84; height: 90%; border: thick $accent; background: $panel; padding: 0 1;}
    .fact {height: auto; margin: 0 0;}
    .fact Label {width: 34; padding: 1 1 0 0; content-align: right middle;}
    .fact Input, .fact Select {width: 1fr;}
    #buttons {height: auto; align: right middle; padding: 1 0;}
    """

    def __init__(self, q: Q.Question, case: dict) -> None:
        super().__init__()
        self.q, self.case = q, case

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="box"):
            yield Label(Text.assemble(("Ask again: ", "bold"), self.q.title))
            for i, f in enumerate(self.q.fields):
                v = self.case[f.name]
                with Horizontal(classes="fact"):
                    yield Label(f.label)
                    if f.kind == "bool":
                        yield Switch(value=bool(v), id=f"f{i}")
                    elif f.kind == "enum":
                        yield Select([(c, c) for c in f.choices], value=v, allow_blank=False, id=f"f{i}")
                    elif f.kind == "date":
                        yield Input(f"{v.month}/{v.year}", placeholder="month/year", id=f"f{i}")
                    else:
                        yield Input(str(v), type="number", id=f"f{i}")
            with Horizontal(id="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Ask the L4", variant="primary", id="ask")

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)

    def key_escape(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#ask")
    def ask(self) -> None:
        out: dict[str, Any] = {}
        for i, f in enumerate(self.q.fields):
            w = self.query_one(f"#f{i}")
            if f.kind == "bool":
                out[f.name] = w.value
            elif f.kind == "enum":
                out[f.name] = w.value
            elif f.kind == "date":
                m, y = w.value.split("/")
                out[f.name] = date(int(y), int(m), 1)
            elif f.kind == "int":
                out[f.name] = int(float(w.value))
            else:
                out[f.name] = float(w.value)
        self.dismiss(out)


class FuzzApp(App):
    TITLE = "L4 diff fuzz"
    CSS = """
    Screen {layout: vertical;}
    #main {height: 1fr;}
    #left {width: 62; border-right: tall $primary-background;}
    #questions {height: 1fr;}
    #right {width: 1fr;}
    #cases {height: 1fr; min-height: 8;}
    #detail {height: 1fr; border-top: tall $primary-background; padding: 0 1;}
    #bar {height: 1; padding: 0 1; background: $boost;}
    #bar ProgressBar {width: 1fr;}
    #bar Bar {width: 1fr;}
    #runinfo {width: auto; padding: 0 1 0 2;}
    #log {height: 7; border-top: tall $primary-background;}
    DataTable > .datatable--cursor {background: $accent 40%;}
    """
    BINDINGS = [
        Binding("d", "toggle_all", "all/disagreeing"),
        Binding("m", "shrink", "shrink"),
        Binding("e", "edit", "edit & ask"),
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
        self.qkey: str | None = None
        self.edits = 0
        self.run_: D.Run | None = None

    # -- layout

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield DataTable(id="questions", cursor_type="row", zebra_stripes=True)
            with Vertical(id="right"):
                yield DataTable(id="cases", cursor_type="row", zebra_stripes=True)
                yield VerticalScroll(Static(id="detail-body"), id="detail")
        with Horizontal(id="bar"):
            yield ProgressBar(total=1000, show_eta=False, id="progress")
            yield Static(id="runinfo")
        yield RichLog(id="log", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        qt = self.query_one("#questions", DataTable)
        qt.add_column(" ", key="st", width=2)
        qt.add_column(" ", key="area", width=1)
        qt.add_column("question", key="q", width=46)
        qt.add_column("✗", key="bad", width=7)
        self.start(self.args.seed)
        self.set_interval(0.4, self.tick)

    def start(self, seed: int) -> None:
        self.args.seed = seed
        self.run_ = D.Run(seed, self.args.n, self.args.only, self.args.workers, on_change=self.dirty.set,
                          bounds=self.args.bounds,
                          derived=getattr(self.args, "derived", False), mcp=D.mcp_target(self.args))
        self.sub_title = (f"seed {seed} · {self.args.n} cases a question · "
                          + (f"MCP {self.run_.mcp.deployment}" if self.run_.mcp else f"tree {self.run_.state[:9]}"))
        qt = self.query_one("#questions", DataTable)
        qt.clear()
        for q in self.run_.questions:
            ic, st = AREA[q.area]
            qt.add_row(" ", Text(ic, style=f"bold {st}"), Text(q.title), "", key=q.key)
        self.qkey = self.qkey if self.qkey in self.run_.rows else self.run_.questions[0].key
        self.query_one("#log", RichLog).write(Text.from_markup(
            f"[bold]seed {seed}[/]: {len(self.run_.questions)} questions, {self.args.n} cases each. "
            "The salary questions wait on the root, which loads in a few minutes; the rest answer as they go."))
        self.go(self.run_)
        self.dirty.set()

    @work(thread=True, exclusive=False)
    def go(self, run: D.Run) -> None:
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
        qt = self.query_one("#questions", DataTable)
        for q in run.questions:
            rows = run.rows[q.key]
            v = [r.verdict(q) for r in rows]
            bad = v.count("disagree")
            pend = v.count("pending")
            err = v.count("error")
            if pend:
                st = Text(spin, style="yellow")
            elif bad:
                st = Text("✗", style="bold red")
            elif err:
                st = Text("!", style="bold magenta")
            else:
                st = Text("✓", style="bold green")
            badtxt = Text(f"{bad}/{len(rows)}", style="bold red" if bad else "dim")
            try:
                qt.update_cell(q.key, "st", st)
                qt.update_cell(q.key, "bad", badtxt)
            except Exception:
                pass
        log = self.query_one("#log", RichLog)
        while run.log:
            with run.lock:
                line = run.log.pop(0)
            log.write(line)
        if self.dirty.is_set():
            self.dirty.clear()
            self.draw_cases()

    def question(self) -> Q.Question:
        return next(q for q in self.run_.questions if q.key == self.qkey)

    def shown_rows(self) -> list[D.Row]:
        q = self.question()
        rows = self.run_.rows[q.key]
        if not self.only_bad:
            return rows
        bad = [r for r in rows if r.verdict(q) in ("disagree", "error", "pending") or r.cid.startswith("edit")]
        return bad

    def draw_cases(self) -> None:
        q = self.question()
        ct = self.query_one("#cases", DataTable)
        keep = ct.cursor_row
        ct.clear(columns=True)
        ct.add_column("case", key="case", width=8)
        for s in q.sources:
            name, style = COLL[s.collection]
            ct.add_column(Text(s.label, style=style), key=s.key)
        ct.add_column("facts away from the simplest case", key="facts")
        rows = self.shown_rows()
        for r in rows:
            mark = "⚑ " if r.shrunk else ("⟳ " if r.shrinking else "")
            facts = "; ".join(D.diff_facts(q, r.case)) or "the simplest case"
            ct.add_row(Text(mark + r.cid, style="bold"), *[cell(r, q, s) for s in q.sources],
                       Text(facts, style="dim"), key=r.cid)
        if rows:
            ct.move_cursor(row=min(max(keep, 0), len(rows) - 1))
        self.draw_detail()

    def current(self) -> D.Row | None:
        rows = self.shown_rows()
        ct = self.query_one("#cases", DataTable)
        if not rows or ct.cursor_row is None or ct.cursor_row >= len(rows):
            return None
        return rows[ct.cursor_row]

    def draw_detail(self) -> None:
        q = self.question()
        r = self.current()
        body = self.query_one("#detail-body", Static)
        head = Text.assemble((q.title, "bold"), (f"   [{q.unit}]", "dim"))
        if r is None:
            empty = Text("No case disagrees here: every source that answered gave the same answer. "
                         "d shows every case.", style="green")
            body.update(Group(head, empty, Text(q.note, style="dim italic")) if q.note else Group(head, empty))
            return
        verdict = r.verdict(q)
        vstyle = {"disagree": "bold white on red", "expected": "bold black on yellow",
                  "agree": "bold black on green", "pending": "yellow",
                  "error": "bold magenta", "silent": "dim", "elsewhere": "dim"}[verdict]
        ans = Table(box=None, padding=(0, 1), show_header=True, header_style="dim")
        ans.add_column("source")
        ans.add_column("", width=9)
        ans.add_column("answer", justify="right")
        ans.add_column("speaks to", style="dim")
        for s in q.sources:
            name, style = COLL[s.collection]
            a = r.answers.get(s.key)
            ans.add_row(s.label, Text(name, style=style), cell(r, q, s),
                        (a.error[:120] if a and a.error else
                         f"from {r.chosen[s.key]}" if s.key in r.chosen else
                         "none of its instruments answers" if s.members else s.who))
            # a document type's side: its instruments, the one that answered first
            for m in s.members:
                ma = r.answers.get(m.key)
                picked = r.chosen.get(s.key) == m.label
                ans.add_row(Text(("  ▸ " if picked else "    ") + m.label, style="bold" if picked else "dim"), "",
                            Text(ma.show() if ma else "…", style="bold" if picked else "dim"),
                            Text(m.who, style="dim"))
        facts = Table(box=None, padding=(0, 1), show_header=True, header_style="dim")
        facts.add_column("fact")
        facts.add_column("this case")
        if r.shrunk is not None:
            facts.add_column("shrunk to", style="bold yellow")
        simplest = q.simplest()
        for f in q.fields:
            v = r.case[f.name]
            st = "bold" if v != simplest[f.name] else "dim"
            cols = [Text(f.label, style=st), Text(D.fmt_fact(f, v), style=st)]
            if r.shrunk is not None:
                sv = r.shrunk[f.name]
                cols.append(Text(D.fmt_fact(f, sv) if sv != simplest[f.name] else "·",
                                 style="bold yellow" if sv != simplest[f.name] else "dim"))
            facts.add_row(*cols)
        parts: list[Any] = [head, Text.assemble(f"case {r.cid}  ", (f" {verdict} ", vstyle))]
        if verdict == "expected":
            for e in r.expected(q) or []:
                parts.append(Text.assemble(("expected: ", "bold yellow"),
                                           f"{' / '.join(sorted(e.between))}, the {e.governs} answer stands. ",
                                           e.reason, (f"  ({'; '.join(e.cites)})", "dim")))
        elif verdict == "elsewhere":
            parts.append(Text(q.elsewhere_note, style="dim"))
        elif verdict == "disagree":
            for w in r.why_not_expected(q):
                parts.append(Text.assemble(("listed, but not expected: ", "bold red"), w))
        if verdict in ("disagree", "expected"):
            _, rkey, why = r.reference(q)
            rs = next((s for s in q.sources if s.key == rkey), None)
            if rs is not None:
                parts.append(Text.assemble(("★ the answer read against: ", "bold green"), rs.label,
                                           (f" — {why}", "dim")))
            above = [s.label for s in q.sources if r.standing(q, s.key) == "above"]
            if above:
                parts.append(Text.assemble(("↑ above the agreement: ", "bold yellow"), ", ".join(above),
                                           (" — a term in the employee's favour stands by §22, "
                                            "as far as §29 lets it", "dim")))
        floor = r.below_floor(q)
        if floor:
            parts.append(Text("↓ below the statute's floor: " + ", ".join(
                s.label for s in q.sources if s.key in floor), style="bold red"))
        if r.shrunk is not None:
            left = D.diff_facts(q, r.shrunk)
            parts.append(Text.assemble(("⚑ minimal case: ", "bold yellow"),
                                       "; ".join(left) if left else "the simplest case itself",
                                       (f"   (keeps {' vs '.join(r.pair or ())} apart)", "dim")))
        elif r.shrinking:
            parts.append(Text("⟳ shrinking… each round asks every one-fact step at once", style="yellow"))
        parts += [Text(""), ans, Text(""), facts]
        if q.note:
            parts += [Text(""), Text(q.note, style="dim italic")]
        body.update(Group(*parts))

    # -- events

    @on(DataTable.RowHighlighted, "#questions")
    def pick_question(self, ev: DataTable.RowHighlighted) -> None:
        if ev.row_key and ev.row_key.value != self.qkey:
            self.qkey = ev.row_key.value
            self.query_one("#cases", DataTable).move_cursor(row=0)
            self.draw_cases()

    @on(DataTable.RowSelected, "#questions")
    def open_question(self) -> None:
        self.query_one("#cases", DataTable).focus()

    @on(DataTable.RowHighlighted, "#cases")
    def pick_case(self) -> None:
        self.draw_detail()

    def action_toggle_all(self) -> None:
        self.only_bad = not self.only_bad
        self.notify("every case" if not self.only_bad else "only the disagreeing cases")
        self.draw_cases()

    def action_shrink(self) -> None:
        r = self.current()
        q = self.question()
        if r is None or r.verdict(q) != "disagree":
            self.notify("Pick a disagreeing case to shrink.", severity="warning")
            return
        if q.parts:
            self.notify("A bundle is not shrunk: shrink the case in one of its parts' questions.", severity="warning")
            return
        if q.shared:
            self.notify("Shrinking a salary case loads the root once a round: minutes each.", timeout=6)
        self.shrink(q, r)

    @work(thread=True)
    def shrink(self, q: Q.Question, r: D.Row) -> None:
        self.run_.shrink(q, r)

    def action_edit(self) -> None:
        q = self.question()
        r = self.current()
        case = r.case if r else self.run_.rows[q.key][0].case

        def back(out: dict | None) -> None:
            if out is None:
                return
            self.edits += 1
            self.only_bad = True
            self.ask(q, out, f"edit{self.edits}")

        self.push_screen(EditScreen(q, case), back)

    @work(thread=True)
    def ask(self, q: Q.Question, case: dict, cid: str) -> None:
        self.run_.say(f"asking {len(q.sources)} sources about {cid} of {q.key}")
        row = self.run_.ask(q, case, cid)
        self.run_.say(f"{cid}: {row.verdict(q)}")

    def action_reseed(self) -> None:
        self.start(self.args.seed + 1)

    def action_set_seed(self) -> None:
        self.push_screen(SeedScreen(), lambda s: s is not None and self.start(s))

    def action_export(self) -> None:
        path = D.OUT / f"report-{self.run_.seed}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(D.markdown(self.run_), encoding="utf-8")
        self.notify(f"written {path.relative_to(D.ROOT)}")
