"""R29 reading an Abridged Prospectus. Every company and figure here is made up."""
from decimal import Decimal
import json
import unittest
from unittest import mock

from ai_trading_report_card import ipo_pdf
from ai_trading_report_card.browser import check_ipo, read_ipo_pdf
from ai_trading_report_card.contracts import InputError
from ai_trading_report_card.ipo_pdf import read_pages
from ai_trading_report_card.webapp import App

HEAD = """Summary of restated financial information (₹ in million, unless stated)
Particulars Three months ended June 30, 2026 March 31, 2026 March 31, 2025 March 31, 2024
"""
TABLE = """Net Worth(1) 790.00 750.00 600.00 500.00
Revenue from operations 310.00 1,200.00 900.00 800.00
Restated profit/(loss) after tax for the
period/year
40.00 150.00 100.00 (20.00)
Return on Net Worth (%) 5.06 20.00 16.67 (4.00)
Total borrowings(3) 280.00 300.00 200.00 150.00
Net cash flow generated from/
(used in) operating activities
(12.00) (45.00) 60.00 10.00
Return on Capital
Employed (ROCE)(4) (%) 6.10 22.50 18.00 9.00
"""


def values(read):
    return {name: str(item["value"].normalize()) if item["value"] % 10 else str(int(item["value"])) for name, item in read["figures"].items()}


def pdf(pages):
    """A tiny PDF with one text line per row."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        rows = b"".join(b"(" + line.replace("(", "\\(").replace(")", "\\)").encode("latin-1") + b") Tj T*\n" for line in text.splitlines())
        stream = b"BT /F1 10 Tf 12 TL 40 800 Td\n" + rows + b"ET"
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 850] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % len(objects))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % kid for kid in kids))
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % at for at in offsets)
    return out + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, start)


PLAIN = (HEAD + TABLE).replace("₹", "INR")


class ReadTests(unittest.TestCase):
    def test_latest_full_year_in_crore(self):
        """₹ million / 10 = ₹ crore. The part-year column is skipped: revenue 1,200 -> 120, cash (45) -> -4.5."""
        read = read_pages(["Cover", HEAD + TABLE])
        self.assertEqual(values(read), {"revenue": "120", "revenue_before": "90", "profit": "15", "profit_before": "10",
                                        "cash": "-4.5", "net_worth": "75", "debt": "30", "roce": "22.5"})
        self.assertEqual({item["page"] for item in read["figures"].values()}, {2})
        self.assertEqual((read["year"], read["missing"]), (2026, {}))

    def test_two_part_year_columns_in_lakh(self):
        """₹ lakh / 100 = ₹ crore, and the full year is the third column."""
        text = """(₹ in lakhs)
For the six months ended September 30, 2026 September 30, 2025 March 31, 2026 March 31, 2025 March 31, 2024
Net worth 9,000.00 7,000.00 8,000.00 6,000.00 5,000.00
Total borrowings 2,000.00 1,900.00 1,600.00 1,500.00 1,400.00
Profit after tax 500.00 400.00 1,000.00 N.A. 700.00
"""
        read = read_pages([text])
        self.assertEqual(values(read), {"net_worth": "80", "debt": "16", "profit": "10"})
        self.assertEqual(read["missing"]["revenue"], "not found")

    def test_doubtful_figures_are_left_out(self):
        other = HEAD + "Revenue from operations 310.00 1,250.00 900.00 800.00\n"
        read = read_pages([HEAD + TABLE, other])
        self.assertNotIn("revenue", read["figures"])
        self.assertNotIn("revenue_before", read["figures"])
        self.assertEqual(read["missing"]["revenue"], "shown with different values")
        # 150/750 is 20%. If the document says 35%, a column or row was misread.
        read = read_pages([HEAD + TABLE.replace("5.06 20.00", "5.06 35.00")])
        self.assertEqual(set(read["missing"]), {"profit", "net_worth"})
        read = read_pages([(HEAD + TABLE).replace("(₹ in million, unless stated)", "")])
        self.assertEqual(read["missing"]["revenue"], "unit not clear")
        self.assertEqual(set(read["figures"]), {"roce"})

    def test_sentences_percentages_and_margins_are_not_figures(self):
        noise = """Revenue from operations 25.83% 99.10% 98.00% 97.00%
Revenue from operations was 1.00 2.00 3.00 4.00 in these periods
Profit after tax margin 1.00 2.00 3.00 4.00
Current
Borrowings 1.00 2.00 3.00 4.00
"""
        self.assertEqual(values(read_pages([HEAD + noise, HEAD + TABLE])), values(read_pages(["", HEAD + TABLE])))

    def test_unknown_layouts_are_refused(self):
        reverse = HEAD.replace("March 31, 2026 March 31, 2025 March 31, 2024", "March 31, 2024 March 31, 2025 March 31, 2026")
        with self.assertRaisesRegex(InputError, "order the reader does not know"):
            read_pages([reverse + TABLE])
        with self.assertRaisesRegex(InputError, "financial table was not found"):
            read_pages(["A letter about something else"])


class FileTests(unittest.TestCase):
    def read(self, data):
        reply = read_ipo_pdf(data)
        self.assertTrue(reply["ok"], reply.get("error"))
        return json.loads(reply["files"]["ipo-pdf.json"])

    def test_pdf_to_notes(self):
        read = self.read(pdf(["Cover page", PLAIN]))
        found = {item["name"]: item["value"] for item in read["figures"]}
        self.assertEqual(found, {"revenue": "120", "revenue_before": "90", "profit": "15", "profit_before": "10", "cash": "-4.5",
                                 "net_worth": "75", "debt": "30", "roce": "22.5"})
        self.assertIn("ended March 2026", read["notes"][0])
        form = {**found, "price": "100", "lot": "100", "board": "mainboard", "broker": "groww", "pdf_figures": json.dumps(read["figures"])}
        notes = json.loads(check_ipo(form)["files"]["ipo-notes.json"])
        points = {p["id"]: p for p in notes["points"]}
        self.assertEqual({points[k]["where"] for k in ("revenue", "profit", "cash", "returns", "debt")}, {"your PDF, page 2"})
        self.assertIn("grew 33%", points["revenue"]["text"])
        self.assertIn("0.40 times", points["debt"]["text"])
        self.assertIn("read from your PDF", notes["disclosures"][0])
        # A figure the person changes no longer points to the PDF.
        notes = json.loads(check_ipo({**form, "debt": "31"})["files"]["ipo-notes.json"])
        self.assertEqual({p["id"]: p["where"] for p in notes["points"]}["debt"], "Financial Indebtedness")
        self.assertIn("Choose the PDF again", check_ipo({**form, "pdf_figures": "[1]"})["error"])

    def test_wrong_files(self):
        for data, part in ((b"", "not a PDF"), (b"name,price", "not a PDF"), (b"%PDF-1.4 broken", "could not be read"),
                           (pdf(["x"] * 81), "looks like the full RHP"), (pdf(["Hello"]), "financial table was not found")):
            reply = read_ipo_pdf(data)
            self.assertFalse(reply["ok"])
            self.assertIn(part, reply["error"])
        with mock.patch.object(ipo_pdf, "MAX_BYTES", 10):
            self.assertIn("over 20 MB", read_ipo_pdf(pdf(["x"]))["error"])

    def test_altered_reader_is_refused(self):
        with mock.patch.dict("sys.modules"), mock.patch.object(ipo_pdf, "WHEEL_SHA256", "0" * 64):
            __import__("sys").modules.pop("pypdf", None)
            self.assertIn("has been changed", read_ipo_pdf(pdf([PLAIN]))["error"])

    def test_local_app(self):
        app = App(port=8765)
        mark = b"--b\r\nContent-Disposition: form-data; name="
        body = mark + b'"form_token"\r\n\r\n' + app.form_token.encode() + b"\r\n" + mark + b'"orders"; filename="orders"\r\n\r\n' + pdf([PLAIN]) + b"\r\n--b--\r\n"
        reply = app.handle("POST", "/guided/ipo-pdf", {"Host": "127.0.0.1:8765", "Content-Type": "multipart/form-data; boundary=b"}, body)
        self.assertEqual(reply[0], 200)
        self.assertTrue(json.loads(reply[2])["ok"], reply[2])


if __name__ == "__main__":
    unittest.main()
