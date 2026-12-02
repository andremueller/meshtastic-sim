"""Tests for the command-line interface and JSON report contract."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from meshtastic_sim.cli import main
from meshtastic_sim.simulation import MODEL_INFO

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "wangen-ulm.json"


def run(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def test_json_report(self):
        code, stdout, stderr = run([str(EXAMPLE), "--json"])

        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        report = json.loads(stdout)
        self.assertEqual(report["model"], MODEL_INFO)
        self.assertEqual(len(report["links"]), 6)
        self.assertTrue(all(link["connected"] for link in report["links"]))
        self.assertEqual(report["clusters"], [["relay-mid", "ulm", "wangen"]])
        self.assertEqual(
            set(report["reachability"]), {"wangen", "relay-mid", "ulm"}
        )
        for destinations in report["reachability"].values():
            self.assertEqual(len(destinations), 2)
            self.assertEqual(set(destinations.values()), {0})

    def test_text_output_with_source(self):
        code, stdout, stderr = run([str(EXAMPLE), "--source", "wangen"])

        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn("free-space", stdout)
        self.assertIn("wangen", stdout)
        self.assertIn("ulm", stdout)
        self.assertIn("Reachable from wangen", stdout)
        self.assertIn("relay-mid: 0 relay(s)", stdout)
        self.assertIn("ulm: 0 relay(s)", stdout)

    def test_html_report_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.html"
            code, stdout, stderr = run(
                [str(EXAMPLE), "--html", str(target), "--source", "wangen"]
            )

            self.assertEqual(code, 0)
            self.assertEqual(stdout, "")
            self.assertEqual(stderr, "")
            content = target.read_text(encoding="utf-8")
            self.assertIn('id="scenario-data"', content)
            self.assertIn("wangen", content)

    def test_html_and_json_conflict(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                main([str(EXAMPLE), "--json", "--html", "report.html"])
        self.assertEqual(caught.exception.code, 2)

    def test_html_unwritable_path(self):
        code, _, stderr = run([str(EXAMPLE), "--html", "/nonexistent/report.html"])

        self.assertEqual(code, 2)
        self.assertTrue(stderr.startswith("error: cannot write "))

    def test_unknown_source(self):
        code, _, stderr = run([str(EXAMPLE), "--source", "nowhere"])

        self.assertEqual(code, 2)
        self.assertIn("unknown source node", stderr)

    def test_json_and_source_conflict(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                main([str(EXAMPLE), "--json", "--source", "wangen"])
        self.assertEqual(caught.exception.code, 2)

    def test_missing_scenario_file(self):
        code, _, stderr = run(["/nonexistent/scenario.json"])

        self.assertEqual(code, 2)
        self.assertTrue(stderr.startswith("error: "))


if __name__ == "__main__":
    unittest.main()
