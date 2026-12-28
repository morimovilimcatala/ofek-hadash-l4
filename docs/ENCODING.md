# Encoding a section — the working method

The rules are in [CLAUDE.md](../CLAUDE.md); this is how to apply them to
one section. The worked example is §1.7:
[`l4/takanon/takanon-sherut-ovdei-horaa/1.7.l4`](../l4/takanon/takanon-sherut-ovdei-horaa/1.7.l4)
and its findings,
[`findings/takanon/takanon-sherut-ovdei-horaa/1.7.toml`](../findings/takanon/takanon-sherut-ovdei-horaa/1.7.toml).
Read both before writing a line. The L4 language reference is the
`writing-l4-rules` skill (legalese/l4-ide `skills/writing-l4-rules/`) and
https://legalese.com/l4/.

## The loop

1. `python3 tools/rows.py <num>` — the section's rows and the key each is
   cited by. Read the whole section first, in Hebrew, and the sections it
   cites.
2. Write `l4/takanon/takanon-sherut-ovdei-horaa/<num>.l4`.
3. `python3 tools/check.py <file>` until it prints `ok: True`. Every
   `#ASSERT` must hold. (`l4 check` exits 0 even with errors — the gate is
   `ok`.)
4. `python3 tools/rows.py <num> --todo` prints nothing: every paragraph is
   cited.
5. Findings, if any, in `findings/takanon/takanon-sherut-ovdei-horaa/<num>.toml`.
6. Read it back against the Hebrew, before it goes on main ("Reading back",
   below).

## Reading back

`ok: True`, a clean `l4 verify` and quiet fuzzers say the rules are
consistent. None of them says a rule means what its paragraph says, and
documents that agree with each other can all carry one mistake. So every
new or changed rule is read back before the push (the client, 2026-12-28):

1. `JL4_LIBRARY_PATH=l4/modules l4 render --format text <file>`, run from
   the repository's root, writes the rules as English.
2. Set each rule's English beside the Hebrew of the paragraphs its `@ref`
   cites, and read the Hebrew first, not the comments' summary of it. Best
   done by a reader who did not write the rule.
3. Ask of each pair:
   - Whom does the duty bind? A duty on both sides ("הצדדים") is not one
     side's.
   - Is every time limit, start date and end date in the rule?
   - Is every condition and exception ("אלא אם", "לרבות", "בכפוף ל") in the
     rule, and not only in a comment?
   - Does the rule say anything the Hebrew does not? A condition the text
     does not print is a reading: record it as one, or take it out.
4. Where they differ, fix the L4. Where the difference is a reading we
   chose, say so in a finding, a convention or a comment beside the rule.
   Where only the English is off, the rule stands.

A rule carried to sibling documents is read back in each of them, against
that document's own words.

Why: in December 2026 a read of 13,119 rules against the Hebrew confirmed
over 500 encoding errors, in files that had passed every check, and twenty
jubilee circulars shared a once-only condition none of them prints.

## What a file looks like

```l4
-- תקנון שירות עובדי הוראה, פרק <chapter>, §<num> <heading>
-- One or two lines: what the section governs.

IMPORT prelude
IMPORT common

§ `<num> <heading>`

§§ `<num>.<para>`

@ref akn:<key>
GIVEN …
GIVETH …
DECIDE `a name that reads like the rule` … IS/IF …

-- akn:<key> One line: why this paragraph carries no rule.
```

- **Everything is encoded, not only pay.** Eligibility and conditions are
  `DECIDE … IF`; amounts are `DECIDE … IS`; definitions are `DECLARE`
  records/enums; duties, permissions and prohibitions are regulative rules
  (`GIVETH A DEONTIC Party <action type>`, `PARTY … MUST/MAY/SHANT … WITHIN
  … HENCE … LEST BREACH BY … BECAUSE "…"`), each exercised by at least one
  `#TRACE` where it has a deadline.
- **A `MUST … LEST` whose text states a date carries it** (MMS-765): a
  fixed calendar day or salary month is `WITHIN 0 OF (…)` that day, which
  is absolute and so holds under `HENCE` too, where a plain `WITHIN` counts
  from the step before; a stated period is a plain `WITHIN n`. Where the
  text ties the time to an event with no length, or names none, the rule
  has no deadline (convention `dates.no-deadline`) and its breach is never
  reached; `tools/deadlines.py` counts those sites, and the suite holds the
  count exactly. A further duty or right is never put in such a LEST, where
  it could never arise: it stands beside the duty (`RAND`), or opens on a
  named input. A MUST with no deadline and no LEST is counted too, and held
  exactly, so a clause that leaves the first count without gaining a
  deadline is seen in the second (MMS-797).
- **A rule that limits what a case holds is applied where the case is
  used** (MMS-777): an `#ASSERT` tests a limit alone and cannot say that
  the sum taking the same inputs ignores it. `tools/unapplied.py` lists the
  boolean rules over a list that no rule applies, and
  `data/unapplied-predicates.toml` says of each whether it is a property of
  the encoding's own tables, the answer to the text's own question, or a
  limit still to be applied (with the issue that will); the suite holds the
  record to the sweep both ways and each kind's count exactly.
- **A note is for a paragraph with no rule in it**: an אסמכתא list, "סעיף זה
  תוקן ב…", a heading-only row, a pure pointer ("ראה סעיף 3.9.4") to a rule
  encoded in another section. A paragraph that SAYS something — even
  something vague — gets a rule, and the vagueness is a finding.
- **Inputs, never invented numbers.** An amount the text leaves to someone
  else is a field or `GIVEN` with an `@desc` saying who sets it. Examples
  use round placeholder figures and say so.
- **Cross-references** to another section are a named input (`GIVEN` /
  `ASSUME` with an `@desc` naming the section) — sections do not import
  each other yet. (A document that is checked AGAINST the takanon does
  import it: see "Checks against the takanon" below.)
- **English identifiers and notes**; Hebrew only inside `§` titles,
  comments quoting the text, and the findings (their title, body and
  reading are written in Hebrew, their quote is the corpus's).

## Findings

A finding is a flaw in the LAW (CLAUDE.md, "Findings"). The evidence is a
boolean that is TRUE while the flaw is in the text, `#ASSERT`ed in the
section's file, named exactly in the finding's `evidence`. Ids are
`F-<num>-<letter>`. Every finding has `kind`, `stage`, `keys`, `quote`,
`title`, `body`, `reading`, `l4`, `evidence`, `read_by = "Claude (L4
encoder)"`, `review = "unreviewed"`. Copy the shape from 1.7.toml.

What counts: a table with overlapping or missing rows; two clauses giving
different answers to one case; a case the text does not decide; a term
used and never defined; a reference to a clause, annex or chapter that is
not there; wording that reads two ways where the readings give different
results. Not a finding: our own L4 mistake, a corpus sic, a typo the
reader can see past, a dated amount.

## L4 traps already hit here

- `ok` from `l4 run` ignores a FALSE `#ASSERT`; `tools/check.py` and
  `tools/l4run.py` gate on both.
- `NOT` binds loosest: `NOT a AND b` is `NOT (a AND b)`, and `(NOT a OR b)`
  is `NOT (a OR b)` — not the implication it reads as. Write `(NOT a)`.
  `tools/layout_lint.py` (and the suite) flags a NOT followed on its own
  line by AND/OR at the same bracket depth, whichever was meant.
- `a DIVIDED BY b TIMES c` is `a / (b × c)`. Parenthesise.
- A mixfix call (``d `is on or after` e``) binds looser than `OR`.
- No record update (`x WITH f IS v`); a multi-line `WITH` inside `#ASSERT`
  does not parse — name the record first.
- **A line that begins with an operator takes the rest of THAT LINE as its
  right operand.** `10 MINUS 3 MINUS 2` ⏎ `MINUS 1 MINUS 1` is 5, not 3. Put
  one operand on each continuation line (`a` ⏎ `PLUS b` ⏎ `PLUS c`), or
  bracket. `tools/layout_lint.py` (and the suite) refuses the regrouping
  kinds; a PLUS/TIMES chain is flagged too, because `l4 render` shows the
  regrouped rest as one item.
- An `#ASSERT` that names declarations made LATER, under another `§§`, can
  make `l4` fail with "internal error: expected unique result, got several"
  (truncating the file shows "multiple definitions"). Put the assert after
  both definitions, e.g. in the `§§ \`Worked examples\`` block.
- A name the encoding settles also hangs `l4 run` if it shadows a library
  name: daydate's `Sun`…`Sat`, for one, must not be redefined.
- `IMPORT prelude` explicitly — `map`, `filter`, `sum`, `min`, `all`,
  `count` come from it.
- An infix name (`x \`is above\` n`, `a \`pro rata to a position of\` p`)
  binds tighter than any operator, so bracket what it does not: a
  function call on its left (`(f g) \`is above\` n`, not `f g \`is
  above\` n`), a percentage on its right (`\`has reached the row from\`
  (10%)`), and the whole comparison on a continuation line that begins
  with AND (`AND (e's \`days\` \`is above\` 151)`). A parameter that
  shares its name with a record field cannot stand on its left at all
  ("multiple definitions"); there the rule keeps the plain comparison.
- Record field names are global within a file and across `IMPORT`: two
  records with a field `days` make every `x's days` ambiguous. Give fields
  specific names (`length in days`, `band days`).
- A constructor name (a case of `IS ONE OF`) is global across `IMPORT`
  too, and imports are transitive. Two of them with one name compile only
  where the type around the use decides which is meant; `PARTY \`x\`` or
  a bare `\`x\` MEANS …` does not, and fails "multiple definitions". The
  modules every collection reaches (`l4/lib/`, `l4/laws/`) declare no
  constructor another module declares — the Budget Foundations Law's is
  `the State as an employing body`, beside `Party`'s `the State` — and
  `tests.test_namespace.OneNamespace` holds that and the rest's count.
- So is every value and type name, and a module that imports one module
  imports all it reaches. Before giving a rule a name another module uses,
  ask whether one file could reach both: the founding agreement of
  10.9.2007 reused the base agreement's names, base §47 reaches both, and
  nothing that reached §47 could also import the agreement of 24.11.2010
  (MMS-612). Where the base agreement states the same rule, import its
  section and cite your row with a note; where it differs, date the name
  (`the role rate of 10.9.2007`; a name ending in a preposition takes the
  date inside, `the table, by 10.9.2007, for`). Mind what an import
  brings: a base section's own imports reach every file downstream, so the
  founding agreement does not import base §§1, 11, 14, 29, 30 or 39, whose
  names or imports are declared again by modules downstream of it
  (measured by checking every module that reaches it).
  `tests.test_namespace.OneNamespace` holds the chain to no shared name and the
  rest of the scope to exact counts.
- `§` inside an annotation's text (`@desc`, `@export`) starts a section and
  breaks the parse. Write "section 1.7", not "§1.7", in annotations.
- In `MUST`/`MAY`/`SHANT`, the action is a PATTERN, not an expression:
  `MUST pay (f x)` fails. Bind and guard:
  `MUST \`pay\` amount PROVIDED amount AT LEAST f x`.
- `@ref` takes the rest of its line: `@ref akn:<key>`, no quotes. Several
  keys on one line are allowed: `@ref akn:<key1> akn:<key2>`.
- A `§§` heading may sit above a blank line before its rule; it is shown
  with the rule below it.
- `Party` lives in `l4/lib/parties.l4` (MMS-532), which the takanon's
  `common` (`l4/shared/takanon/common.l4`) imports. A section that needs an actor it lacks adds it there,
  under a name no other module declares (see the constructor rule above),
  after looking for the name the person already has; every `DEONTIC` is a
  `DEONTIC Party`, never a party type of the section's own.
- **A convention's arithmetic is called, never copied.** `l4/conventions.l4`
  holds one definition for each convention in `conventions.toml` that is a
  computation — rounding half up (`to the agora`, `to the nearest whole`),
  a period's first and last day (`is on or after`, `is on or before`), "מעל"
  (`is above`), "עד" (`is until`), a table's shared bound (`has reached the
  row from`, `is in the row from … to …`), "לכל N" (`whole blocks of … in`),
  pro rata above a full position, "יגדל ב־X%" (`increased by`), a difference
  never below zero — each pinned by its own `#ASSERT`s. A file that applies
  one says `IMPORT conventions` and calls it; the suite refuses a local
  definition of any name the module defines. Call it where the convention
  decides the reading; where the text decides it ("לפחות", "ומעלה", "ועד
  בכלל"), the rule says AT LEAST or AT MOST itself. Never use L4's `ROUND`: it
  takes a half to the even neighbour (`ROUND 2.5` is 2), and the convention
  is half up.

## Circulars (and any document that is not divided into sections)

A circular is ONE unit: `l4/<collection>/<file>.l4` beside the corpus's
`akn/<collection>/<file>.xml`, findings in `findings/<collection>/<file>.toml`
(`l4 = "l4/<collection>/<file>.l4"` in each finding). Every module is
imported by its own name from any directory, through `l4/modules/`
(tools/modules.py): `IMPORT common` is the takanon's shared helpers,
`IMPORT conventions` is `l4/conventions.l4`, and no collection directory
keeps a link of its own (MMS-776). A module the circulars of a family share
lives in `l4/shared/circulars/`, outside the document mirror.

    python3 tools/rows.py circulars/2016-17_tashaz_05          # its rows and keys
    python3 tools/rows.py circulars/2016-17_tashaz_05 --todo

- **Front matter and sign-off** are keyed `preamble/…` and `conclusions/…`.
  The letterhead, date, reference number, addressee and greeting carry no
  rule: one note on `akn:preamble` covers them all (an ancestor key covers
  its rows). The sign-off's contact line, signature and copies likewise
  (`akn:conclusions`) — unless a line in it SAYS something (a deadline, an
  instruction to the owners), which then gets a rule of its own.
- **A table is one row**, keyed `<holder eId>/t<N>` and shown as a table.
  Encode it as data (a LIST of records, one per printed row, in the
  printed order) and cite the table key on that declaration. Overlapping or
  missing rows are findings, as in §1.7.
- **A circular carries AMOUNTS and DATES** where the takanon leaves them to
  "the circulars". Here they are data, with the date they take effect as
  printed. A circular never outranks an agreement: where it restates an
  agreement's rule, encode what the circular says and cite the agreement it
  names in a comment; where the two disagree on the page, that is a
  finding (kind `contradiction`), not a correction.
- **Instructions to the owners (הבעלויות) are regulative rules**: PARTY
  `the employer` (or the owning body) MUST pay / report / deduct … WITHIN
  the month the circular names, with a `#TRACE`.
- Each circular is encoded on its own words. Do not import another circular;
  name what it relies on as an input with an `@desc` saying where it comes from.

## Checks against the takanon (the department's web pages)

The takanon collection's other documents are the conditions-of-service
department's web pages, each a whole document (`akn.SECTIONED` names the one
sectioned document), encoded at `l4/takanon/terms-service.education.gov.il/`
and `l4/takanon/terms-service.education.gov.il.l4`.

- **The Q&A is checked against the takanon, not encoded as law.** Each
  answer the takanon's L4 can decide is an `#ASSERT` over the takanon's own
  rules, IMPORTed and never copied. Where it agrees, the assert holds; where
  the takanon contradicts the answer, or is silent and the answer adds a
  rule, the answer is encoded beside it as the ministry's reading and the
  finding's boolean (TRUE while the two part) is asserted. The takanon's
  encoding is never changed to make an answer pass.
- **IMPORT across directories goes through `l4/modules/`.** L4 resolves a
  module by bare name, and a section's file name has a dot in it, so a
  takanon section is imported as `takanon-<section>` (`takanon-1-11` is
  §1.11), the name `l4/modules/` links it under (tools/modules.py). The
  cache key of every file covers the bytes of every module it imports.
- **Navigation pages** (lists of circulars, procedures and tables, contact
  details) are notes on an ancestor key, which covers its rows.

