import tempfile
import unittest
from pathlib import Path

from src.rpclat import (
    Endpoint,
    ProbeResult,
    load_endpoints,
    open_history,
    parse_endpoints,
    recent_runs,
    save_run,
)


class ParseEndpointsTest(unittest.TestCase):
    def test_named_endpoint(self):
        endpoints = parse_endpoints("local http://127.0.0.1:8545\n")
        self.assertEqual(
            endpoints, [Endpoint(name="local", url="http://127.0.0.1:8545")]
        )

    def test_bare_url_becomes_its_own_name(self):
        endpoints = parse_endpoints("http://127.0.0.1:8545\n")
        self.assertEqual(len(endpoints), 1)
        self.assertEqual(endpoints[0].name, "http://127.0.0.1:8545")

    def test_comments_and_blank_lines_skipped(self):
        text = "# primary nodes\n\n   \nbackup http://10.0.0.5:8545\n"
        self.assertEqual([item.name for item in parse_endpoints(text)], ["backup"])

    def test_duplicate_names_rejected(self):
        with self.assertRaises(ValueError):
            parse_endpoints("node http://a\nnode http://b\n")

    def test_extra_columns_rejected(self):
        with self.assertRaises(ValueError):
            parse_endpoints("node http://a trailing\n")


class LoadEndpointsTest(unittest.TestCase):
    def test_reads_file_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("alpha http://127.0.0.1:8545\n", encoding="utf-8")
            self.assertEqual(load_endpoints(path)[0].name, "alpha")

    def test_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(OSError):
                load_endpoints(Path(tmp) / "missing.txt")


class HistoryTest(unittest.TestCase):
    def test_save_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            connection = open_history(Path(tmp) / "history.sqlite")
            results = [
                ProbeResult(
                    name="a",
                    url="http://a",
                    ok=True,
                    latencies_ms=[4.0, 6.0],
                    block_number=10,
                    block_age_s=3.5,
                ),
                ProbeResult(name="b", url="http://b", ok=False, error="timed out"),
            ]
            written = save_run(
                connection, results, created_at="2024-05-01T00:00:00+00:00"
            )
            rows = recent_runs(connection)
            connection.close()
            self.assertEqual(written, 2)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0][1], "b")
            self.assertEqual(rows[1][2], 1)
            self.assertEqual(rows[1][3], 5.0)
