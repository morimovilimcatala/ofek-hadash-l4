"""Read the vendored corpus snapshot (corpus/akn/) into what the site shows.

The corpus is the source of the TEXT; this repository never edits it. A
section is read into ROWS, one per thing the reader sees: a numbered or
headed element's label, and each <p>. Every row has a KEY, which is what an
L4 file cites to sit beside it:

  * an element's eId — its label row (which, when the label is a bare number,
    is also the row of its first <p>), or, with no label, its first <p>
  * "<eId>/p<N>" — the N-th <p> (1-based) held directly by that element,
    for the clauses the corpus publishes as running paragraphs without an
    eId of their own (§1.23 is one)

An <attachment> holds an annex's <doc>, or an <interstitial>: a line the
page prints between two annexes, heading the ones after it (the 30.9.2016
agreement's "טבלאות שכר לעובדי הוראה בתפקידי פיקוח ומטה", MMS-634). The
interstitial is an element with no label, so its line is keyed the same way
as any other: "<interstitial eId>/p1", cited also by the interstitial's eId,
and it is read where the corpus puts it, between the annexes.

A sic mark is the corpus's: its <noteRef class="sic"> and the <note> it
points to are carried through as given, never re-read here (README, "The
corpus decides the text").

A quotation's marks are the corpus's too, but they are not in its text: the
corpus keeps them in the `startQuote`/`endQuote` attributes of <quotedText>
and <quotedStructure>, and its reader prints them back around the quoted
words. Every row reads an element's words through `printed`, which puts them
back the same way (MMS-661).
"""
from __future__ import annotations

import copy as copy_module
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "corpus" / "akn"
AKN = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"

# elements that carry a number or heading of their own in this corpus
STRUCTURE = {"chapter", "section", "subsection", "paragraph", "subparagraph",
             "clause", "point", "hcontainer", "article", "part", "list",
             "item", "indent", "interstitial"}


@dataclass
class Run:
    """A stretch of a row's text; `sic` is the corpus note on the stretch."""
    text: str
    sic: str | None = None


@dataclass
class Row:
    key: str
    depth: int
    kind: str                      # "label" | "text"
    num: str = ""
    heading: str = ""
    runs: list[Run] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    cells: list[list[str]] | None = None   # a table: rows of cell texts
    # each cell's (rowspan, colspan), parallel to `cells`: the corpus
    # publishes a cell the page's rules merge once, with its span (MMS-497)
    spans: list[list[tuple[int, int]]] | None = None

    @property
    def text(self) -> str:
        if self.cells is not None:
            return " | ".join(" ".join(row) for row in self.cells)
        return "".join(r.text for r in self.runs)


@dataclass
class Section:
    eid: str
    num: str
    heading: str
    chapter_eid: str
    chapter_num: str
    chapter_heading: str
    rows: list[Row]

    @property
    def slug(self) -> str:
        """The section's name in a file or page name: its number, or an
        agreement's preamble or sign-off by its part's name (a Hebrew file
        name is not one every tool opens)."""
        return file_name(self.num)

    def keys(self) -> set[str]:
        out = set()
        for r in self.rows:
            out.add(r.key)
            out.update(r.aliases)
        return out


def squash(s: str) -> str:
    return " ".join(s.replace("​", "").split())


def tag(e) -> str:
    return e.tag.replace(AKN, "")


def printed(e, aside=lambda child: False):
    """The words an element prints, in order, as the corpus reader prints
    them: a quotation's `startQuote` before its words and its `endQuote`
    after them (MMS-661). The corpus keeps a quotation's marks in those
    attributes and not in its text, so `itertext()` alone reads every
    amending sentence without them ("במקום המלים מ-4.25% ... יבוא מ-4% ...").

    A quotation may open and not close (the page prints no closing mark),
    and its marks are where the corpus reader puts them: around the
    element's own words, not inside them. A <quotedStructure> is a block
    there — the reader prints its marks before its first clause and after
    its last, each on the clause's line — so on one line a block's marks
    stand against its first and last words, and the line breaks around the
    block are one space each, outside its marks. A <quotedText> is inline,
    and its marks are put back exactly where the reader prints them, a space
    inside included.

    Yields strings, and yields as itself, unread, a child `aside` picks out
    (a sic noteRef, for `runs_of`); that child's tail is read as usual."""
    # A BULLETED LIST (MMS-906) is a <blockList> of <item>s, each holding
    # the paragraph it was. Its lines are still one space apart, as the
    # paragraphs were: the layout around its items is not read as words.
    listed = tag(e) in ("blockList", "item")
    kids = list(e)

    def inner():
        if e.text and not (listed and not e.text.strip()):
            yield e.text
        for i, ch in enumerate(kids):
            if aside(ch):
                yield ch
            else:
                yield from printed(ch, aside)
            if ch.tail and not (listed and not ch.tail.strip()
                                and (tag(e) == "item" or i == len(kids) - 1)):
                yield ch.tail
    opener, closer = e.get("startQuote"), e.get("endQuote")
    if not (opener or closer):
        yield from inner()
        return
    pieces = list(inner())
    block = tag(e) == "quotedStructure"
    if block:
        texts = [i for i, x in enumerate(pieces) if isinstance(x, str)]
        for i in texts:                      # the block's first words
            pieces[i] = pieces[i].lstrip()
            if pieces[i]:
                break
        for i in reversed(texts):            # and its last
            pieces[i] = pieces[i].rstrip()
            if pieces[i]:
                break
        yield " "
    if opener:
        yield opener
    yield from (x for x in pieces if not isinstance(x, str) or x)
    if closer:
        yield closer
    if block:
        yield " "


def words(e) -> str:
    """An element's printed words in one line (`printed`, squashed)."""
    return squash("".join(printed(e)))


def page_of(item):
    """A <tocItem>'s printed page, its <inline name="tocPage"> (MMS-907)."""
    for c in item:
        if tag(c) == "inline" and c.get("name") == "tocPage":
            return c
    return None


def without_page(item):
    """A <tocItem> without its page: the entry, as its table cell printed
    it (MMS-907)."""
    page = page_of(item)
    if page is None:
        return item
    copy = copy_module.deepcopy(item)
    for c in list(copy):
        if tag(c) == "inline" and c.get("name") == "tocPage":
            copy.remove(c)
    return copy


def label_of(e) -> tuple[str, str]:
    num = e.find(AKN + "num")
    head = e.find(AKN + "heading")
    return (words(num) if num is not None else "",
            words(head) if head is not None else "")


@lru_cache(maxsize=None)
def load(relative: str):
    return ET.parse(CORPUS / relative).getroot()


def sic_notes(root) -> dict[str, str]:
    return {n.get("eId"): words(n)
            for n in root.iter(AKN + "note") if n.get("class") == "sic"}


def runs_of(p, notes: dict[str, str]) -> list[Run]:
    """The text of a <p>, split where the corpus marks a sic.

    The corpus puts <noteRef class="sic" href="#note"> right after the words
    the page prints wrongly; the run before it is what the mark is about.
    The words are `printed`'s, a quotation's marks with them."""
    out: list[Run] = []
    aside = (lambda ch: tag(ch) in ("note", "embeddedStructure")
             or (tag(ch) == "noteRef" and ch.get("class") == "sic"))
    for piece in printed(p, aside):
        if isinstance(piece, str):
            out.append(Run(piece))
        elif tag(piece) == "noteRef":
            note = notes.get((piece.get("href") or "").lstrip("#"), "כך במקור")
            if out:
                out[-1].sic = note
            else:
                out.append(Run("", note))
    # collapse whitespace across runs without losing the sic boundaries
    merged: list[Run] = []
    for r in out:
        t = re.sub(r"\s+", " ", r.text.replace("​", ""))
        if merged and merged[-1].sic is None and r.sic is None:
            merged[-1].text += t
        else:
            merged.append(Run(t, r.sic))
    if merged:
        merged[0].text = merged[0].text.lstrip()
        merged[-1].text = merged[-1].text.rstrip()
    return [r for r in merged if r.text or r.sic]


def section_rows(sec, notes, holder0: str | None = None) -> list[Row]:
    rows: list[Row] = []

    def paragraph(p, holder: str, depth: int, counter: dict):
        counter[holder] = counter.get(holder, 0) + 1
        key = f"{holder}/p{counter[holder]}"
        row = Row(key, depth, "text", runs=runs_of(p, notes))
        if not row.text.strip() and not any(r.sic for r in row.runs):
            return
        # a numbered clause and its first paragraph are one row: the
        # number is printed before the words, and a rule citing the
        # clause sits beside them
        last = rows[-1] if rows else None
        if (counter[holder] == 1 and last is not None and last.kind == "label"
                and last.key == holder and not last.heading):
            last.kind, last.runs = "text", row.runs
            last.aliases.append(key)
            return
        # an element with no label of its own is cited by its eId
        # and lands on its first paragraph
        if counter[holder] == 1 and holder not in labelled:
            row.aliases.append(holder)
        rows.append(row)

    def walk(e, holder: str, depth: int, counter: dict):
        for ch in e:
            t = tag(ch)
            if t in ("num", "heading", "note", "meta"):
                continue
            if t == "table":
                # A TABLE'S TITLE IS ITS <caption> (MMS-900). It was a
                # paragraph before the table until the corpus moved it there,
                # so it stays the paragraph row it was, with the key it had:
                # no citation of it moves.
                cap = ch.find(AKN + "caption")
                if cap is not None:
                    paragraph(cap, holder, depth, counter)
                # a table is one row, cited whole: "<holder>/t<N>"
                tables[holder] = tables.get(holder, 0) + 1
                trs = [[c for c in tr if tag(c) in ("td", "th")]
                       for tr in ch.iter(AKN + "tr")]
                cells = [[words(c) for c in tr] for tr in trs]
                spans = [[(int(c.get("rowspan") or 1), int(c.get("colspan") or 1))
                          for c in tr] for tr in trs]
                rows.append(Row(f"{holder}/t{tables[holder]}", depth, "text",
                                cells=cells, spans=spans))
                continue
            if t == "toc":
                # A PRINTED TABLE OF CONTENTS IS A <toc> (MMS-907), a
                # <tocItem> per entry. The corpus made it from a table of two
                # columns, the entry and its page, and the page is the item's
                # <inline name="tocPage">: it stays the table row it was, with
                # the key it had, so no citation of it moves. A toc printed as
                # lines, with no page apart, is a paragraph row per entry.
                items = [c for c in ch if tag(c) == "tocItem"]
                if any(page_of(i) is not None for i in items):
                    tables[holder] = tables.get(holder, 0) + 1
                    cells = [[words(without_page(i)),
                              words(page_of(i)) if page_of(i) is not None else ""]
                             for i in items]
                    rows.append(Row(f"{holder}/t{tables[holder]}", depth, "text",
                                    cells=cells,
                                    spans=[[(1, 1)] * len(r) for r in cells]))
                else:
                    for i in items:
                        paragraph(i, holder, depth, counter)
                continue
            if t == "p":
                paragraph(ch, holder, depth, counter)
                # a document the paragraph quotes whole (the takanon's §6.20
                # prints the 1982 agreement) is its own structure: its
                # paragraphs are rows under it, cited by their own eIds, and
                # the paragraph's row holds only the words around it
                for emb in ch:
                    if tag(emb) == "embeddedStructure" and emb.get("eId"):
                        walk(emb, emb.get("eId"), depth + 1, counter)
                continue
            eid = ch.get("eId")
            if eid and t in STRUCTURE:
                num, head = label_of(ch)
                if num or head:
                    labelled.add(eid)
                    rows.append(Row(eid, depth, "label", num, head))
                walk(ch, eid, depth + 1, counter)
            else:
                walk(ch, holder, depth, counter)

    labelled: set[str] = set()
    tables: dict[str, int] = {}
    walk(sec, holder0 or sec.get("eId"), 0, {})
    return rows


# the corpus repeats the portal's breadcrumb as each section's first block
BREADCRUMB = re.compile(r"^תחום תנאי שירות עובדי הוראה תקנון שירות עובדי הוראה")


# A document that is not divided into chapters and sections — a circular, a
# letter — is one Section: its front matter, body, sign-off and annexes.
# Parts with no eId of their own are keyed by the part's name.
WHOLE_PARTS = ("preamble", "mainBody", "body", "conclusions", "attachments")


# The documents divided into chapters and sections. Every other document is
# whole — a circular, an agreement not yet read section by section, and the
# department's web pages that the corpus files in the takanon collection
# beside the takanon itself. The takanon divides into <chapter>s of
# <section>s; an agreement into <part>s of <article>s, with its preamble and
# its sign-off each a section of its own (the agreement's §1: "המבוא להסכם
# זה ... מהווים חלק בלתי נפרד ממנו").
#
# An agreement's annexes, where it has them, are a section each, after its
# sign-off: the Oz LaTmura agreement of 14.8.2011 prints fourteen (נספח א'
# … נספח ו'), and §1 makes them "חלק בלתי נפרד" of it. An annex is cited by
# its label ("נספח א'1") and its file and page are named in ASCII
# (`annex-a1`), as the preamble's are.
SECTIONED = {"takanon/takanon-sherut-ovdei-horaa.xml",
             "agreements/ofek-hadash/2008-12-25_ofek-hadash_base-agreement.xml",
             "agreements/oz-latmura/2011-08-14_oz-latmura_founding-agreement.xml"}
# EVERY L4 MODULE'S NAME IS UNIQUE IN THE REPOSITORY (the client, 2026-10-21,
# MMS-524): the pinned compiler finds an import by its bare file name, so one
# codebase, in which any file imports any other, needs one namespace. A
# sectioned document's section files carry this prefix where their numbers
# would collide with another document's: the base agreement's §9 is
# `base-agreement-9.l4`, its shared helpers `base-agreement-common.l4` (in
# l4/shared/, outside the document mirror, MMS-776), and
# the takanon's §9 stays `9.l4`. l4/modules/ links every module by its name
# (tools/modules.py).
MODULE_PREFIX = {"agreements/ofek-hadash/2008-12-25_ofek-hadash_base-agreement.xml": "base-agreement-",
                 "agreements/oz-latmura/2011-08-14_oz-latmura_founding-agreement.xml": "oz-founding-"}


def module_prefix(relative: str) -> str:
    return MODULE_PREFIX.get(relative, "")

# how a sectioned document divides: (chapter element, section element)
DIVISIONS = (("chapter", "section"), ("part", "article"))
# the parts of an agreement outside its parts and articles, each one section,
# keyed and cited the way a whole document's are
FRAME_PARTS = {"preamble": "פתיח", "conclusions": "חתימה"}
# an annex's label, and the chapter its annexes are listed under
ANNEX = "נספח "
ANNEXES = "נספחים"
# an enclosed letter: an <attachment> whose <doc name="letter"> the corpus
# gives no label, since the "[מכתב נלווה: …]" line opening it is the
# transcriber's and not the letter's title (MMS-588). It is a section of
# its own, named by its place among the document's letters.
LETTER = "מכתב נלווה "
HEB_LATIN = dict(zip("אבגדהוזחטיכלמנסעפצקרשת",
                     "a b g d h v z ch t y k l m n s e p ts q r sh t".split()))


def unnumbered(num: str) -> bool:
    """A section cited by its name, not as "§<num>": an agreement's
    preamble, sign-off and annexes."""
    return num in FRAME_PARTS.values() or num.startswith(ANNEX) or num.startswith(LETTER)


def is_whole(relative: str) -> bool:
    return relative not in SECTIONED


def whole_section(relative: str) -> Section:
    root = load(relative)
    notes = sic_notes(root)
    doc = root[0]
    rows: list[Row] = []
    for part in doc:
        name = tag(part)
        if name not in WHOLE_PARTS:
            continue
        key = {"mainBody": "body"}.get(name, name)
        part_rows = section_rows(part, notes, key)
        if part_rows:
            rows.append(Row(key, 0, "label", "", {"preamble": "פתיח", "body": "",
                                                   "conclusions": "חתימה",
                                                   "attachments": "נספחים"}.get(key, key)))
            rows += [r for r in part_rows]
    rows = [r for r in rows if not (r.kind == "label" and r.key == "body" and not r.heading)]
    stem = Path(relative).stem
    return Section(stem, stem, title(relative), "", "", "", rows)


def file_name(num: str) -> str:
    if num.startswith(ANNEX):    # "נספח א'1" -> "annex-a1"
        return "annex-" + "".join(HEB_LATIN.get(c, c) for c in num[len(ANNEX):] if c.isalnum())
    if num.startswith(LETTER):  # "מכתב נלווה 3" -> "letter-3"
        return "letter-" + num[len(LETTER):]
    return {v: k for k, v in FRAME_PARTS.items()}.get(num, num)


def frame_section(part, notes) -> Section | None:
    """An agreement's preamble or sign-off as a section of its own: its
    rows keyed "<part>/p<N>", as a whole document keys them."""
    key = tag(part)
    rows = section_rows(part, notes, key)
    if not rows:
        return None
    name = FRAME_PARTS[key]
    return Section(key, name, "", key, "", name, rows)


def is_letter(att) -> bool:
    doc = att.find(AKN + "doc")
    return doc is not None and doc.get("name") == "letter" and not label_of(att)[1]


def annex_section(att, notes, letter: int = 0) -> Section | None:
    """An agreement's annex as a section of its own, under the chapter of
    its annexes: its rows keyed from its own eId down, as a whole document
    keys them. An enclosed letter (the `letter`-th of the document) is
    labelled LETTER and its number, and headed by the transcriber's note
    that opens it, as the corpus reader lists it."""
    rows = section_rows(att, notes, att.get("eId"))
    if not rows:
        return None
    _, label = label_of(att)
    head = ""
    if letter:
        label = f"{LETTER}{letter}"
        head = re.sub(r"^\[מכתב נלווה:\s*|\]$", "", rows[0].text.strip())
    return Section(att.get("eId"), label, head, "attachments", "", ANNEXES, rows)


def sections(relative: str) -> list[Section]:
    if is_whole(relative):
        return [whole_section(relative)]
    root = load(relative)
    notes = sic_notes(root)
    out = []
    chapter_tag, section_tag = next(d for d in DIVISIONS if root.find(f".//{AKN}{d[0]}") is not None)
    frame = {tag(p): p for p in root[0] if tag(p) in FRAME_PARTS or tag(p) == "attachments"}
    if "preamble" in frame and (s := frame_section(frame["preamble"], notes)):
        out.append(s)
    for chap in root.iter(AKN + chapter_tag):
        cnum, chead = label_of(chap)
        secs = [s for s in chap if tag(s) == section_tag]
        if not secs:
            # a chapter the corpus holds as one block (9, 10, 11, 14)
            secs = [chap]
        for s in secs:
            num, head = label_of(s)
            rows = section_rows(s, notes)
            rows = [r for r in rows if not BREADCRUMB.match(r.text)]
            if s is chap:
                num, head = cnum, chead
                rows = [r for r in rows if r.key != s.get("eId")]
            out.append(Section(s.get("eId"), num, head, chap.get("eId"),
                               cnum, chead, rows))
    if "conclusions" in frame and (s := frame_section(frame["conclusions"], notes)):
        out.append(s)
    # an interstitial is no annex: its lines open the section of the annex
    # after it, which they head
    pending: list[Row] = []
    letters = 0
    for att in frame.get("attachments", []):
        if tag(att) != "attachment":
            continue
        letters += is_letter(att)
        if att.find(AKN + "interstitial") is not None:
            pending += section_rows(att, notes, att.get("eId"))
        elif s := annex_section(att, notes, letters if is_letter(att) else 0):
            s.rows[:0], pending = pending, []
            out.append(s)
    if pending:
        raise ValueError(f"{relative}: an interstitial after the last annex heads nothing")
    return out


def title(relative: str) -> str:
    root = load(relative)
    for t in ("docTitle", "longTitle", "shortTitle"):
        e = root.find(f".//{AKN}{t}")
        if e is not None:
            return words(e)
    return relative
