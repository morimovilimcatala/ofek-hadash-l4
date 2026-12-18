"""A printed table of contents is read as the rows it was (MMS-907).

The corpus turns a table of contents printed as a table of two columns, the
entry and its page, into a <toc>, a <tocItem> per entry, with the page as
the item's <inline name="tocPage">. The reader reads it as the table it was:
one row with the key it had, an entry and a page per line, so no citation of
it moves. A toc printed as lines, with no page apart, is a paragraph row per
entry.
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
    return [(r.key, r.text, r.cells) for r in akn.section_rows(sec, {})]


TABLE = ("<content>\n  <p>תוכן עניינים</p>\n  <table>\n    <tr>\n"
         "      <td>\n        <p><ref href=\"#att_1\">נספח א</ref> - מיפוי:</p>\n"
         "      </td>\n      <td>\n        <p>31</p>\n      </td>\n    </tr>\n"
         "    <tr>\n      <td>\n        <p>דוגמה 1 - מורה\n        </p>\n"
         "      </td>\n      <td>\n        <p>34</p>\n      </td>\n    </tr>\n"
         "  </table>\n  <p>הערה</p>\n</content>")
TOC = ("<content>\n  <p>תוכן עניינים</p>\n  <toc>\n"
       "    <tocItem href=\"#att_1\" level=\"1\"><ref href=\"#att_1\">נספח א</ref>"
       " - מיפוי: <inline name=\"tocPage\">31</inline></tocItem>\n"
       "    <tocItem href=\"#att_4\" level=\"2\">דוגמה 1 - מורה\n        "
       "<inline name=\"tocPage\">34</inline></tocItem>\n"
       "  </toc>\n  <p>הערה</p>\n</content>")


class ATocIsTheTableItWas(unittest.TestCase):
    def test_the_same_rows_either_way(self):
        self.assertEqual(rows(TABLE), rows(TOC))
        self.assertEqual([k for k, _, _ in rows(TOC)],
                         ["art_1/p1", "art_1/t1", "art_1/p2"])
        self.assertEqual(rows(TOC)[1][2],
                         [["נספח א - מיפוי:", "31"], ["דוגמה 1 - מורה", "34"]])

    def test_a_toc_of_lines_is_a_paragraph_per_entry(self):
        lines = ("<content><p>תוכן</p><toc><tocItem href=\"#a\" level=\"1\">"
                 "הגדרות 3. ....</tocItem><tocItem href=\"#b\" level=\"1\">"
                 "מקצועות החובה 4. ....</tocItem></toc></content>")
        self.assertEqual([(k, t) for k, t, _ in rows(lines)],
                         [("art_1/p1", "תוכן"), ("art_1/p2", "הגדרות 3. ...."),
                          ("art_1/p3", "מקצועות החובה 4. ....")])


if __name__ == "__main__":
    unittest.main()
