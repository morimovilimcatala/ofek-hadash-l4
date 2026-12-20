"""How a source is cut into segments, and how L4's own rendering is shown.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import subprocess
import tempfile
import tomllib
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import akn      # noqa: E402
import l4src    # noqa: E402
import build_site as site_mod  # noqa: E402


class Segmenter(unittest.TestCase):
    def parse(self, text: str) -> l4src.Source:
        with tempfile.NamedTemporaryFile("w", suffix=".l4", delete=False, encoding="utf-8") as fh:
            fh.write(text)
        return l4src.parse(Path(fh.name))

    def test_lead_comments_join_the_rule_they_head(self):
        src = self.parse("IMPORT prelude\n\n§§ `2`\n-- the days table\n@ref akn:A\nx MEANS 1\n\n"
                         "-- akn:B NOT A RULE: sources\n")
        a, b = src.segments
        self.assertEqual((a.keys, a.start, a.end), (["A"], 3, 6))
        self.assertFalse(a.note_only)
        self.assertEqual((b.keys, b.note_only), (["B"], True))
        self.assertEqual(src.preamble, (1, 3))

    def test_a_heading_above_a_blank_line_heads_the_rule_below(self):
        src = self.parse("@ref akn:A\nx MEANS 1\n\n§§ `2`\n\n@ref akn:B\ny MEANS 2\n")
        a, b = src.segments
        self.assertEqual((a.start, a.end), (1, 2))
        self.assertEqual(b.start, 4)

    def test_a_note_does_not_lend_its_continuation_to_the_next(self):
        src = self.parse("-- akn:A first\n-- still A\n-- akn:B second\n")
        self.assertEqual([s.keys for s in src.segments], [["A"], ["B"]])
        self.assertEqual(src.segments[0].end, 2)

    def test_code_after_a_note_is_not_the_notes(self):
        src = self.parse("-- akn:A sources\n\n`example` MEANS 1\n#ASSERT `example` EQUALS 1\n")
        note, rest = src.segments
        self.assertEqual((note.keys, note.note_only, note.end), (["A"], True, 1))
        self.assertEqual((rest.keys, rest.start), ([], 3))

    def test_a_heading_ends_the_rule_above_it(self):
        src = self.parse("@ref akn:A\nx MEANS 1\n\n§§ `next`\n\nhelper MEANS 2\n")
        rule, shared = src.segments
        self.assertEqual((rule.keys, rule.end), (["A"], 2))
        self.assertEqual((shared.keys, shared.start), ([], 4))

    def test_a_heading_is_not_part_of_the_note_below_it(self):
        src = self.parse("§ `Circular 9`\n\n-- akn:A The letterhead; no rule.\n")
        self.assertEqual(src.segments[0].note, "The letterhead; no rule.")

    def test_one_marker_may_cite_several_keys(self):
        src = self.parse("@ref akn:A akn:B__x\ny MEANS 2\n")
        self.assertEqual(src.segments[0].keys, ["A", "B__x"])


class RenderPageHeadings(unittest.TestCase):
    """`l4 render` numbers its headings by their order in the file; the
    render page drops that count, which reads as the corpus's numbering."""

    def test_the_renderer_ordinal_is_dropped(self):
        got = site_mod.without_render_ordinals(
            '<h2 id="sec_3" class="section">§ 3  1 עובדים קיימים</h2>'
            '<h2 id="sec_1" class="section">§ 1  Interpretation</h2>')
        self.assertEqual(got, '<h2 id="sec_3" class="section">1 עובדים קיימים</h2>'
                              '<h2 id="sec_1" class="section">Interpretation</h2>')

    def test_a_section_sign_in_prose_is_kept(self):
        prose = '<p>under § 3 of the agreement</p>'
        self.assertEqual(site_mod.without_render_ordinals(prose), prose)


class RenderedClauseMatching(unittest.TestCase):
    """A segment's prose view is the `l4 render` clause of each name it
    declares, found by name (MMS-926): a name holding a `"` is printed with
    &quot;, and a function's term carries its parameters."""

    RENDER = ('<ol class="clauses">'
              '<li class="clause rule"><span class="term">May join for התשפ&quot;ה</span> if x.</li>'
              '<li class="clause rule"><span class="term">Days from circular תשפ&quot;ה/1 to [d]</span> equals d.</li>'
              '<li class="clause rule"><span class="term">The work week of [e]</span> is w.</li>'
              '<li class="clause rule"><span class="term">The work week of the agreement</span> is v.</li>'
              '</ol>')

    def setUp(self):
        from pages import model
        self.model = model
        self.clauses = model._Clauses(self.RENDER).out

    def find(self, name: str, names: set[str]) -> list[str]:
        return self.model.clauses_named(self.clauses, names, self.model._norm(name))

    def test_a_name_with_a_quote_meets_its_clause(self):
        names = {self.model._norm('may join for התשפ"ה')}
        self.assertEqual(len(self.find('may join for התשפ"ה', names)), 1)

    def test_a_term_with_parameters_is_its_function_s(self):
        names = {self.model._norm('days from circular תשפ"ה/1 to')}
        got = self.find('days from circular תשפ"ה/1 to', names)
        self.assertEqual(len(got), 1)
        self.assertIn("equals d", got[0])

    def test_another_declaration_s_whole_name_is_not_taken(self):
        names = {self.model._norm("the work week of"), self.model._norm("the work week of the agreement")}
        got = self.find("the work week of", names)
        self.assertEqual(len(got), 1)
        self.assertIn("is w", got[0])


if __name__ == "__main__":
    unittest.main()
