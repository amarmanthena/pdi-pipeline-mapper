"""The committed outputs under examples/output match what the mapper writes today."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from helpers import ESTATE, OUTPUT
import pdi_map
import pdi_to_adf

TITLE = "PDI estate map: invented Larkspur Retail"


def run(args):
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        pdi_map.main(args)
    return out.getvalue()


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class GoldenFileTests(unittest.TestCase):
    MESSAGE = "examples/output is out of date: run sh examples/output/regenerate.sh"

    def test_estate_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run([ESTATE, "--out", tmp, "--title", TITLE])
            for name in ("pdi-map.json", "pdi-map.md", "pdi-map.html"):
                with self.subTest(name=name):
                    self.assertEqual(read(os.path.join(tmp, name)), read(os.path.join(OUTPUT, name)), self.MESSAGE)

    def test_job_reports(self):
        for job in ("jb_nightly_master", "jb_weekly_promo"):
            with self.subTest(job=job):
                text = run([os.path.join(ESTATE, "jobs", job + ".kjb"), "--format", "md", "--title", f"Job map: {job}"])
                self.assertEqual(text, read(os.path.join(OUTPUT, "jobs", job + ".md")), self.MESSAGE)


class ConverterGoldenTests(unittest.TestCase):
    MESSAGE = GoldenFileTests.MESSAGE

    def test_converted_factory_and_plan(self):
        golden = os.path.join(OUTPUT, "convert")
        with tempfile.TemporaryDirectory() as tmp:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                pdi_to_adf.main([ESTATE, "--out", tmp, "--factory", "adf-larkspur-pdi", "--title",
                                 "PDI to ADF migration plan: invented Larkspur Retail", "--map-url", "../pdi-map.html"])
            made = sorted(os.path.relpath(os.path.join(d, n), tmp) for d, _, ns in os.walk(tmp) for n in ns)
            kept = sorted(os.path.relpath(os.path.join(d, n), golden) for d, _, ns in os.walk(golden) for n in ns)
            self.assertEqual(made, kept, self.MESSAGE)
            for rel in made:
                with self.subTest(file=rel):
                    self.assertEqual(read(os.path.join(tmp, rel)), read(os.path.join(golden, rel)), self.MESSAGE)


if __name__ == "__main__":
    unittest.main()
