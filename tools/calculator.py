"""The salary calculator (calculator.html): a month's salary by the law,
evaluated in the browser by L4 itself (MMS-525; the client, 2026-10-22: "if
a teacher wants to know his salary he wants to know the law, he doesn't care
about the underlying documents").

The page asks l4/roots/salary-root.l4: §1.1's components, each the root's
governing answer where the root has a pay item for it and §1.1's figure
where it has none yet, and why — the instrument that governs, the rule of
precedence, what every instrument that speaks says. Nothing here computes a
salary. The page ships salary-root and every module it reaches, without
their own tests (`#EVAL`, `#ASSERT`: `make roots` runs those); on "חישוב"
the browser writes the form's values as a small L4 program that imports
salary-root, and runs it through the L4 evaluator compiled to WebAssembly
(built by toolchain/build-wasm.sh, fetched from its pinned release by
toolchain/fetch-wasm.sh, tools/wasm.py). There is no
second implementation of the rules.

What this module reads off the L4 file at build time, so a renamed field,
allowance or rule changes the form with it: the fields of the `salary month`
record and their types, the `percentage allowance` enum, the `allowance
held` record, the components the salary rule adds up, and the parameter
order of the rules the page calls. What it adds is the Hebrew: a label per
field and the corpus row each field and allowance stands for, from which the
clause citation (§1.1א) and the allowance's own Hebrew name are taken. A
test holds the Hebrew tables to exactly the names the L4 declares.

Where the root answers an amount §1.1 takes for a full position — the
reform's tables give a teacher of Ofek Hadash his combined salary, the
owners' circulars print the 1994 supplement (MMS-555)
— §1.1's rules run on `the month by the law`, with the law's amount in place
of the form's: the page writes that month into every call it makes. Where
the root has no answer it says why (`gap`): where the corpus lacks the
period's table the form's figure stands, and the page says which table is
missing; where the table in force prints no cell for the case (a principal
at a grade his table has not), the month has no salary by the law, and the
page shows no sum and says why (`MONTH_ANSWER`).

§1.1 alone is not a month's pay after the circulars that re-rate its 2008
and 2011 supplements: `SUPERSEDED` says from which month and by which, and
the page marks those lines rather than composing the circulars (MMS-514),
for a component the root does not answer yet. The case's facts, which
§1.1 does not ask about and the other instruments do, are the `teaching
case` of the shared vocabulary (l4/lib/vocabulary.l4): `CASE_FIELDS_HE` and
`CHOICES_HE` are their Hebrew, held by a test to the names the L4 declares.
Among them are the roles the teacher holds (the pedagogical coordinator's,
a mentor's, the junior-division head's): salary-root adds each held role's
allowance to the month, as many as the cap pays (convention
reading.role-allowances-in-the-month), and the page shows each as a line of
the sum (`ROLE_RULES`). Beside §1.1's components the month adds the pay
items salary-root lists in `the items the month adds` — the Ofek 2022
supplement of a teacher of the reform (MMS-555) — and the page shows each as
a line of the sum, with the instrument that governs it (`MONTH_RULES`).
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import rule_graph

esc = html.escape

ROOT_RULE = "salary of a teaching employee"
REPO = Path(__file__).resolve().parent.parent
SALARY_ROOT = REPO / "l4" / "roots" / "salary-root.l4"
SALARY_TESTS = REPO / "l4" / "tests" / "salary-root-tests.l4"
VOCABULARY = REPO / "l4" / "lib" / "vocabulary.l4"
LAW_RULE = "monthly salary"
COMPONENT_RULE = "salary component amount"
FIGURE_RULE = "§1.1's figure for"
PAY_ITEM_OF = "the pay item of"
CASE_OF_MONTH = "the case of the month"
CASE_RECORD = "teaching case"
CASE_EXAMPLE = "a State teacher in a primary school"
ITEM_ENUM = "pay item"
ITEM_NAME_RULE = "the name of the item"
# what the page asks salary-root about each pay item, by what it shows
ITEM_RULES = {
    "answer": "the item's answer in the month",
    "module": "the module that governs the item",
    "title": "the title that governs the item",
    "rule": "the rule that governs the item",
    "modules": "the modules that speak to the item",
    "titles": "the titles that speak to the item",
    "says": "what each says of the item",
    "contradicted": "the item is contradicted in the month",
    "gap": "why the item has no answer in the month",
    "kind": "the §1.1ו allowance the item is",
    "asAllowance": "the item as a percentage allowance in the month",
}
# what the page asks about each item that is a role's allowance (the
# vocabulary's `the items a held role pays`): whether the case holds the
# role, and what the month pays for it (MMS-555)
ROLE_ITEMS = "the items a held role pays"
ROLE_RULES = {
    "held": "the role is held in the month",
    "paid": "the role allowance paid in the month",
}
# the pay items salary-root adds to the month beside §1.1's components, and
# what the page asks of each: what it comes to in the month (MMS-555)
MONTH_ITEMS = "the items the month adds"
MONTH_RULES = {
    "month": "the item in the month",
}
# what the page asks of the month as a whole: whether the law gives it no
# salary — the table in force prints no cell for the case, a principal at a
# grade his table has not, and then the page shows no sum, and says why — and
# which table the corpus lacks for it, where the form's combined salary
# stands in for the cell and the page says so (the invariant fuzz, 19.12.2026)
MONTH_ANSWER = {
    "none": "the law gives the month no salary",
    "why": "why the law gives the month no salary",
    "lacks": "the table the month lacks",
}
# the month §1.1 computes on, with the law's amounts for a full position
MONTH_BY_LAW = "the month by the law"
ALLOWANCE_BY_LAW = "the percentage allowance paid by the law"
# whether an allowance held is paid beside the others (takanon §1.12,
# MMS-777), and whether the agreement of 19.10.2022's shekel minimum sets it
# (§10, MMS-779: the page marks the row when the allowance is that minimum)
ALLOWANCE_BESIDE = "paid beside the allowances held"
ALLOWANCE_MINIMUM = "the shekel minimum of the allowance"
ALLOWANCES_BY_LAW = "the percentage allowances by the law"
ALLOWANCE_RULE = "percentage allowance amount"
MONTH_RECORD = "salary month"
HELD_RECORD = "allowance held"
ALLOWANCE_ENUM = "percentage allowance"
# the file's own worked example, which the "דוגמה מהקוד" button fills in
EXAMPLE = "a full-time teacher in March 2012"
EXAMPLE_ALLOWANCE = "class education at 10%"
POPULATION_ENUM = "postponed population"

# Later circulars, already encoded, re-rate two of §1.1's components; §1.1
# itself was last updated on 2.2.2010 and its own heading says newer
# circulars prevail. From these months the page marks the component as
# §1.1's figure, not the month's (MMS-514), and names what replaced it —
# but only while the root does not answer the component: both are the
# root's now (MMS-525, MMS-555), so neither is marked.
SUPERSEDED = {
    "2008 supplement": ("2008-12-01", [("תשס\"ט/3", "circulars/2008-09_tashsat_03.html"),
                                       ("תש\"ע/2", "circulars/2009-10_tasha_02.html")]),
    "2011 supplement": ("2013-04-01", [("תשע\"ג/6", "circulars/2012-13_tashag_06.html"),
                                       ("תשע\"ג/9", "circulars/2012-13_tashag_09.html")]),
}

P = "chp_1א___sec_1_1__hc_2"
F1, F2, F3 = P + "__para_f__subpara_1", P + "__para_f__subpara_2", P + "__para_f__subpara_3"

# The record's fields: the Hebrew a reader is asked, and the rows of §1.1
# that need the value (whose citations the form shows).
FIELDS_HE: dict[str, tuple[str, list[str]]] = {
    "month": ("חודש השכר", [P + "__para_b", P + "__para_c", P + "__para_d"]),
    "full-position combined salary": ("השכר המשולב למשרה מלאה (₪)", [P + "__para_a"]),
    "position fraction of the month": ("חלקיות המשרה (1 = משרה מלאה)", [P + "__para_a"]),
    "is a principal": ("מנהל/ת", [P + "__para_e/p2"]),
    "in a population whose 5% step was postponed":
        ("מאוכלוסייה שיישום שלב ה־5% של תוספת 2008 נדחה לה", [P + "__para_c__hc_1/p2"]),
    "1994 supplement per full position": ('תוספת "הסכם הוראה 94" למשרה מלאה (₪)', [P + "__para_e"]),
}
FIELD_HINTS = {
    "full-position combined salary": "לפי טבלת השכר, הוותק והדרגה (סעיף 1.29). למורה באופק חדש הדין לוקח אותו מטבלאות השכר של הרפורמה, ומה שמוזן כאן חל רק היכן שאין להן תשובה; לכל מורה אחר הסכום מוזן כאן.",
    "position fraction of the month": "למשל 0.5 לחצי משרה, 1.2 למשרה ועוד חמישית.",
    "is a principal": "משנה את תוספת 1994 רק בחודשים שלפני 1.9.2001.",
    "1994 supplement per full position": "הסכום מתעדכן עם תוספות היוקר (§1.1ה). לעובד של בעלות הדין לוקח אותו מחוזרי הבעלויות שמדפיסים אותו, ולמורה באופק חדש הוא 0; מה שמוזן כאן חל רק היכן שלדין אין תשובה.",
    "month": "יום כלשהו בחודש. החודש קובע אילו שיעורים של תוספות 3%, 2008 ו־2011 חלים.",
}

# Each allowance of the enum: the row of §1.1ו that lists it.
ALLOWANCE_ROWS: dict[str, str] = {
    "class education": F1 + "/p2",
    "subject, laboratory, grade-level and social coordination": F1 + "/p3",
    "split position": F1 + "/p4",
    "boarding-school supervision": F1 + "/p5",
    "security officer": F1 + "/p6",
    "training": F1 + "/p7",
    "seminar coordination and guidance": F1 + "/p8",
    "technical coordination in vocational centres": F1 + "/p9",
    "management": F1 + "/p10",
    "counselling": F1 + "/p11",
    "matriculation preparation": F1 + "/p12",
    "further training": F2 + "/p2",
    "subject and qualifications": F2 + "/p3",
    "special education": F2 + "/p4",
    "seminars": F2 + "/p5",
    "MA or PhD degree": F2 + "/p6",
    "supervision and guidance": F3 + "/p2",
    "out-of-school activity with pupils": F3 + "/p3",
    "incentives": F3 + "__cls_e__pnt_1",
    "jubilee grant": F3 + "__cls_e__pnt_2",
    "framework agreement": F3 + "__cls_f",
}

# The facts of the case §1.1 does not ask about: the Hebrew a reader is
# asked. The month's own facts (the month, the 5% step's population, the
# combined salary, תוספת 2001 and תוספת 2008 of today) come from §1.1's month, as
# salary-root's `the case of the month` says, and are not asked twice.
CASE_FIELDS_HE: dict[str, str] = {
    "employer": "המעסיק",
    "in post-primary education": "מועסק/ת בחינוך העל־יסודי",
    "in the upper division": "מועסק/ת בחטיבה העליונה",
    "represented by the secondary teachers' organisation": "מיוצג/ת בידי ארגון המורים בבתי הספר העל־יסודיים",
    "combined salary in December 2007": "השכר המשולב בדצמבר 2007 למשרה מלאה (₪)",
    "supplement 2001 in December 2007": "תוספת 2001 בדצמבר 2007 למשרה מלאה (₪)",
    "the kind of school": "סוג בית הספר",
    "holds the pedagogical coordinator's role": "רכז/ת פדגוגי/ת (תכנון לימודים)",
    "the interns the teacher mentors": "מספר המתמחים שהמורה חונך/ת (0 אם אין)",
    "heads the junior division": "מנהל/ת חטיבה צעירה",
    "coordinates a grade": "ממונה (רכז/ת) שכבה",
    "is a deputy": "סגן/ית מנהל/ת, בגמול סגנות",
    "heads a kindergarten": "מנהל/ת גן, בגמול ניהול גן",
    "the classes in each grade": "מספר הכיתות בכל שכבה, בחטיבה שבראשה, או בשכבה שאותה מרכזים",
    "the roles the teacher holds": "מספר התפקידים שבעדם משולם גמול תפקיד (0 אם אין)",
    "a further role approved by the district manager": "מנהל/ת המחוז אישר/ה גמול תפקיד מעבר לשני",
    "paid by the Ofek Hadash tables": "מועסק/ת ברפורמת אופק חדש, לפי טבלאות השכר שלה",
    "the post in the reform": "התפקיד בטבלאות אופק חדש",
    "the education": "ההשכלה (או הדרגה, למורה שאינו אקדמאי)",
    "the seniority the tables count": "הוותק בטבלאות אופק חדש (מורה חדש: 1)",
    "the grade in the tables": "הדרגה בטבלאות אופק חדש",
    "the school's complexity level": "רמת המורכבות של בית הספר (למנהל/ת או לסגן/ית ראשון/ה)",
}
CASE_HINTS = {
    "combined salary in December 2007": "חלק מההסכמים מחשבים את תוספת 2008 על השכר בערכו בדצמבר 2007. מוזן למשרה מלאה, והחישוב לוקח אותו לפי חלקיות המשרה של החודש.",
    "the kind of school": "חוזרי הבעלויות פונים לבתי ספר מסוגים אלה בלבד.",
    "holds the pedagogical coordinator's role": "גמול התפקיד נוסף לשכר החודש, בשיעור שהדין נותן.",
    "the interns the teacher mentors": "חונך/ת מתמחה אחד לפחות: גמול החונך נוסף לשכר החודש, בשיעור שהדין נותן.",
    "heads the junior division": "גמול התפקיד נוסף לשכר החודש, בסכום שהדין נותן.",
    "coordinates a grade": "גמול הריכוז שברשימת התוספות האחוזיות לא יפחת מ־1,100 ₪ מ־1.9.2023, למורה ברפורמה (הסכם 19.10.2022, סעיף 10.2). מספר הכיתות בשכבה הוא השדה הבא.",
    "is a deputy": "גמול הניהול שברשימת התוספות האחוזיות לא יפחת מ־1,100 ₪ מ־1.9.2023, למורה ברפורמה (הסכם 19.10.2022, סעיף 10.4).",
    "heads a kindergarten": "גמול הניהול שברשימת התוספות האחוזיות לא יפחת מ־1,500 ₪ מ־1.9.2023, למורה ברפורמה (הסכם 19.10.2022, סעיף 10.5).",
    "the roles the teacher holds": "כולל התפקידים שסומנו כאן ואלה שגמולם מוזן ברשימת התוספות האחוזיות (כמו חינוך כיתה). הדין מונה לפחות את התפקידים שסומנו, ומשלם לכל היותר שניים, או שלושה באישור מנהל המחוז.",
    "paid by the Ofek Hadash tables": "אם כן, השכר המשולב הוא התא בטבלה שבתוקף בחודש, לפי השדות שלהלן.",
    "the seniority the tables count": "הסכם ההשלמה מיום 29.2.2012 (סעיף 23(א)) מונה מורה חדש בוותק 1. בטבלאות 1.12.2008, שמודפסות מ־0, הוא נקרא בשורה שמתחתיו.",
    "the grade in the tables": "1 עד 9, או דרגת ביניים (4.5). למנהל/ת ולסגן/ית: א 1, א+ 1.5, ב 2, ב+ 2.5, ג 3, ג+ 3.5, ד 4.",
}
# The least a number field may be, where the case the other fields describe
# reads it: a teacher on the reform's teachers' tables is counted from
# seniority 1 (convention thresholds.seniority-row, put to the lawyer as
# MMS-486), and below 1 the tables have no row. The form refused nothing
# there, and at seniority 0 the month fell back to the combined salary as
# typed and added the Ofek 2022 supplement alone, so grade 1 came out above
# grade 2 (MMS-799's calculator reversal). A principal or a first deputy is
# placed by the school's complexity level, not by seniority.
CASE_MINIMA = {
    "the seniority the tables count": {
        "min": 1,
        "when": {"paid by the Ofek Hadash tables": True, "the post in the reform": "a teacher in the tables"},
        "why": "בטבלאות המורים של אופק חדש מורה חדש נמנה בוותק 1, ובוותק נמוך מזה אין בהן שורה "
               "(המוסכמה thresholds.seniority-row).",
    },
}
# each choice of an enum field, in Hebrew
CHOICES_HE: dict[str, dict[str, str]] = {
    "the teacher's employer": {
        "employed by the State": "המדינה",
        "employed by a local authority": "רשות מקומית",
        "employed by another owning body": "בעלות אחרת (רשת, תאגיד)",
    },
    "the post in the reform's tables": {
        "a teacher in the tables": "מורה",
        "a principal in the tables": "מנהל/ת בית ספר",
        "an adjacent junior-high principal in the tables": "מנהל/ת חטיבת ביניים צמודה",
        "a first deputy in the tables": "סגן/ית ראשון/ה",
    },
    "the education the tables ask": {
        "with a first degree": "תואר ראשון",
        "with a second degree": "תואר שני",
        "with a doctorate": "תואר שלישי",
        "non-academic of senior rank": "לא אקדמאי/ת, בדרגת בכיר",
        "non-academic of certified rank": "לא אקדמאי/ת, בדרגת מוסמך",
        "non-academic and uncertified": "לא אקדמאי/ת, בלתי מוסמך",
    },
    "the kind of school in the case": {
        "a recognised unofficial special-education school": "בית ספר לחינוך מיוחד, מוכר שאינו רשמי",
        "a Ma'ayan HaChinuch HaTorani or Chinuch Atzmai primary school": "בית ספר יסודי של מעיין החינוך התורני או של החינוך העצמאי",
        "a recognised unofficial special-education kindergarten": "גן לחינוך מיוחד, מוכר שאינו רשמי",
        "an official junior high of a six-year school": "חטיבת ביניים רשמית בבית ספר שש־שנתי",
        "another school": "בית ספר אחר",
    },
}

FIELD_LINE = re.compile(r"^\s+`([^`]+)`\s+IS\s+AN?\s+(.+?)\s*(?:@desc\s+(.*))?$")
CTOR_LINE = re.compile(r"^\s+`([^`]+)`\s*$|^\s+([A-Za-z][\w ]*?)\s*$")
SEE = re.compile(r"\s*\(ראה[^)]*\)\s*")


def _block(lines: list[str], head: re.Pattern) -> tuple[int, list[str]]:
    """The indented lines under the first line matching `head`."""
    for i, line in enumerate(lines):
        if head.match(line):
            out = []
            for l in lines[i + 1:]:
                if l.strip() and not l[:1].isspace():
                    break
                if l.strip():
                    out.append(l)
            return i, out
    raise KeyError(head.pattern)


def record_fields(lines: list[str], name: str) -> list[dict]:
    """`DECLARE <name> HAS` → [{name, type, desc}]."""
    _, body = _block(lines, re.compile(rf"^DECLARE\s+`{re.escape(name)}`\s+HAS\b"))
    out = []
    for l in body:
        m = FIELD_LINE.match(l)
        if m:
            t, _, default = m.group(2).strip().partition(" TYPICALLY ")
            out.append({"name": m.group(1), "type": t.strip().strip("`"), "desc": (m.group(3) or "").strip(),
                        "default": default.strip().strip("`") or None})
    return out


def enum_ctors(lines: list[str], name: str) -> tuple[list[str], list[str]]:
    """`DECLARE <name> IS ONE OF` → (constructors, the akn keys of its @ref
    lines, all of them in their order: a declaration may carry several)."""
    i, body = _block(lines, re.compile(rf"^DECLARE\s+`{re.escape(name)}`\s+IS\s+ONE\s+OF\b"))
    ref_lines: list[str] = []
    for l in reversed(lines[:i]):
        if not l.startswith("@"):
            break
        if l.startswith("@ref"):
            ref_lines.insert(0, l)
    refs = list(dict.fromkeys(r for l in ref_lines for r in rule_graph.REF.findall(l)))
    out = []
    for l in body:
        m = CTOR_LINE.match(l)
        if m:
            out.append(m.group(1) or m.group(2))
    return out, refs


def params(lines: list[str], rule: str) -> list[dict]:
    """The GIVEN parameters of `rule`, in order, and checks that the rule is
    applied prefix (`f a b`), the only shape the page writes a call in."""
    for i, l in enumerate(lines):
        m = re.match(rf"^DECIDE\s+`{re.escape(rule)}`(.*?)\s+(?:IS|IF)\b", l)
        if not m:
            continue
        given: list[dict] = []
        j = i
        while j > 0 and lines[j - 1].strip() and not lines[j].startswith("GIVEN"):
            j -= 1
        for g in (lines[j:i] if lines[j].startswith("GIVEN") else []):
            g = re.sub(r"@desc.*$", "", g).strip()
            g = re.sub(r"^GIVEN\s+", "", g)
            if g.startswith("GIVETH") or not g:
                continue
            for part in g.split(","):
                pm = re.match(r"^\s*(`[^`]+`|\w+)\s+IS\s+(?:AN?\s+)?(.+?)\s*$", part)
                if pm:
                    given.append({"name": pm.group(1).strip("`"), "type": pm.group(2).replace("`", "")})
        head = [t.strip("`") for t in re.findall(r"`[^`]+`|\S+", m.group(1))]
        assert head == [p["name"] for p in given], f"{rule}: not a prefix rule over its GIVENs ({head})"
        return given
    raise KeyError(rule)


def literal(v: str):
    """An L4 literal of the example, as the form holds it."""
    v = v.strip()
    m = re.fullmatch(r"DATE_FROM_DMY\s+(\d+)\s+(\d+)\s+(\d+)", v)
    if m:
        d, mo, y = map(int, m.groups())
        return f"{y:04d}-{mo:02d}-{d:02d}"
    if v in ("TRUE", "FALSE"):
        return v == "TRUE"
    if v.startswith("`") and v.endswith("`"):
        return v.strip("`")
    assert re.fullmatch(r"\d+(\.\d+)?%?", v), v
    return v


def example(lines: list[str], name: str) -> dict:
    """`<name>` MEANS `record` WITH  field IS value … → {field: value}."""
    _, body = _block(lines, re.compile(rf"^`{re.escape(name)}`\s+MEANS\b"))
    out = {}
    for l in body:
        m = re.match(r"^\s+`([^`]+)`\s+IS\s+(.+?)\s*$", l)
        if m:
            out[m.group(1)] = literal(m.group(2))
    return out


def cases(lines: list[str], rule: str) -> list[tuple[str, str]]:
    """`DECIDE <rule> … IS CONSIDER …` → [(constructor, what its WHEN gives)]."""
    _, body = _block(lines, re.compile(rf"^DECIDE\s+`{re.escape(rule)}`"))
    return re.findall(r"^\s+WHEN\s+`([^`]+)`\s+THEN\s+(.+?)\s*$", "\n".join(body), re.M)


def law(components: list[dict]) -> dict:
    """What the page asks salary-root, read off it, the vocabulary and the
    tests beside it: the case's fields, which of §1.1's components the root
    answers and by which pay item, the root's other items, and the example
    case."""
    root = SALARY_ROOT.read_text(encoding="utf-8").splitlines()
    vocab = VOCABULARY.read_text(encoding="utf-8").splitlines()
    # §1.1's rule for each component, and the pay item the root answers it by
    figure = {re.sub(r"\s+m$", "", v).strip("`"): k for k, v in cases(root, FIGURE_RULE)}
    item_of = {k: re.fullmatch(r"JUST\s+`([^`]+)`", v).group(1) for k, v in cases(root, PAY_ITEM_OF)}
    for c in components:
        c["ctor"] = figure.get(c["name"])
        c["item"] = item_of.get(c["ctor"])
    assert {c["ctor"] for c in components} - {None} == set(figure.values()), "§1.1's figure for: not §1.1's components"
    # the case: every field of `teaching case` but those the month supplies
    _, body = _block(root, re.compile(rf"^DECIDE\s+`{re.escape(CASE_OF_MONTH)}`"))
    set_by = dict(re.findall(r"^\s+`([^`]+)`\s+IS\s+(.+?)\s*$", "\n".join(body), re.M))
    fields = record_fields(vocab, CASE_RECORD)
    assert set(set_by) == {f["name"] for f in fields}, "the case of the month does not set every field"
    from_month = [f["name"] for f in fields if not set_by[f["name"]].startswith("c's ")]
    # a field with a TYPICALLY default is not asked: the form leaves it out of
    # the case and the default holds (`the instruments asked`: the law's
    # answer, every collection weighed)
    asked = [f for f in fields if f["name"] not in from_month and not f["default"]]
    assert set(CASE_FIELDS_HE) == {f["name"] for f in asked}, "CASE_FIELDS_HE does not match the L4 record"
    assert set(CASE_MINIMA) <= {f["name"] for f in asked}, "CASE_MINIMA names a field the form does not ask"
    for f in asked:
        f.update(label=CASE_FIELDS_HE[f["name"]], hint=CASE_HINTS.get(f["name"], ""))
        if f["name"] in CASE_MINIMA:
            f.update(CASE_MINIMA[f["name"]])
            assert set(f["when"]) <= {g["name"] for g in asked}, "CASE_MINIMA's condition names a field the form does not ask"
        if f["type"] not in ("NUMBER", "BOOLEAN", "DATE"):
            ctors, _ = enum_ctors(vocab, f["type"])
            assert set(CHOICES_HE[f["type"]]) == set(ctors), f"CHOICES_HE does not match {f['type']}"
            f["choices"] = [{"name": k, "label": CHOICES_HE[f["type"]][k]} for k in ctors]
    items, _ = enum_ctors(vocab, ITEM_ENUM)
    names = {k: v.strip('"') for k, v in cases(vocab, ITEM_NAME_RULE)}
    assert set(names) == set(items), "the name of the item does not name every item"
    _, role_body = _block(vocab, re.compile(rf"^`{re.escape(ROLE_ITEMS)}`\s+MEANS\b"))
    roles = re.findall(r"`([^`]+)`", "\n".join(role_body))
    assert roles and set(roles) <= set(items), "the items a held role pays are not pay items"
    _, month_body = _block(root, re.compile(rf"^`{re.escape(MONTH_ITEMS)}`\s+MEANS\b"))
    month_items = re.findall(r"`([^`]+)`", "\n".join(month_body))
    assert set(month_items) <= set(items), "the items the month adds are not pay items"
    tests = SALARY_TESTS.read_text(encoding="utf-8").splitlines()
    ex = example(tests, CASE_EXAMPLE)
    return {
        "module": SALARY_ROOT.name.removesuffix(".l4"),
        "rule": LAW_RULE, "component": COMPONENT_RULE, "figure": FIGURE_RULE,
        "caseRecord": CASE_RECORD, "caseOfMonth": CASE_OF_MONTH,
        "fields": asked,
        "fromMonth": [{"name": f["name"], "type": f["type"]} for f in fields if f["name"] in from_month],
        "items": [{"name": i, "label": names[i], "component": next((c["name"] for c in components if c["item"] == i), None)}
                  for i in items],
        "itemRules": ITEM_RULES,
        "roleItems": roles, "roleRules": ROLE_RULES,
        "monthItems": month_items, "monthRules": MONTH_RULES, "monthAnswer": MONTH_ANSWER,
        "monthByLaw": MONTH_BY_LAW, "allowanceRule": ALLOWANCE_BY_LAW, "allowancesRule": ALLOWANCES_BY_LAW,
        "allowanceBeside": ALLOWANCE_BESIDE, "allowanceMinimum": ALLOWANCE_MINIMUM,
        "example": {k: v for k, v in ex.items() if k not in from_month},
    }


def spec(section, l4: Path, cites: dict[str, str], href=lambda key: "") -> dict:
    """Everything the page needs to know about §1.1's L4, read off the file.
    `href(key)` is the link to a row on the section's own page."""
    text = l4.read_text(encoding="utf-8")
    lines = text.splitlines()
    rows = {}
    for r in section.rows:
        rows.setdefault(r.key, r)
        for a in r.aliases:
            rows.setdefault(a, r)
    label = rule_graph.clause_labeller(section, cites)
    decls = rule_graph.declarations(l4)

    def cite(keys: list[str]) -> str:
        return " · ".join(dict.fromkeys(cites[k] for k in keys))

    # a citation a reader can use: the clause's own words ("תוספת 3%") with
    # its number and a link to it, never the number alone, which says
    # nothing to someone who has not got the takanon open beside them
    def refs(keys: list[str]) -> list[dict]:
        out, seen = [], set()
        for k in keys:
            words, num = label("", [k])
            num = num or cites[k]
            if num in seen:
                continue
            seen.add(num)
            out.append({"words": words, "num": num, "href": href(k)})
        return out

    fields = record_fields(lines, MONTH_RECORD)
    assert set(FIELDS_HE) == {f["name"] for f in fields}, "FIELDS_HE does not match the L4 record"
    for f in fields:
        he, keys = FIELDS_HE[f["name"]]
        f.update(label=he, cite=cite(keys), refs=refs(keys), hint=FIELD_HINTS.get(f["name"], ""))
    pops, pop_refs = enum_ctors(lines, POPULATION_ENUM)
    pop_rows = [k for k in pop_refs if "subpara" in k]
    assert len(pop_rows) == len(pops), "the populations' rows do not match the enum"

    kinds, _ = enum_ctors(lines, ALLOWANCE_ENUM)
    assert set(ALLOWANCE_ROWS) == set(kinds), "ALLOWANCE_ROWS does not match the L4 enum"
    held = record_fields(lines, HELD_RECORD)
    kind_field = next(f["name"] for f in held if f["type"] == ALLOWANCE_ENUM)
    rate_field = next(f["name"] for f in held if f["type"] == "NUMBER")

    def allowance_label(k: str) -> str:
        t = " ".join(rows[ALLOWANCE_ROWS[k]].text.split())
        return rule_graph.HEAD_SPLIT.split(SEE.sub(" ", t).strip(), maxsplit=1)[0].strip()

    # the components: what the salary rule adds up, in its own order; a
    # component with no @ref of its own is cited by the nearest rule it
    # calls that has one (`3% supplement` by `3% supplement rate`)
    def nearest_refs(n: str) -> list[str]:
        seen, todo = set(), [n]
        while todo:
            x = todo.pop(0)
            if x in seen or x not in decls:
                continue
            seen.add(x)
            if decls[x]["refs"]:
                return decls[x]["refs"]
            _, edges, _ = rule_graph.walk(decls, x)
            todo += [b for a, b in edges if a == x and not b.startswith("in:")]
        return []

    _, edges, _ = rule_graph.walk(decls, ROOT_RULE)
    components = []
    for a, b in edges:
        if a == ROOT_RULE and not b.startswith("in:"):
            words, c = label(b, nearest_refs(b))
            near = nearest_refs(b)
            components.append({"name": b, "label": words, "cite": c, "params": params(lines, b),
                               "href": href(near[0]) if near else ""})
    root_words, root_cite = label(ROOT_RULE, decls[ROOT_RULE]["refs"])
    ex = example(lines, EXAMPLE)
    assert set(ex) == {f["name"] for f in fields}, "the worked example does not fill the record"
    ex_held = example(lines, EXAMPLE_ALLOWANCE)
    ex_rate = ex_held[rate_field]
    pct = ex_rate[:-1] if ex_rate.endswith("%") else str(round(float(ex_rate) * 100, 10)).removesuffix(".0")
    return {
        "file": l4.name,
        "imports": import_closure(l4),
        "lines": len(lines),
        "record": MONTH_RECORD,
        "fields": fields,
        "populations": [" ".join(rows[k].text.split()) for k in pop_rows],
        "allowance": {
            "record": HELD_RECORD, "kindField": kind_field, "rateField": rate_field,
            "rule": ALLOWANCE_RULE, "params": params(lines, ALLOWANCE_RULE),
            "kinds": [{"name": k, "label": allowance_label(k), "cite": cites[ALLOWANCE_ROWS[k]],
                       "href": href(ALLOWANCE_ROWS[k])} for k in kinds],
        },
        "root": {"name": ROOT_RULE, "label": root_words, "cite": root_cite,
                 "params": params(lines, ROOT_RULE),
                 "href": href(decls[ROOT_RULE]["refs"][0]) if decls[ROOT_RULE]["refs"] else ""},
        "components": components,
        "law": (lw := law(components)),
        # a component the root answers is the law's, not §1.1's: no mark
        "superseded": {k: {"from": f, "by": [{"label": l, "href": h} for l, h in by]}
                       for k, (f, by) in SUPERSEDED.items()
                       if not next(c for c in components if c["name"] == k)["item"]},
        "example": {"fields": ex, "case": lw["example"],
                    "allowances": [{"kind": ex_held[kind_field], "percent": pct}]},
    }


MODULES = Path(__file__).resolve().parent.parent / "l4" / "modules"


def module_file(name: str, beside: Path) -> Path | None:
    """The file an `IMPORT name` reaches: the module directory every run
    puts on the library path (MMS-524), else the importing file's own
    directory; None for a library built into the evaluator (`prelude`)."""
    for f in (MODULES / f"{name.strip('`')}.l4", beside / f"{name.strip('`')}.l4"):
        if f.exists():
            return f
    return None


def import_closure(l4: Path) -> list[str]:
    """Every module §1.1 reaches, its own imports first and theirs after:
    a module a shared vocabulary moved into another file (`parties`,
    MMS-532) is still shipped, which a list of §1.1's own imports missed."""
    order, queue = [], re.findall(r"^IMPORT\s+(\S+)", l4.read_text(encoding="utf-8"), re.M)
    while queue:
        name = queue.pop(0).strip("`")
        if name in order:
            continue
        order.append(name)
        f = module_file(name, l4.parent)
        if f is not None:
            queue += re.findall(r"^IMPORT\s+(\S+)", f.read_text(encoding="utf-8"), re.M)
    return order


DIRECTIVE = re.compile(r"^#[A-Z]+\b")
# a line that starts a new declaration, not one that continues a directive
DECL_START = re.compile(r"^\s*(GIVEN|GIVETH|DECIDE|DECLARE|IMPORT|MEANS|ASSUME|@|§|--)")


def without_tests(text: str) -> str:
    """A module as the page ships it: its own tests (`#EVAL`, `#ASSERT`,
    and the lines that continue one) left out, each kept as an empty line
    so that every other line keeps its number. The page does not run them;
    `make l4` and `make roots` do. Measured on the root (MMS-525, in Node):
    112 s to a first answer with them, 44 s without."""
    out, inside = [], False
    for line in text.split("\n"):
        if DIRECTIVE.match(line):
            inside = True
            out.append("")
        elif inside and not line.strip():
            # a blank line inside a test does not end it: an indented line
            # after it still continues the test (MMS-795)
            out.append("")
        elif inside and line[:1].isspace() and not DECL_START.match(line):
            out.append("")
        else:
            inside = False
            out.append(line)
    return "\n".join(out)


def ship(s: dict, assets: Path) -> dict:
    """Write the L4 the page runs — salary-root and every module it reaches
    (`prelude` is built into the evaluator), without their tests — to
    assets/calc/modules.json, each under the name it is imported by, and
    say in the spec where it is."""
    d = assets / "calc"
    d.mkdir(parents=True, exist_ok=True)
    files = {s["law"]["module"]: without_tests(SALARY_ROOT.read_text(encoding="utf-8"))}
    for name in import_closure(SALARY_ROOT):
        f = module_file(name, SALARY_ROOT.parent)
        if f is not None:
            files[name] = without_tests(f.read_text(encoding="utf-8"))
    (d / "modules.json").write_text(json.dumps(files, ensure_ascii=False), encoding="utf-8")
    return {**s, "modules": "calc/modules.json", "imports": list(files)}


HEB = re.compile(r"([\u05d0-\u05ea])")


def cite_text(cite: str) -> str:
    """A citation as plain text that keeps its order inside Hebrew: each
    one isolated left to right (LRI…PDI), and a left-to-right mark after
    each Hebrew letter, so "§1.1ה ¶2" does not reorder to "§1.12¶ ה"."""
    return " · ".join("\u2066" + HEB.sub("\\1\u200e", c) + "\u2069" for c in cite.split(" · "))


def refs_html(refs: list[dict]) -> str:
    """"בתקנון: תוספת 3% §1.1ב · תוספת 2008 §1.1ג": each clause by its own
    words and its number, linked to it on the section's page."""
    items = []
    for r in refs:
        inner = (f'{esc(r["words"])} ' if r["words"] else "") + f'<bdi dir="ltr">{esc(r["num"])}</bdi>'
        items.append(f'<a href="{esc(r["href"])}">{inner}</a>' if r["href"] else inner)
    return '<span class="cite">בתקנון: ' + " · ".join(items) + "</span>"


def form_html(s: dict) -> str:
    """The form, server-rendered: one control per field of the record, in
    the record's order, and the list of allowances."""
    out = []
    for f in s["fields"]:
        fid = "f-" + re.sub(r"\W+", "-", f["name"]).strip("-")
        name = esc(f["name"])
        meta = refs_html(f["refs"]) + f'<code class="l4n" dir="ltr">{name}</code>'
        hint = f'<span class="hint">{esc(f["hint"])}</span>' if f["hint"] else ""
        if f["name"] == "in a population whose 5% step was postponed":
            hint += ('<details class="pops"><summary>ארבע האוכלוסיות</summary><ol>'
                     + "".join(f'<li lang="he">{esc(p)}</li>' for p in s["populations"]) + "</ol></details>")
        if f["type"] == "BOOLEAN":
            out.append(f'<div class="fld chk"><label><input type="checkbox" id="{fid}" data-field="{name}"> '
                       f'{esc(f["label"])}</label>{meta}{hint}</div>')
            continue
        attrs = ('type="date" required' if f["type"] == "DATE" else
                 'type="text" inputmode="decimal" dir="ltr" required autocomplete="off"')
        out.append(f'<div class="fld"><label for="{fid}">{esc(f["label"])}</label>{meta}'
                   f'<input id="{fid}" {attrs} data-field="{name}">{hint}</div>')
    out.append(case_html(s))
    a = s["allowance"]
    opts = "".join(f'<option value="{esc(k["name"])}">{esc(k["label"])}</option>' for k in a["kinds"])
    pct = next(c for c in s["components"] if c["name"] == "percentage allowances")
    out.append(
        '<fieldset class="allow"><legend>תוספות אחוזיות</legend>'
        + refs_html([{"words": pct["label"], "num": pct["cite"], "href": pct["href"]}]) +
        f'<code class="l4n" dir="ltr">{esc(a["record"])}</code>'
        '<p class="hint">כל תוספת שהעובד מחזיק בחודש, ושיעורה — שנקבע בסעיף של התוספת עצמה ואינו מקודד כאן.</p>'
        '<ol class="allow-list"></ol>'
        f'<template id="allow-row"><li class="arow"><select aria-label="התוספת">{opts}</select>'
        '<span class="rate"><input type="text" inputmode="decimal" dir="ltr" aria-label="שיעור באחוזים" '
        'placeholder="10" autocomplete="off"><span>%</span></span>'
        '<button type="button" class="del" aria-label="הסרת התוספת">×</button></li></template>'
        '<button type="button" class="add">+ הוספת תוספת</button></fieldset>')
    return "".join(out)


def case_html(s: dict) -> str:
    """The facts of the case §1.1 does not ask about and the other
    instruments do: one control per field of `teaching case` the month does
    not supply, in the record's order."""
    lw = s["law"]
    out = []
    for f in lw["fields"]:
        fid = "c-" + re.sub(r"\W+", "-", f["name"]).strip("-")
        name = esc(f["name"])
        meta = f'<code class="l4n" dir="ltr">{name}</code>'
        hint = f'<span class="hint">{esc(f["hint"])}</span>' if f["hint"] else ""
        if f["type"] == "BOOLEAN":
            out.append(f'<div class="fld chk"><label><input type="checkbox" id="{fid}" data-case="{name}"> '
                       f'{esc(f["label"])}</label>{meta}{hint}</div>')
        elif f.get("choices"):
            # the example's choice is the default: a select shows its first
            # option otherwise, which is no more likely than the others
            ex = lw["example"].get(f["name"])
            opts = "".join(f'<option value="{esc(c["name"])}"{" selected" if c["name"] == ex else ""}>'
                           f'{esc(c["label"])}</option>' for c in f["choices"])
            out.append(f'<div class="fld"><label for="{fid}">{esc(f["label"])}</label>{meta}'
                       f'<select id="{fid}" data-case="{name}">{opts}</select>{hint}</div>')
        else:
            out.append(f'<div class="fld"><label for="{fid}">{esc(f["label"])}</label>{meta}'
                       f'<input id="{fid}" type="text" inputmode="decimal" dir="ltr" required autocomplete="off" '
                       f'data-case="{name}">{hint}</div>')
    return ('<fieldset class="case"><legend>עובדות שהדין שואל עליהן</legend>'
            f'<code class="l4n" dir="ltr">{esc(lw["caseRecord"])}</code>'
            '<p class="hint">התקנון אינו שואל עליהן. ההסכמים והחוזרים ששורש הדין שואל — כן: '
            'מי המעסיק, באיזה חינוך ובאיזו חטיבה, ומה התפקידים.</p>'
            + "".join(out) + '</fieldset>')


def body(s: dict, section_link: str, findings: list[dict], findings_href: str,
         code_href: str = "") -> str:
    data = json.dumps(s, ensure_ascii=False).replace("</", "<\\/")
    fl = "".join(
        f'<li><a href="{findings_href}#{esc(f["id"])}"><bdi dir="ltr">{esc(f["id"])}</bdi></a> — '
        f'{esc(f["title"])}{" <em>(טרם נבדק בידי עורך הדין)</em>" if f.get("review") == "unreviewed" else ""}</li>'
        for f in findings)
    return (
        '<h1>מחשבון שכר</h1>'
        '<p class="lede">השכר החודשי של עובד הוראה לפי הדין: לכל רכיב, מה שהדין נותן אחרי שנשקל כל מסמך '
        'שמדבר עליו — התקנון, ההסכמים הקיבוציים והחוזרים — לפי סדר העדיפות ביניהם. '
        f'הרכיבים הם אלה שמונה {section_link}: השכר המשולב, תוספת 3%, תוספת 2008, תוספת 2011, '
        'תוספת "הסכם הוראה 94" והתוספות האחוזיות שמזינים; לצדם תוספת אופק 2022 של מורה באופק חדש '
        '(הסכם השכר מיום 19.10.2022, סעיף 5), ועליהם גמולי התפקידים שהמורה ממלא ששורש הדין '
        'עונה עליהם (רכז פדגוגי, חונך, מנהל חטיבה צעירה). '
        'לא נכללים כאן תשלומים שנתיים ורכיבים שנקבעים בסעיפים אחרים (הבראה, ביגוד, נסיעות, טלפון ועוד).</p>'
        '<ul class="calc-notes">'
        '<li><strong>התשובה היא של הדין; המסמכים הם הנימוק.</strong> לכל רכיב מוצג הסכום שהדין נותן. '
        'מתחתיו, בלחיצה, המסמך שגובר ולפי איזה כלל, ומה אומר כל מסמך אחר שמדבר על הרכיב.</li>'
        '<li><strong>רכיב ששורש הדין עוד אינו עונה עליו מסומן.</strong> הסכום שלו הוא של סעיף 1.1 בלבד, '
        'בלי מה שמסמכים מאוחרים אומרים עליו.</li>'
        '<li><strong>התוספות האחוזיות לפי הדין.</strong> גמול חינוך כיתה וגמול מקצוע והכשרות אינם משולמים יחד, '
        'ולמי שמחזיק בשניהם משולם גמול חינוך כיתה; גם לצד גמול ניהול אין משולם גמול מקצוע והכשרות (סעיף 1.12). למורה באופק חדש, מיום 1.9.2023, '
        'גמול חינוך כיתה אינו פוחת מ־1,000 ₪ (הסכם השכר מיום 19.10.2022, סעיף 10).</li>'
        '<li><strong>השכר המשולב של מורה באופק חדש נלקח מטבלאות השכר של הרפורמה</strong>, לפי התפקיד, ההשכלה, הוותק והדרגה. '
        'היכן שהקורפוס אינו מחזיק את הטבלה, ולכל מורה אחר, הוא מוזן ביד, והעמוד אומר למה. '
        'כך גם תוספת "הסכם הוראה 94" ושיעור כל תוספת אחוזית: הטקסט קובע אותם במקום אחר, והמחשבון אינו ממציא אותם.</li>'
        '<li><strong>החישוב הוא הקוד של האתר.</strong> הדפדפן מריץ את קוד ה־L4 של האתר — שורש הדין וכל המסמכים שהוא מייבא — '
        'במעריך של L4 עצמו שהודר ל־WebAssembly: אין כאן מימוש שני של הכללים. '
        'הטעינה הראשונה אורכת כמה דקות; מתחת לתוצאה מוצגות עקבות החישוב כפי ש־L4 מדפיס אותן.'
        + (f' הקוד שהמחשבון שואל, והבדיקות שלו: <a href="{code_href}">שורש השכר</a>.' if code_href else '')
        + '</li>'
        f'<li><strong>הקריאות הן ממצאים שטרם נבדקו.</strong> היכן שהטקסט אינו מכריע, הקוד מאמץ קריאה, '
        f'ועורך הדין טרם בדק אותה:<ul class="calc-findings">{fl}</ul></li>'
        '</ul>'
        '<form class="calc" novalidate>'
        f'<div class="calc-form">{form_html(s)}</div>'
        '<div class="calc-go"><button type="submit" class="go" disabled>חישוב</button>'
        '<button type="button" class="example">דוגמה מהקוד</button>'
        '<span class="status" role="status" aria-live="polite">טוען את L4…</span></div>'
        '</form>'
        '<section class="calc-out" hidden aria-live="polite"></section>'
        '<noscript><p class="empty">המחשבון מריץ את L4 בדפדפן, ודורש JavaScript.</p></noscript>'
        f'<script type="application/json" id="calc-spec">{data}</script>'
        '<link rel="stylesheet" href="assets/calculator.css">'
        '<script type="module" src="assets/calculator.js"></script>')
