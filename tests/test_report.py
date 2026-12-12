import json
import unittest

from src.rpclat import ProbeResult, format_ms, format_report, result_to_dict


class FormatMsTest(unittest.TestCase):
    def test_none_renders_dash(self):
        self.assertEqual(format_ms(None), "-")

    def test_rounds_to_one_decimal(self):
        self.assertEqual(format_ms(4.26), "4.3")


class FormatReportTest(unittest.TestCase):
    def test_header_lists_columns(self):
        report = format_report(
            [ProbeResult(name="a", url="http://a", ok=True, latencies_ms=[5.0])]
        )
        header = report.splitlines()[0]
        self.assertIn("endpoint", header)
        self.assertIn("median", header)
        self.assertIn("age_s", header)

    def test_failed_endpoint_listed(self):
        report = format_report(
            [ProbeResult(name="bad", url="http://bad", error="connection refused")]
        )
        self.assertIn("bad: connection refused", report)

    def test_no_failure_section_when_all_ok(self):
        report = format_report(
            [ProbeResult(name="a", url="http://a", ok=True, latencies_ms=[2.0])]
        )
        self.assertNotIn("failures", report)


class ResultToDictTest(unittest.TestCase):
    def test_serializable(self):
        payload = result_to_dict(
            ProbeResult(name="a", url="http://a", ok=True, latencies_ms=[1.0, 3.0])
        )
        decoded = json.loads(json.dumps(payload))
        self.assertEqual(decoded["median_ms"], 2.0)
        self.assertEqual(decoded["max_ms"], 3.0)
        self.assertEqual(decoded["latencies_ms"], [1.0, 3.0])
