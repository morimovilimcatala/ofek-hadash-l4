# Entry points: how a question is asked of the encoding

A reader comes with a question ("may this teacher be dismissed?", "what is
the month's salary?"), not with a document. The rules that answer it are
spread over the takanon, the agreements, the circulars and the statutes,
each encoded where its text is. An entry point is the one place that
question is asked. This page is the convention every entry point follows.

## Two kinds of root

- **A collection root** (`l4/roots/<collection>-root.l4`) answers a *pay
  item* for a case: every instrument that speaks to the item says what it
  gives, and the collection's own rule picks one (`l4/roots/precedence.l4`).
  `root.l4` weighs the collections against each other and the statutes'
  floor last. These exist for the items in `l4/lib/vocabulary.l4`.
- **A question root** (`l4/roots/<topic>-root.l4`) answers a question that
  is not one pay item: the month's salary (`salary-root`), the dismissal of
  a teacher (`termination-root`), a school's level of complexity
  (`complexity-root`). It composes rules; it registers no
  instrument and decides no precedence of its own.

## What a question root is

1. **One facts record in.** `DECLARE `<topic> case` HAS …`, every fact the
   question needs and nothing it does not, each with an `@desc` saying where
   the fact is defined (the section's own words).
2. **One answer record out.** `DECLARE `<topic> answer` HAS …`. Each field
   is one thing the reader wants to know and says, in its `@desc`, the rule
   that sets it. A field the instruments answer only for some cases is a
   `MAYBE`, `NOTHING` outside them, never a guess.
3. **One published rule.** `@export … DECIDE `<the question>` c IS
   `<topic> answer` WITH …`. Its name is declared nowhere else. `@export`
   is what the rules lookup serves when the repository is deployed.
4. **Calls, never copies.** Each field is the answer of a rule in the
   instrument's own module, imported. A rate, a date or a condition typed
   into the root is a defect: the reading belongs in the section's file,
   with its `@ref`.
5. **Asked of every kind, or of one.** The facts record carries `the
   instruments asked` (`l4/lib/vocabulary.l4`'s `which instruments`, the
   same option the collection roots take), stated in every case. Asked
   of every kind, the root gives the law's answer. Asked of one kind (the
   takanon, the agreements, the circulars, the statutes), every field gives
   only what that kind says, `NOTHING` (or `EMPTY`) where it says nothing,
   so the kinds can be set side by side: what the agreements say about a
   dismissal against what the takanon says. `not answered here` then says
   which other kinds hold the rest.
6. **Precedence by the rules that state it.** Where a statute sets a floor,
   the root applies the statute's own rule (the Severance Pay Law's §31, the
   larger of the two). Between instruments of one kind, the collection
   roots' precedence applies; a question root does not invent another.
7. **Says what it does not answer.** A field `not answered here`, a list of
   what the question needs that the root does not compose (an instrument
   outside the corpus, a stage whose procedure is named but not wired), as
   data, so the gap is visible on every answer.
8. **Tests beside it.** `l4/tests/<topic>-root-tests.l4` holds worked cases
   as `#EVAL` and `#ASSERT`: one ordinary case, one at each boundary the
   instruments draw, one per instrument that changes the answer. They are
   the documented questions.
9. **A page.** The root is registered in `tools/roots.py`'s `ROOTS`, so the
   site shows its code and its tests, and `root.html` links to it. The
   README's "How to ask a question" table lists it.

## Naming

The file is `<topic>-root.l4`; the records `<topic> case` and `<topic>
answer`; the published rule a question in plain words (`the dismissal under
the law`, `monthly salary`). The names are unique in the repository, as
every name is (CLAUDE.md, "One codebase, one namespace").

## Which topics next

From the survey of 21.12.2026 (which files' rules no other file uses), the
topics where the rules are encoded but no root asks them, the largest
first:

1. **Absences and leave**: takanon §1.25, the Sick Pay Law and its family
   laws, the Annual Leave Law, the Women's Employment Law, the 24.8.2020
   sick-days agreement.
2. **Tenure and probation**: takanon §§3.4, 5.4, 7.6.4, and Oz annex ה'.
3. **Transfers and lending**: takanon §§1.27, 6.20.
4. **Incentives and supplements outside the vocabulary**: takanon §§1.15,
   1.17, 6.6, until each becomes a pay item of the collection roots.
5. **Pension and the determining salary**: the 24.8.2020 uniform
   final-salary agreement, the State Service (Pensions) Law.

## The first: termination

`l4/roots/termination-root.l4` takes a `termination case` (the stage, the
Oz agreement, the ground, tenure, the warning, the notice day, the service
and the pay, the protected situations) and answers: the procedure's
sections, who may sign, the 31 May deadline and whether the notice meets
it, whether takanon §1.28 or the
Women's Work Law §9 bars it, the next step for a tenured
primary teacher (§3.5), the days of notice the Advance Notice Law asks
against the days the takanon gives, and the severance owed (takanon §1.28
against the Severance Pay Law §12, the larger governing; one dismissed near
the end of the first year keeps the right, §3, and a pension from the
employer takes its place, §15); asked of one
kind, only that kind's answer, to compare the agreements with the takanon. It composes every stage's
procedure §1.28 names: §3.5 for primary and, by §2.1.5, kindergarten
teachers; §5.5 for middle schools; §6.5 for post-primary, or Oz §49 and
annex ה' for a permanent Oz teacher; §7.3.4 and §7.6.4 for who may remove a
deputy or a principal. The stages inside Oz annex ה' are encoded in its own
file and not composed here. A dismissal for misconduct is under the Civil
Service (Discipline) Law, outside the corpus.

## The second: the level of complexity

`l4/roots/complexity-root.l4` takes a `complexity case` (the institution
with its counts, the school year, the manager's years in the post, grade and
education) and answers `the level of complexity under the law`: the
management index and the level from 1 to 8 by the Ministry's procedure of
18.2.2015, and what follows from the level: the weekly teaching hours of the
principal and the first deputy (§§64–65 of the agreement of 4.3.2015), the
level kept after eight years in the post (§§68–69), and the table pay in
force on the day. A level already known is given as a fact and nothing is
computed. The Ministry's slides are asked only for what they alone print: a
large centre for gifted pupils, the ulpanim, and a large regional support
centre from תשפ"ו.
