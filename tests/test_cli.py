import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.support.btsnoop_builder import BtsnoopBuilder, year0_us

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hci_cli_")
        base = year0_us(1_767_000_000.0)
        b = BtsnoopBuilder()
        b.le_connection_complete(base, 0x40, "AA:BB:CC:DD:EE:FF")
        for k in (50, 60, 70):
            b.att(base + k * 1000, 0x40, 4, 0x1B,
                  struct.pack("<H", 0x14) + bytes([1, k]), direction_tx=False)
        self.file = os.path.join(self.dir, "btsnoop_hci.log")
        b.write(self.file)

    def tearDown(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "hci_analyzer"] + list(args),
            cwd=ROOT, capture_output=True, text=True)

    def test_scan_json(self):
        proc = self.run_cli("scan", self.dir, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["file_count"], 1)
        self.assertEqual(data["files"][0]["kind"], "btsnoop")

    def test_query_json_and_time_filter(self):
        proc = self.run_cli("query", self.file, "--query", "att_handle:0x0014",
                            "--from", "+0.055s", "--to", "+0.065s", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["matched"], 1)
        self.assertEqual(data["rows"][0]["att_handle"], 0x0014)
        self.assertEqual(data["rows"][0]["att_handle_text"], "0x0014")
        self.assertEqual(data["rows"][0]["time_rel_ms"], 60.0)
        self.assertEqual(data["rows"][0]["subtype"],
                         "Handle Value Notification")

    def test_offset_limit_and_json_error(self):
        proc = self.run_cli("query", self.file,
                            "--query", "att_handle:0x0014",
                            "--offset", "1", "--limit", "1", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["offset"], 1)
        self.assertEqual(data["returned"], 1)
        self.assertEqual(data["next_offset"], 2)
        self.assertEqual(data["rows"][0]["time_rel_ms"], 60.0)

        bad = self.run_cli("query", self.file, "--query", "att_handl:1",
                           "--json")
        self.assertEqual(bad.returncode, 2)
        error = json.loads(bad.stdout)
        self.assertFalse(error["ok"])
        self.assertEqual(error["command"], "query")
        self.assertTrue(error["errors"])

    def test_export_time_and_fail_empty(self):
        out = os.path.join(self.dir, "out.csv")
        proc = self.run_cli("export", self.file, "--out", out,
                            "--query", "att_handle:0x0014",
                            "--from", "+0.055s", "--to", "+0.075s",
                            "--columns", "index,att_handle,delta_prev_group_ms",
                            "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["rows"], 2)
        with open(out, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(lines[0], "record,att_handle,delta_prev_group_ms")
        self.assertTrue(lines[2].endswith("10.000"))

        empty = self.run_cli("query", self.file, "--query", "uuid:ffff",
                             "--json", "--fail-empty")
        self.assertEqual(empty.returncode, 3, empty.stderr)

    def test_bad_path_exit_2(self):
        proc = self.run_cli("info", os.path.join(self.dir, "missing.log"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("error:", proc.stderr)

    def test_scan_missing_path(self):
        proc = self.run_cli("scan", os.path.join(self.dir, "missing"), "--json")
        self.assertEqual(proc.returncode, 2)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertTrue(data["errors"])

    def test_version(self):
        proc = self.run_cli("--version")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("hci_analyzer", proc.stdout)


if __name__ == "__main__":
    unittest.main()
