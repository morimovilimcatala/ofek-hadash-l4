"""A table's title is read as the paragraph it was (MMS-900).

The corpus moves a paragraph that titles the table under it ("טבלת השכר
למורים בעלי תואר MA …") into the table's own <caption>. The reader keeps it
the row it was: a paragraph row, numbered among its holder's paragraphs
where it stood, before the table's row. So no `/pN` key the encoding cites
moves when the corpus makes the change.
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
    sec = ET.fromstring(f'<hcontainer xmlns="{NS}" eId="att_1__hc_1">{body}</hcontainer>')
    return [(r.key, r.text) for r in akn.section_rows(sec, {})]


TABLE = "<tr><td><p>1</p></td></tr>"


class ACaptionIsTheParagraphItWas(unittest.TestCase):
    def test_the_same_rows_either_way(self):
        before = rows(f"<p>נספח א'2</p><p>טבלת השכר</p><table>{TABLE}</table>"
                      "<p>הערה</p>")
        after = rows(f"<p>נספח א'2</p><table><caption>טבלת השכר</caption>{TABLE}"
                     "</table><p>הערה</p>")
        self.assertEqual(before, after)
        self.assertEqual([k for k, _ in after],
                         ["att_1__hc_1/p1", "att_1__hc_1/p2", "att_1__hc_1/t1",
                          "att_1__hc_1/p3"])

    def test_a_table_with_no_caption_adds_no_row(self):
        self.assertEqual([k for k, _ in rows(f"<table>{TABLE}</table>")],
                         ["att_1__hc_1/t1"])


if __name__ == "__main__":
    unittest.main()
