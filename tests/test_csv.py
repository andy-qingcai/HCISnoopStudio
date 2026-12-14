import csv
import os
import tempfile
import unittest

from hci_analyzer.infrastructure.export.csv_exporter import CsvExporter


class CsvExporterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "out.csv")

    def tearDown(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_escaping_and_roundtrip(self):
        rows = [
            ("1", "a,b", 'quote "here"'),
            ("2", "line\nbreak", "plain"),
        ]
        result = CsvExporter().export(self.path, ["a", "b", "c"], rows)
        self.assertEqual(result.rows, 2)
        with open(self.path, "r", encoding="utf-8", newline="") as handle:
            parsed = list(csv.reader(handle))
        self.assertEqual(parsed[1], ["1", "a,b", 'quote "here"'])
        self.assertEqual(parsed[2], ["2", "line\nbreak", "plain"])

    def test_bom(self):
        CsvExporter(bom=True).export(self.path, ["a"], [("1",)])
        with open(self.path, "rb") as handle:
            self.assertTrue(handle.read(3) == b"\xef\xbb\xbf")

    def test_cancel_removes_partial_and_keeps_existing(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("old")
        exporter = CsvExporter(progress_every=2)
        result = exporter.export(
            self.path, ["a"], (("1",), ("2",), ("3",)),
            cancelled=lambda: True)
        self.assertTrue(result.cancelled)
        with open(self.path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "old")
        self.assertFalse(os.path.exists(self.path + ".part"))


if __name__ == "__main__":
    unittest.main()
