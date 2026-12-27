import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from helpers import ESTATE
import pdi_map

JOB = os.path.join(ESTATE, "jobs", "jb_load_stores.kjb")


def run(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = pdi_map.main(args)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_json_for_one_job(self):
        code, out, _ = run([JOB, "--format", "json"])
        self.assertEqual(code, 0)
        model = json.loads(out)
        self.assertEqual(model["roots"], ["jobs/jb_load_stores.kjb"])
        self.assertEqual(model["summary"]["transformations"], 2)

    def test_markdown_is_the_default(self):
        _, out, _ = run([JOB])
        self.assertTrue(out.startswith("# PDI estate map"))
        self.assertIn("```mermaid", out)

    def test_html(self):
        _, out, _ = run([JOB, "--format", "html", "--title", "Stores", "--link", "Source=https://example.test/"])
        self.assertTrue(out.startswith("<!DOCTYPE html>"))
        self.assertIn("<title>Stores</title>", out)
        self.assertIn('"url": "https://example.test/"', out)

    def test_out_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run([ESTATE, "--out", tmp])
            self.assertEqual(sorted(os.listdir(tmp)), ["pdi-map.html", "pdi-map.json", "pdi-map.md"])
        self.assertEqual(out, "")
        self.assertIn("7 errors", err)

    def test_strict_exits_one_on_errors(self):
        self.assertEqual(run([ESTATE, "--strict", "--format", "json"])[0], 1)

    def test_missing_input(self):
        self.assertEqual(run(["/no/such/thing.kjb"])[0], 2)

    def test_bad_link(self):
        with self.assertRaises(SystemExit):
            run([JOB, "--link", "no-equals-sign"])


if __name__ == "__main__":
    unittest.main()
