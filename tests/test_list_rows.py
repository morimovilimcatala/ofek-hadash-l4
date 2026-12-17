"""A bulleted list is read as the paragraphs it was (MMS-906).

The corpus wraps a run of paragraphs that open with a bullet ("• בשנת
הלימודים תשע"ב: 30 (שעות)") in a <blockList>, an <item> per line. Neither
carries an eId, so the reader walks through them and each line stays the
paragraph row it was, with its key; and where a whole clause is one row (a
quoted clause inside an amending sentence), the layout around the items is
not read as words, so its lines are one space apart, as before.
"""
from __future__ import annotations

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import akn  # noqa: E402

NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def rows(body: str):
    sec = ET.fromstring(f'<hcontainer xmlns="{NS}" eId="art_1">{body}</hcontainer>')
    return [(r.key, r.text) for r in akn.section_rows(sec, {})]


PLAIN = ("<content>\n  <p>לגבי כל מורה-</p>\n  <p>• א</p>\n  <p>• ב</p>\n"
         "  <p>הערה</p>\n</content>")
LISTED = ("<content>\n  <p>לגבי כל מורה-</p>\n  <blockList>\n    <item>\n"
          "      <p>• א</p>\n    </item>\n    <item>\n      <p>• ב</p>\n"
          "    </item>\n  </blockList>\n  <p>הערה</p>\n</content>")


class AListIsTheParagraphsItWas(unittest.TestCase):
    def test_the_same_rows_either_way(self):
        self.assertEqual(rows(PLAIN), rows(LISTED))
        self.assertEqual([k for k, _ in rows(LISTED)],
                         ["art_1/p1", "art_1/p2", "art_1/p3", "art_1/p4"])

    def test_one_space_between_lines_in_one_row(self):
        quote = ('<content><p>במקום סעיף 9 יבוא: <mod><quotedStructure '
                 'startQuote="&quot;" endQuote="&quot;">{}</quotedStructure>'
                 '</mod></p></content>')
        self.assertEqual(rows(quote.format(PLAIN)), rows(quote.format(LISTED)))
        text = rows(quote.format(LISTED))[0][1]
        self.assertIn("מורה- • א • ב הערה", text)


if __name__ == "__main__":
    unittest.main()
