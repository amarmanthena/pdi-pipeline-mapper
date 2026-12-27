"""The invented Larkspur Retail estate: every planted problem is found, and nothing else."""

import os
import unittest

from helpers import ESTATE
import pdi_core

EXPECTED = {
    ("error", "HARDCODED_PASSWORD", "jobs/jb_nightly_master.kjb", "Mail data ops"),
    ("error", "HARDCODED_PASSWORD", "transformations/tr_build_dim_product.ktr", "Clean SKU and image URL"),
    ("error", "HARDCODED_PASSWORD", "transformations/tr_legacy_promo_load.ktr", "promo_db"),
    ("error", "HARDCODED_PASSWORD", "transformations/tr_load_store_master.ktr", "store_ops"),
    ("error", "MISSING_FILE", "jobs/jb_weekly_promo.kjb", "Clean up expired promos"),
    ("error", "BROKEN_HOP", "jobs/jb_weekly_promo.kjb", "Load promo calendar"),
    ("error", "BROKEN_HOP", "transformations/tr_build_fact_sales.ktr", "Sort by store"),
    ("warning", "PARAMETER_NOT_DECLARED", "jobs/jb_nightly_master.kjb", "Export finance file"),
    ("warning", "UNUSED_VARIABLE", "jobs/jb_nightly_master.kjb", "RUN_LABEL"),
    ("warning", "UNUSED_VARIABLE", "transformations/tr_build_dim_product.ktr", "PRODUCT_COUNT"),
    ("warning", "UNREACHABLE_ENTRY", "jobs/jb_nightly_master.kjb", "Rebuild store cube"),
    ("warning", "VARIABLE_NEVER_SET", "jobs/jb_weekly_promo.kjb", "PARTNER_SFTP_PASSWORD"),
    ("warning", "VARIABLE_NEVER_SET", "transformations/tr_build_fact_sales.ktr", "REGION_CODE"),
    ("warning", "SELECT_STAR", "transformations/tr_legacy_promo_load.ktr", "Read active promos"),
    ("warning", "SELECT_STAR", "transformations/tr_load_store_master.ktr", "Read stores"),
    ("warning", "TABLE_OUTPUT_NO_ERROR_HANDLING", "transformations/tr_legacy_promo_load.ktr", "Write promo calendar"),
    ("warning", "TABLE_OUTPUT_NO_ERROR_HANDLING", "transformations/tr_load_store_master.ktr", "Write dim_store"),
    ("info", "UNKNOWN_ENTRY", "jobs/jb_weekly_promo.kjb", "Check promo database"),
    ("info", "UNKNOWN_STEP", "transformations/tr_legacy_promo_load.ktr", "Read promo workbook"),
}


class SampleEstateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = pdi_core.build_model([ESTATE])

    def test_exactly_the_planted_issues(self):
        found = {(i["severity"], i["code"], i["file"], i["where"]) for i in self.m["issues"]}
        self.assertEqual(found, EXPECTED)

    def test_summary(self):
        s = self.m["summary"]
        self.assertEqual((s["jobs"], s["transformations"], s["steps"], s["entries"]), (3, 6, 33, 23))
        self.assertEqual(self.m["roots"], ["jobs/jb_nightly_master.kjb", "jobs/jb_weekly_promo.kjb"])

    def test_lineage_readers_and_writers(self):
        o = self.m["objects"]["larkspur_dw:dw.fact_sales_daily"]
        self.assertEqual({w["step"] for w in o["written_by"]}, {"Clear the day", "Write fact_sales_daily"})
        self.assertEqual([r["step"] for r in o["read_by"]], ["Read daily sales"])
        stores = self.m["objects"]["larkspur_dw:dw.dim_store"]
        self.assertEqual(len(stores["read_by"]), 3)

    def test_variable_set_in_a_transformation_and_read_by_the_job(self):
        v = self.m["variables"]["EXPORT_LAST_DATE"]
        self.assertEqual(v["set_by"][0]["scope"], "root job")
        self.assertEqual(v["read_by"][0]["where"], "entry Log the load")

    def test_one_job_maps_only_what_it_runs(self):
        m = pdi_core.build_model([os.path.join(ESTATE, "jobs", "jb_weekly_promo.kjb")])
        self.assertEqual(sorted(m["files"]), ["jobs/jb_weekly_promo.kjb", "transformations/tr_legacy_promo_load.ktr"])
        self.assertEqual(m["properties"]["STAGE_DIR"], "/data/larkspur/stage")

    def test_broken_hop_starves_the_join(self):
        steps = {s["name"]: s for s in self.m["files"]["transformations/tr_build_fact_sales.ktr"]["steps"]}
        self.assertNotIn("sale_date", steps["Join stores"]["fields_out"])


if __name__ == "__main__":
    unittest.main()
