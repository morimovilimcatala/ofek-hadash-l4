# Working rules for this repo

This repository encodes the Ofek Hadash corpus in L4 and publishes a site
that sets each section's TEXT beside its L4. The text is the corpus's; the
reading of it is ours. Use the L4 skill (`writing-l4-rules`, from
legalese/l4-ide `skills/`) for anything about the language.

## Work is tracked in Linear, project `L4 encoding`

The L4's own work — an encoding batch, a property-check pass, a site or
findings change — is an issue in Linear team `MMS`, project `L4 encoding`
(the client, 2026-10-12: from 2026-10-07 to 2026-10-12 none was filed,
MMS-454 records them after the fact). A defect in the corpus text still goes
to `AKN corpus`, as above. The corpus repo's live-status rule applies here
unchanged: In Progress the moment work starts, a comment per shipped commit,
Done in the same step as the push that finishes it, back to Backlog with a
reason when work stops, and nothing open written in a markdown file.

## The corpus decides the text

- `corpus/` is a vendored snapshot of `morimovilimcatala/TeachersSalaryCatala`
  `akn/` (`corpus/SOURCE.toml` names the commit). It is never edited here.
  A defect in the text as the corpus publishes it — a lost table, a wrong
  date — is the corpus's to fix: file it there (Linear team `MMS`, project
  `AKN corpus`), then re-sync with `tools/sync_corpus.py`.
- **The L4 reads the corpus text, never the PDF or the source document**
  (the client, 2026-10-07). A page may be opened to UNDERSTAND a garbled
  row or to confirm a finding, but what the L4 encodes is what the corpus
  publishes. Where the page shows the corpus is wrong, missing or
  scrambled, that is a corpus issue: file it in Linear (`AKN corpus`) with
  what the page shows. The L4 takes the affected value as a named input
  until the corpus is fixed and re-synced. An issue whose answer turns on
  what a page prints carries the page (the client, 2026-10-11, MMS-440):
  crops of the source's own pixels, enlarged by nearest-neighbour only and
  never retouched, titled with file, page, resolution and pixel box, plus
  a wider context image, shown inline in a comment — the corpus repo's
  CLAUDE.md states the rule in full.
- **A sic the corpus has marked (`[כך במקור]`) is taken as given.** The L4
  encodes the reading the corpus settled on; it is never re-litigated here
  and never filed as an L4 finding. The site does not show sic marks at all
  (the client, 2026-10-06): the text column is the corpus text, plain.
- **One exception: statutes (the client, 2026-10-20, MMS-516: "don't
  encode it in AKN, only in L4").** The corpus holds no copy of a law (its
  standing decision 14), and the sections the L4 reads are encoded here
  anyway — among them חוק הסכמים קיבוציים (MMS-516, MMS-600), חוק יסודות
  התקציב (MMS-528) and the protective statutes שכר מינימום, הגנת השכר,
  פיצויי פיטורים, עבודת נשים, שוויון ההזדמנויות בעבודה, דמי מחלה with its four
  family-absence laws, חופשה שנתית, שעות עבודה ומנוחה, שכר שווה לעובדת ולעובד, and הודעה מוקדמת לפיטורים ולהתפטרות (MMS-601), the sections of חוק החוזים (חלק כללי) and חוק הפרשנות that say how an instrument is read (MMS-529, MMS-689), the sections the corpus cites of חוק שירות המדינה (גמלאות) (MMS-601), and the law that reduced public salaries in 2025 and 2026 (MMS-970); `laws/` lists them, and `data/statute-citations.json`
  (`tools/statute_citations.py`) every section the corpus cites: their
  sections' words are pinned in `laws/<name>.toml` with the live ספר החוקים
  הפתוח page they are read from and the date they were last checked against
  it, and its rules are `l4/laws/<name>.l4`, a `§§` block per section citing
  `@ref law:<num>`. A file that applies it imports it by the module's own
  name, `` IMPORT `collective-agreements-law` ``, as it imports any module.
  The site shows it at `laws/<name>.html`, text beside rules. A statute's
  floor prevails over every instrument (`l4/roots/statutes-root.l4`, weighed
  last by the root; convention `instruments.statute-floor`, a pick for the
  lawyer).
- `corpus/manifest.json` is the corpus's own document list and is the
  coverage page's denominator. A collection nobody has started is a row of
  nothing, not a missing row.
  It also carries the corpus's own coverage verdict per document (`state`,
  `row`), computed at sync by the corpus's code (`tools/sync_corpus.py`):
  the coverage page draws a document the corpus holds only in part yellow
  from that verdict, never from a reading of the provenance notes of our
  own (the client, 2026-10-22: "isn't the corpus the source of truth?").

## What gets encoded: all the logic, not only pay

Every section of a document is encoded — eligibility, definitions,
procedures, obligations and prohibitions, cross-references — not just the
arithmetic. Obligations are regulative rules (`PARTY … MUST/MAY/SHANT …`
with `HENCE`/`LEST`), not booleans standing in for them: where the text says
who acts, the condition a boolean holds has a rule beside it with that
actor, and every act a file declares is used by a rule
(`tests.test_namespace.OneNamespace`). A `LEST` comes
with the `WITHIN` or `BEFORE` the text states: where the text gives no
time, or ties it to an event with no length, the rule has no `LEST` and
the breach the text names is a comment beside it (the client, 2026-12-06,
MMS-810: l4-ide 2dfaca0 warns that such a LEST can never be reached,
`lint/lest-without-deadline`; `tools/deadlines.py` holds the count at zero).

- **Law-only reading.** A rule comes from the words of the section and the
  sections it cites. Never import a rate, a threshold or a reading from a
  payslip, a circular the section does not cite, or the Catala kernel. An
  amount the text says is set elsewhere ("הסכומים נקבעים על-ידי האוצר") is an
  INPUT, never a number made up: a section `GIVEN`, indented under the `§`
  heading of the section whose rules read it, its `@ref` on the line above.
  `ASSUME` is retired (l4-ide `unstable` warns on it, and a warning fails the
  build); the 70 there were moved on 2026-10-22.
- **Say why there is no answer (MMS-538).** Where a provision gives no
  answer, the file states which kind of gap it is, once, as data, with
  `why there is no answer` (`l4/lib/vocabulary.l4`): `the text is missing`
  (a page the scan lacks, a document held without its words),
  `outside the corpus`, `not yet encoded`, `set elsewhere` (delegated, no
  flaw), or `the text is silent` (a lacuna, naming its gap finding). A
  lacuna is declared only where the whole provision and all it cites are
  held. A document the corpus holds in part states what it lacks
  (`tests.test_missing`); the של"ח is the first.
- **Isomorphic.** One file per section, `l4/<corpus path>/<num>.l4`; inside
  it the clauses in the text's order, a `§§` per numbered paragraph.
- **One codebase, one namespace (the client, 2026-10-21, MMS-524: "don't
  patch the compiler … go with unique names").** Every module's file name is
  unique in the repository, because the pinned compiler finds an import by
  its bare name. A sectioned document whose numbers would collide carries a
  prefix (`akn.MODULE_PREFIX`): the base agreement's §70 is
  `base-agreement-70.l4`, the takanon's §1.1 stays `1.1.l4`. `l4/modules/`
  links every module under its one name and is on every run's
  `JL4_LIBRARY_PATH` (`tools/modules.py --write` after adding a file;
  `tests.test_namespace.OneNamespace` holds it), so ANY file imports ANY module
  by name: `` IMPORT `base-agreement-70` `` from a circular works. A file
  imported through a link resolves its own imports from the link's
  directory, which is why the links all live in one directory.
  A TYPE NAME IS DECLARED ONCE, too: two modules declaring one name cannot
  be imported into the same file ("multiple definitions for the
  identifier"). `Party` lives in `l4/lib/parties.l4` (MMS-532), and it is
  the one type of person or body every rule's actor has: no module declares
  a party type of its own, a new party is added there, and one person has
  one name (`tests.test_namespace.OneNamespace`). Two names stay apart only
  where the text tells the two apart, or where only a legal reading would
  settle it. A dotted takanon section is imported as
  `takanon-<dashed>` (`takanon-1-29`). A type name another module declares
  too carries its document (below); the count of those, none since MMS-775,
  is an exact ratchet in `tests.test_namespace.OneNamespace`.
  A CONSTRUCTOR NAME (a case of `IS ONE OF`) is shared the same way
  (MMS-603): two with one name fail wherever the use does not fix the type
  (`PARTY \`x\``). The modules every collection reaches, `l4/lib/` and
  `l4/laws/`, declare none another module declares, and the rest's count is
  an exact ratchet in the same test.
  AND IMPORTS ARE TRANSITIVE (MMS-612): a name two modules declare fails
  in any file one import reaches both from. Within the scope a root, a
  salary-tables module (MMS-616) or base §47's chain reaches, the chain — the modules on an import path from base
  §47 or from 24.11.2010 down to the founding agreement of 10.9.2007 —
  declares no name (type, value or constructor) a module imported with it
  declares, and the rest of the scope's names declared twice are exact
  ratchets in the same test (none since MMS-775). An earlier agreement that the base agreement
  repeats imports the base section where the rule is the same, and dates
  its own name where it differs (`status of 10.9.2007`).
  THE SAME COUNT OVER WHOLE COLLECTIONS (MMS-775) is a ratchet too, at zero: the
  scope a root reaches once it imports its whole collection (all of
  `l4/circulars/` with `l4/shared/circulars/`, each family of agreements,
  the takanon). A circular's
  name that another module declares with a different meaning carries its
  document: `<name> of circular תשפ"ד/3` (`in circular …` for a
  proposition or a constructor, `autism in circular תשפ"א/4`; "the
  circular" in a name becomes the circular's number). A name with one
  meaning is declared once and imported: the grids the property checks
  walk (`both booleans`, `tenths to 1.5`, …) are `l4/lib/property_checks.l4`,
  and what a family of circulars prints in the same words is its
  `l4/shared/circulars/<family>-circulars-common.l4` (a yearly series repeating
  last year's rule, two twin circulars of one day). The circular keeps its
  row: where the declaration stood, a `-- akn:<key>` note names the module.
  Such a module imports only what every circular importing it already
  reaches, and a family whose names a circular would then reach twice is
  split (`…-circulars-2-common`).
  The other collections name their document the same way: a takanon
  section's name is `… of takanon §1.29` (`in takanon §3.3` for a
  proposition or a constructor), a section of the base agreement's
  `… of base agreement §70`, an agreement's `… of the agreement of
  19.10.2022` ("the agreement" in a name becomes its date; the framework
  agreements are `the framework agreement of …`, and a second document of
  one day says which, `the special-education agreement of 17.6.2021`), a
  wages-commissioner circular's `… of wages circular 2016-1-13`. A
  declaration another module imports the name from keeps it bare, as do
  `l4/lib/` and `l4/laws/`; where several are imported, the one most
  imported keeps it (§1.1's, which salary-root reads, for `salary
  month`, `combined salary` and the allowance cases), and a module that
  reaches two declarations names in each use the one its type takes. A rule a circular or a section repeats from
  the instrument it applies is imported from there (circular תש"ף/1 takes
  base §§14, 70 and 97's figures; takanon §7.3.10(2) is §7.6.10(7)'s
  rule), and a self-contained rule two takanon sections print alike is in
  the takanon's `common` (`l4/shared/takanon/common.l4`).
- **The layout of `l4/` (MMS-776).** The document mirror —
  `l4/<collection>/…`, one file per corpus document or section — holds only
  files that encode a corpus document. Beside it: `l4/shared/<collection>/`,
  the modules a collection's documents share and no document is (the
  circulars' `…-common` families, the takanon's `common`, the base and Oz
  agreements' helpers, the tables' and tariffs' types and in-force choice);
  a collection's root imports them with its documents. `l4/roots/` holds
  the roots and `precedence.l4`, the rule between collections they apply;
  `l4/lib/` the vocabulary, the parties, the property checks and the
  measures several instruments share; `l4/laws/` the statutes;
  `l4/conventions.l4` the one conventions module; `l4/tests/` every tests
  file; `l4/reference/` material that is not law (the ministry's simulator,
  `l4/reference/educalc/`, MMS-512). `l4/modules/` is the ONE place a
  module is named for import: no other directory holds a link.
- **Every paragraph is accounted for.** Each text row of the section is
  covered by a segment that cites it or an ancestor:
  - `@ref akn:<key>` on the declaration that encodes it, or
  - `-- akn:<key> <why this carries no rule>` — a source list, an amendment
    note, a pointer to a section encoded elsewhere. One line, in English:
    a note is part of the L4 source, as the identifiers are. The site
    itself is in Hebrew (the client, 2026-10-10: "besides for the
    L4-to-English, the website should be in Hebrew"), and so are the
    findings (2026-10-11: a finding shown in English "should be Hebrew").
  `<key>` is a row key from `tools/akn.py`: an eId, or `<eId>/p<N>` for the
  N-th paragraph an element holds without an eId of its own. The tests fail
  on a key that is not in the section and on a text row nobody cites.
- **A cross-reference is an IMPORT or a named input, never a copy.** "כמפורט
  בפרק X" is a call into X's file when X is encoded, and a named input (a
  section `GIVEN`) with the target in its `@desc` until it is. This holds ACROSS documents
  (MMS-521): a circular that applies an agreement's rule imports the
  agreement's module rather than re-encoding the rule; an amendment encodes
  what it changes, dated, and imports the rest.
- **Never resolve an ambiguity silently.** Where the text gives two answers,
  or none, the L4 says which reading it takes in a comment beside the rule,
  and the finding is filed (next section).

## The root: one entry point, precedence once (MMS-521)

The client, 2026-10-21: "one source of truth to query the law which 'uses'
all the files to give one answer", and disagreements raised as errors.
- **A shared vocabulary**, `l4/lib/vocabulary.l4`: the `pay item`s two or
  more instruments speak about, one `teaching case` record of the facts they
  ask, and the `instrument` record. An instrument's file imports it,
  describes itself (`instrument`: kind, date, §29 facts) and adds `<item>
  according to <instrument>`, a `MAYBE` answer from its own rules (NOTHING
  where it does not speak). Nothing in the roots names an item but data.
- **Every root is an interface** (the client, 2026-10-22: "each root should
  be an interface, agreement precedence is the agreement root's
  responsibility"): a `collection root` record (`l4/roots/precedence.l4`) —
  the instruments it includes, `what each says` for an item and a case, and
  `its ruling`, by the collection's own rule. `l4/roots/takanon-root.l4` (one
  provision speaks), `agreements-root.l4` (§23, the provision in the
  employee's favour) and `circulars-root.l4` (the later circular over the
  earlier, `precedence.later-circular`), and `procedures-root.l4` (MMS-947),
  the Ministry's yearly staffing procedures: a collection of their own,
  neither agreements nor owners' circulars. A procedure reaches State
  employees and owners' employees on loan to an official junior high, so it
  and a circular never speak to one case, and a difference between them is
  one of population, not a contradiction; it never out-ranks an agreement
  (`precedence.staffing-procedure`, a pick for the lawyer, MMS-948). Every
  edition the corpus holds is encoded whole. The collection also holds the
  Ministry's procedure of 18.2.2015 on the level of complexity, which the
  union accepted, and its slides: they set no pay item and register nothing. The agreements' root holds one root
  per family of agreements, as the corpus groups them (MMS-548):
  `ofek-hadash-root.l4`, `oz-latmura-root.l4`, `teachers-general-root.l4`
  and `framework-agreements-root.l4` (the client, 2026-11-15, MMS-538)
  (each family rules among its own agreements, the agreements' root over
  every family's claims together), each with its page in its family
  (agreements/ofek-hadash/root.html). A root imports its WHOLE collection
  (MMS-538): `circulars-root.l4` is generated by `tools/roots.py
  --write-circulars-root`, each family root's import block by
  `--write-agreement-imports`, and the takanon root's (every module under
  `l4/takanon/`) by `--write-takanon-imports`; such a root names only what is unique in
  its reach (each instrument and its `according to` answers), since a name
  two modules declare fails "multiple definitions" once it is used. One rule (the client, 2026-11-13,
  MMS-686): between agreements of the SAME parties on the same matter (the
  same pay item), the later replaces the earlier, even where it gives less
  (the Collective Agreements Law's §19; convention
  `instruments.amendment-chain`); §23, the provision in the employee's
  favour, is weighed only between agreements that apply side by side, of
  different parties (`instruments.side-by-side`); both picks for the lawyer.
  Each agreement names its parties in `signed by`, read from its preamble,
  and is encoded as signed, never cut off where a later one replaces it. A
  collection's tests hold its own ruling.
- **Precedence between collections, once**, `l4/roots/precedence.l4`: the
  takanon's introduction, then §29 and §22 between an agreement and the
  employer's term. The root folds over the list of collection roots and
  settles their rulings by these alone. No instrument keeps its own copy.
- **Tests sit beside what they test, not in it** (the client, 2026-10-22:
  "assertions about a file should sit next to it, not be included in it").
  A root's every `#EVAL` and `#ASSERT` is in `l4/tests/<root>-tests.l4`,
  which imports it; `make l4` checks the root through that file (so it is
  loaded once), and the root's page shows the tests below its code. Any
  module's `l4/tests/<module>-tests.l4` (a round check beside an agreement,
  say) shows below that module's code on its page, and diagnostics.html
  lists every tests file and the page that shows it (MMS-607,
  `roots.tests_block`; `tests.test_roots.EveryTestsFileIsShown` holds it).
- **The root**, `l4/roots/root.l4`: the one public answer, `pay item
  amount` item case, for any case, and whether a case's claims disagree
  (`the contradictions on` item case). A case may ask one collection alone
  (`the instruments asked`, a field every `teaching case` states, `every
  collection, with precedence` for the law's answer): that collection's ruling by its own rule, with no
  precedence between collections and no statutes' floor, to set the
  collections side by side. The law's published rules are `pay item
  amount`, `salary component amount`, `monthly salary`, `the dismissal
  under the law` and `the level of complexity under the law`, beside the
  ministry simulator's in `l4/reference/educalc/` (the rest are `@desc`,
  not `@export`); a published rule's name is declared nowhere else. It holds no question (the client,
  2026-10-22: "the root shouldn't be asking questions at all, they should
  be in the test file"). Its tests, `l4/tests/root-tests.l4`, hold what was
  checked: each item's grid of cases (`the cases checked for` item), the
  contradictions found over it, `the resolutions` — each naming the
  instrument that governs and the rule, which precedence must agree with —
  and the gate, `unresolved contradictions`, `#ASSERT null`. The
  disagreements stay asserted there as evidence. THE CONTRADICTIONS PAGE IS
  GENERATED FROM THEM: `the contradictions report` (one line per
  resolution: the instruments that speak, the one that governs, the rule,
  the cases it settles and the first of them) is what `make l4` records,
  and `tools/contradictions.py` makes a card of every row of it — one per
  item, instrument that governs and rule. A hand-written card in
  `data/contradictions.json` attaches to a row by key (`root`) and brings
  its crops, what is paid and its prose; it cannot add a row. A card the
  root cannot speak for says why in `not_in_root` (no pay item covers it
  yet, a statute's floor, text only, or a side the root does not weigh),
  and `tests.test_contradictions.TheRootIsTheSource` holds the page to the
  report exactly, from the results `make l4` recorded.
- **The month by the law**, `l4/roots/salary-root.l4` (MMS-525; the client,
  2026-10-22: "if a teacher wants to know his salary he wants to know the
  law, he doesn't care about the underlying documents"): what the
  salary calculator asked until it left the site (the client, 19.12.2026:
  "too slow anyway"). §1.1's components, each `salary component amount` —
  the root's answer where a pay item stands for the component (`the pay
  item of`), §1.1's own figure, marked as such on the page, where none does
  yet — and why: the instrument that governs, the rule, what each one says.
  §1.1ו's percentage allowances are paid as the law pays them beside each
  other: subject and qualifications not beside class education or
  management (takanon §1.12, MMS-777), and class education, a grade coordinator's, a deputy's
  and a kindergarten head's allowance never below the shekel minimum of the
  agreement of 19.10.2022 (§10, MMS-779), nor in the Oz LaTmura reform class
  education and a grade coordinator's below that of the agreement of
  23.9.2024 (§10(ד), (ו)); the case says which roles it holds.
  A new pay item for a §1.1 component is one line in `the pay item of`. Its
  tests, `l4/tests/salary-root-tests.l4`, hold §1.1's worked example and a
  case the agreement of 24.1.2008 governs. Where the table in force prints
  no cell for the case (a principal at a grade his table has not), the law
  gives the month no salary (`the law gives the month no salary`).
- **Question roots** (`docs/ENTRY-POINTS.md`): a question that is not one
  pay item gets a root of its own, `l4/roots/<topic>-root.l4`, with one
  facts record in, one answer record out and one `@export`; each field
  calls the rule of the instrument that sets it and never copies it, and a
  field `not answered here` says what it does not compose. The first is
  `termination-root.l4` (the dismissal of a teaching employee); its worked
  cases are `l4/tests/termination-root-tests.l4`. The second is
  `complexity-root.l4` (an institution's level of complexity, from its
  classes, hours or employees, and the hours and pay that follow it).
- The site shows each root on its own page (`tools/roots.py`: root.html,
  circulars/root.html, …), read off the module and `make l4`'s results.
  A root imports whole families of instruments, the heaviest check there
  is; `make l4` checks it and does not render it (`tools/l4run.py`
  `is_a_root`). A check's memory grows with the source it imports (under
  1.5 GB per MB at c9a3fe3, the root ~1.5 GB, about a minute; at 2dfaca0,
  on GitHub's runner, the root peaks at 8.7 GB in about 7 minutes, against
  8.1 GB and 6 at 9d26421, MMS-810's measure-compiler run): `make l4`
  reserves each check's estimate out of the machine's memory. A file too
  big for one run is checked in batches of its directives, each its own
  `l4 run` under GHC's compacting collector, their records merged
  (`BATCHED`: the salary root's tests, ~16 GB in one run at 7c8a28c, which
  took GitHub's 16 GB runner down; under 8 GB a batch of 40, MMS-922; and
  the root's own, 13 GB in one run at 3428b30 with the procedures, MMS-947). An 8 GB
  container cannot hold the roots' tests at 2dfaca0; CI checks them.
  (At the old pin the root took ~21 GB and 25 minutes, and was checked on
  demand only; MMS-551.)
- The findings' traces run l4.wasm, built from
  l4-ide `unstable` at `toolchain/L4_WASM_COMMIT` (MMS-535) and published
  as the release `toolchain/L4_WASM_RELEASE` names, with its sha256:
  `toolchain/fetch-wasm.sh` puts it in `build/l4wasm/` and refuses any
  other bytes, so a rebuild does not add 21 MB to history (MMS-776). It loads a module
  two importers share, so it loads the root, and a second call on the same
  imports reuses the first call's type-checked modules: a run pays for
  checking the root once, not per call. Since l4-ide #1116 (in 2dfaca0) every
  directive copies the imports' heap and leaves the original unforced; the
  patch's `shareImportsHeap` turns that off for a keeping call, so a call
  reuses what the last one forced (MMS-810: later cases ~120 s each
  without it, 5–22 s with it). The law reads no ledger, so no answer changes. Each call still evaluates the
  imports afresh, so a trace through them is the same on every call. The
  patch also merges each module's imports once (MMS-622), and
  `calc-core.mjs` starts the runtime with `-c -A64m -F1.5` (`RTS_OPTIONS`):
  with a copying collector the heap passed 1 GB, where Node 22 runs a full
  collection of its own at every 64 KB the wasm memory grows; and a wasm
  memory never shrinks and stops at 4 GiB, so the old generation is
  collected at half again its live data rather than twice it (MMS-888).

## Findings: errors the encoding exposes in the text

`findings/<corpus path>/<section>.toml` (one per section) is the register the site's "ממצאי L4" page and
`findings.json` show. Its model is MMS-415's (Linear), taken from L4 alone —
not from the Catala proofs, the corpus's ambiguity ledger or its sic kinds:

- `kind` — what is wrong with the LAW: `gap`, `overlap`, `contradiction`,
  `undefined-term`, `broken-reference`, `ambiguity`, `edge-case`, `cliff`,
  `perverse-incentive`.
  A `contradiction` IS BETWEEN SOURCES OF EQUAL POWER (the client,
  2026-10-22: "a weaker one departing from a stronger one has its own page,
  סתירה in finding means equal power"): a document against itself, or two of
  the same rank (two circulars). A weaker source departing from a stronger
  one — a circular from the agreement or the letter it carries out, an
  answer on the site from the takanon, the takanon or a table its site
  publishes from a circular or an agreement — is a card on מקורות סותרים (`data/contradictions.json`, the
  groups in `contradictions.CROSS_RANK`). The finding that records it stays in
  the register, its `#ASSERT` the card's evidence, and is shown on its card
  only: the findings page, its counts and the rows' flags leave it out
  (`contradictions.homes`).
  AN EDGE CASE IS A FINDING ONLY WHEN IT EXPOSES A FLAW (the client,
  2026-10-21, MMS-534: "only interesting מקרי קצה should appear in findings,
  otherwise it isn't a finding"): stretched to an input the text did not
  picture, the rules give a result it plainly did not intend (no cap where
  one is expected, an absurd amount) or a result two instruments dispute.
  An edge case the text answers on purpose — an explicit cap, a stated
  limit — is an `#ASSERT` in the section's file and not a finding, and so is
  one no outcome turns on: an `edge-case` graded `low` is refused. One flaw
  is one row: a further input showing the same flaw goes into that row's
  body and `trace`, not a row of its own. An edge case carries `trace`, the
  L4 expressions the site runs to show how the rules compute it.
  A CLIFF IS A REVERSAL: MORE WORK, LESS PAY (the client, 2026-11-18,
  MMS-780: "can you add a new class of cliff findings?", then "only
  reversals are interesting"). One unit more of an input that otherwise
  earns more — an hour, a class, a share of a position, a day of work —
  crosses a threshold and lowers the pay, so doing less pays more. A step
  that is merely large in the expected direction (a gate that opens, a
  band that pays more, a benefit lost for using more of it) is not a cliff,
  however steep. Unlike an edge case, a cliff is a finding even where the
  text draws the threshold on purpose, because what it records is the
  consequence. It names both sides: its `evidence` asserts the pay one
  unit apart, the larger input paid less, and its `trace` computes both,
  so the site shows the step. One no outcome turns on is refused (`low`);
  one the status quo applies as written is `medium`. One threshold is one
  row; a reversal an earlier finding already records stays in that row.
  A PERVERSE INCENTIVE IS THE WIDER CLASS (the client, 2026-11-18, MMS-783:
  "a cliff is just one kind of a perverse incentive", and "yes" to filing
  the sick-day balance): a rule whose rational response, by the teacher or
  the employer, works against the rule's own purpose or against good
  teaching, where no reversal makes it a cliff. A benefit lost for using
  more of it is one: past the line, what is left is free to use. It names
  the response it rewards and both sides of the step that rewards it: its
  `evidence` asserts the results at the points that make the response pay,
  and its `trace` computes them. One no outcome turns on is refused
  (`low`); one the status quo applies as written is `medium`. A reversal is
  filed as a `cliff`, never as both.
  A CIRCULAR THAT PAYS MORE THAN ITS AGREEMENT IS NOT FILED (the client,
  2026-11-21, MMS-791: "Stay", to whether such departures go on the site or
  stay in the differential-testing report, which was ranked by what each
  departure helps teachers claim). A published finding that a circular pays
  more than the agreement it carries out only argues for paying less. Such a
  departure is recorded in its Linear issue and is not a finding or a card.
  Cards filed before this decision stay as they are.
- `stage` — what CAUGHT it: `writing` (the text cannot be written as it
  stands), `compiling`, `examples` (the rules contradict a worked example or
  table the text itself states), `verification`. The tool's message is the
  evidence, not the category.
- `severity` — the flaw's REAL-WORLD impact (the client, 2026-10-20,
  MMS-506: "if a mistake won't tickle a court then it isn't severe";
  "high = court will most likely rule to change the status quo"). The status
  quo is how the ministry applies the text, as its own documents in the
  corpus record it — circulars, joining circulars, later instruments; never
  a payslip. `high`: money, eligibility or a right turns on it and a court
  would most likely rule against the status quo (typically a circular
  applying a reading the governing agreement does not support); `medium`:
  money or a right is touched but the status quo would most likely stand, or
  it is a toss-up, or it touches a procedure; `low`: no outcome turns on it.
  `severity_why` names the status quo and says why, in one Hebrew line. The
  findings page shows them as a meter and a filter.
  PAYSLIPS ARE EVIDENCE OF THE STATUS QUO FOR THE GRADE ONLY (the client,
  2026-10-20: "allow payslips for severity grading"; the corpus repo's
  decision 17). They never change an encoding or a reading — the law-only
  rule above stands for those — and a `severity_why` that rests on them says
  what is paid in general terms, never a name, an identity number, a
  person's amount or month.
- `title`, `body` and `reading` are written in HEBREW; an L4 identifier
  inside them stays in backticks, in English, and the site isolates it.
- `keys` — the rows it is about; `title` — one line; `body`; `quote` — the
  Hebrew words at issue, verbatim from the corpus;
  `reading` — the reading the encoding adopts to get past it;
  `depends_on` — earlier findings whose readings this one assumes;
  `read_by` and `review` (`unreviewed` until the lawyer has seen it): a
  finding is a legal reading and says whose.
- `l4` + `evidence` — a boolean in the section's file that is TRUE while
  the defect is in the text, asserted there with `#ASSERT`. It passes while
  the text is wrong; if the text is ever corrected the build goes red and
  the finding is stale, which is the point.

**Every ambiguity's reading follows a convention** (the client, 2026-10-14,
MMS-485: "all ambiguities decisions should follow a convention"). The
conventions are `conventions.toml`, published as the site's "מוסכמות" page: one
row per choice the text leaves to the encoding (how a figure is rounded when
the text names no rounding, whether a period's last day is in it, which of
two provisions prevails), each naming the L4 rules that apply it. A finding
of kind `ambiguity` names the one its reading applies in `convention`; a
reading decided case by case is refused by the tests. A new kind of question
gets a new convention, written generally enough to decide the next case, and
a reading that departs from one is either brought into line or recorded as
that convention's exception with its reason.

**A question waiting on the lawyer gets a pick here** (the client,
2026-10-17; the corpus repo's standing decision 16). A legal reading put to
Zvika — a misquoted amendment, two same-day wordings, a misprinted year — is
not left open: the pick is a convention carrying `lawyer = "<the issue that
asks him>"` and the corpus places that apply it (`corpus`). The page lists
every such pick under "לעיון עורך הדין"; he reviews them there and may revert
any of them.

Three rules (MMS-415): nothing is fixed quietly to make the code compile —
every choice the text does not make is a finding with its reading; a later
finding names the readings it depends on; and the page shows the LAW's
flaws, one row per flaw, never our own L4 mistakes (those are bugs, fixed in
the L4). A corpus sic is not a finding.

The build also publishes `index.json` — a row per L4 segment with its file,
lines, names and corpus addresses `<akn path without .xml>#<eId>` — for the
corpus reader (MMS-414).

## Checks — run before every push

```
make l4        # tools/l4run.py: l4 run + l4 render on every file (needs `l4`)
make site      # tools/build_site.py (its pages: tools/pages/) → build/site/
make hunt      # tools/hunt.py: lts, explore, verify, prove (z3), coverage and
               # TLC over every file; tests/test_hunt.py holds what each
               # file finds to data/hunt-record.json (MMS-807)
make graphs    # tools/graphs.py: every collection's rules as one graph, and
               # the rules two collections share compared with
               # data/graph-pairs.json (below)
make test      # tools/run_tests.py: the suite, a test class per process
               # (make test-serial: python3 -m unittest discover -s tests)
make roots     # only the roots and their tests
```

`make l4` compiles each file against build/l4-lean/, its imports with their
`#ASSERT`/`#EVAL`/`#TRACE` lines blanked (`tools/l4run.py`'s LEAN,
2026-12-11, MMS-812): `l4 run` reports only the directives of the file it
is given, but evaluates every import's, and each module's own run reports
them. The outputs are the same byte for byte, in about half the time on the
heavy files (root-tests 666 s to 378). A file that fails there is run again
against l4/, so a failure reads as the real tree has it; `L4_LEAN=off`
turns it off. A module checked through its tests file (`tested_through`)
carries no directive of its own: its tests file's run would evaluate it
and report nothing, a FALSE one included, so `make l4` refuses one.

`make graphs` explores every rule (an obligation, a permission or a
prohibition) of every collection with `l4 explore`, joins each collection's
rules in one graph (build/graphs/index.html shows any two side by side), and
compares the rules two documents share, from one state, position by position
(the client, 2027-01-01). Which rules are the same rule is a reading, and is
data: `data/graph-pairs.json` holds each pair, the words the two share, the
verdict on a difference and why, and the difference itself as `python3
tools/graphs.py --record` writes it. It is red only on something nobody has
read: a pair that differs with no verdict, a recorded difference that
changed or went away, a pair whose rule is gone. Answer it by reading both
texts: correct the L4 where it is wrong, or set the verdict and its `why`;
then `--record`, in the commit that changed the rule. A pair whose verdict is
`our L4 is wrong` is a bug waiting for its fix, never a finding. Its workflow
(`.github/workflows/graphs.yml`) keeps each module's graphs, so a push
explores only what it touched; no deploy waits on it.

`make l4` and the deploy check the roots and their tests with every other
file (since the pin moved to l4-ide unstable, 2026-10-22; they were checked
on demand while a root cost ~21 GB and 25 minutes). `L4_ROOTS=skip make l4`
leaves them out of one local run; nothing that skips them holds the gate.

`l4 run` must report ok for every file: no type errors, every `#ASSERT`
true, and no compiler warning about the file — a warning is refused like an
error, because the one the tree carried ("AND and OR operators appear at the
same indentation level") is a grouping the reader cannot see.
`tools/layout_lint.py` (run by the suite) refuses three more shapes the
compiler accepts silently: a continuation line that regroups arithmetic, a
NOT that runs on into AND/OR, and a bare `N%` as a function's argument,
which the pinned compiler reads as `(the call)%` (MMS-510) — write `(N%)`. Look at the rendered pages (desktop and phone width) for any change
that alters what a page looks like — a passing test is not a look.

The compiler is l4-ide at the revision in `toolchain/L4_COMMIT`, installed by
`toolchain/fetch-l4.sh` from legalese/l4-ide-unstable-releases (MMS-558;
named legalese/prereleases until 19.12.2026), Legalese's shelf
of standalone builds from `unstable` (the client, 2026-10-24: "a recent
unstable binary which will run much cooler"). `toolchain/L4_SHELF` names the
release and pins each archive's sha256; the script refuses a release that is
not a build of the pin, an archive whose hash differs, or a platform the
shelf does not build (linux-x64 and darwin-arm64 are), and never falls back
to another build. It takes the archive from the first source that has it
with the pinned hash (MMS-918): the cache CI keeps by `L4_SHELF`'s hash,
this repository's release `l4-<tag>` (copied from the shelf by
`.github/workflows/l4-mirror.yml` whenever the pin moves), then the shelf,
so the shelf renaming or dropping a release no longer stops CI. The shelf's linux-x64 builds from 20.11.2026 on link
glibc 2.43 (MMS-803): CI runs them on ubuntu-26.04, and an older Linux
(this repository's ubuntu-24.04 containers, glibc 2.39) builds the pin
from source with `toolchain/build-l4.sh` instead, which needs `libgmp-dev`
and `zlib1g-dev`. The darwin-arm64 build is a native arm64 binary linking
only system libraries (the shelf smoke-tests it on macOS), which replaces
running the Linux `l4` in Docker under x86 emulation. Bumping the pin is a deliberate change: the shelf needs
a release at the new commit (cut by Legalese, `prerelease.yml`), then new
lines in `L4_SHELF`; rebuild the wasm, re-run everything, read the diff of
`build/l4/`. `toolchain/build-l4.sh` builds a commit from source for an
experiment the shelf has no release for (`measure-compiler.yml`). Both pins
are l4-ide `unstable` (the client, 2026-10-22: "we should always use
unstable"): `L4_COMMIT` joined `L4_WASM_COMMIT` at c9a3fe3, and the two are
kept equal, but for the wasm's staying at 3428b30 while the CLI is at a3aa5e1
(MMS-997): a newer build of it waits for a release (MMS-958). c9a3fe3 is the commit MMS-551 measured (the root in ~40 s and
~1 GB, against ~25 min and ~27 GB at the old pin). The shelf ships no wasm:
`toolchain/build-wasm.sh` builds it at `L4_WASM_COMMIT` with
`toolchain/wasm-trace.patch`, on x86_64 Linux (MMS-622's build) or in an
arm64 Linux container on a Mac; `BUILD.toml` pins the patch and the hashes.

## Documentation discipline

The same-commit rule from the corpus repo applies: a change to an encoding
that changes a finding, a coverage count or a page updates every place that
states the old fact in the same commit. Do not write counts into prose; the
coverage page computes them.

## Pacing (the client, 2026-11-12)

"You can do as many agents at a time you want when using opus 5.5 medium":
agents run on Opus 5.5 at medium effort may run in any number. An agent on
another model or effort keeps the earlier rule (2026-10-07): at most two at
a time, because twelve encoders launched at once spent the shared usage
limit within minutes, twice. What still serialises a fan-out is the
repository, not the count: every agent works in its own worktree, takes the
shared heavy-check lock for `make l4`, `make site` and `make test`, rebases
on main and re-runs `tools/modules.py --write` and the exact ratchets before
it pushes, and two agents never encode the same document.

