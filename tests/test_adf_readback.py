"""The converted sample, read back by adf-pipeline-mapper's own parser, is a valid factory with nothing missing.

adf-pipeline-mapper lives in its own repository. CI checks it out next to this one; locally the test looks for it
in ADF_MAPPER_DIR or in a folder named adf-pipeline-mapper beside this repository, and skips when it is not there,
unless REQUIRE_ADF_MAPPER=1 makes that a failure.
"""

import importlib.util
import json
import os
import tempfile
import unittest

from helpers import ESTATE, ROOT
import adf_convert
import pdi_core


def find_mapper():
    for base in (os.environ.get("ADF_MAPPER_DIR"), os.path.join(os.path.dirname(ROOT), "adf-pipeline-mapper"),
                 os.path.join(ROOT, ".adf-pipeline-mapper")):
        if base:
            path = os.path.join(base, "skills", "adf-pipeline-mapper", "scripts", "adf_map.py")
            if os.path.isfile(path):
                return path
    return None


MAPPER = find_mapper()
REQUIRED = os.environ.get("REQUIRE_ADF_MAPPER") == "1"


def load_mapper():
    spec = importlib.util.spec_from_file_location("adf_map", MAPPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ReadbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if MAPPER is None:
            if REQUIRED:
                raise AssertionError("REQUIRE_ADF_MAPPER=1 but adf-pipeline-mapper was not found")
            raise unittest.SkipTest("adf-pipeline-mapper is not checked out next to this repository")
        adf_map = load_mapper()
        cls.result = adf_convert.convert(pdi_core.build_model([ESTATE]), factory="adf-larkspur-pdi")
        cls.tmp = tempfile.TemporaryDirectory()
        for rel, obj in cls.result["files"].items():
            path = os.path.join(cls.tmp.name, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(obj, fh, indent=4)
        cls.map = adf_map.build_map([adf_map.Path(cls.tmp.name)])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_no_errors_or_warnings(self):
        problems = [i for i in self.map["issues"] if i["severity"] != "info"]
        self.assertEqual(problems, [])
        self.assertEqual(sorted({i["code"] for i in self.map["issues"]}), ["never-runs", "trigger-stopped"])

    def test_every_object_reads_back(self):
        s = self.map["summary"]
        self.assertEqual((s["factory"], s["pipelines"], s["dataflows"], s["triggers"]), ("adf-larkspur-pdi", 3, 6, 2))
        self.assertEqual(s["datasets"], sum(1 for p in self.result["files"] if p.startswith("dataset/")))
        self.assertEqual(s["linked_services"], sum(1 for p in self.result["files"] if p.startswith("linkedService/")))

    def test_the_job_chain_survives(self):
        h = json.dumps(self.map["hierarchy"])
        self.assertIn("jb_load_stores", h)
        self.assertEqual(self.map["pipelines"]["jb_load_stores"]["called_by"],
                         [{"pipeline": "jb_nightly_master", "activity": "Load store data"}])
        self.assertEqual(self.map["pipelines"]["jb_nightly_master"]["triggered_by"], ["TR_jb_nightly_master"])

    def test_lineage_finds_the_tables(self):
        keys = set(self.map["objects"])
        for table in ("LS_larkspur_dw:etl.load_log", "LS_larkspur_dw:stg.pos_sales", "LS_larkspur_dw:dw.fact_sales_daily"):
            self.assertIn(table, keys)


if __name__ == "__main__":
    unittest.main()
