import unittest

from helpers import SCRIPTS  # noqa: F401
import pdi_sql


class SqlTests(unittest.TestCase):
    def test_reads_from_and_join(self):
        t = pdi_sql.tables("SELECT a.x FROM stg.pos_sales a JOIN dw.dim_store b ON a.id = b.id")
        self.assertEqual(t, {"reads": ["dw.dim_store", "stg.pos_sales"], "writes": []})

    def test_writes_are_not_reads(self):
        t = pdi_sql.tables("DELETE FROM dw.fact WHERE d = '${LOAD_DATE}'; INSERT INTO etl.log SELECT 1 FROM src.x")
        self.assertEqual(t["writes"], ["dw.fact", "etl.log"])
        self.assertEqual(t["reads"], ["src.x"])

    def test_update_merge_truncate(self):
        t = pdi_sql.tables("UPDATE a.b SET c = 1; MERGE INTO a.m USING s.src ON 1=1; TRUNCATE TABLE ${SCHEMA}.stage")
        self.assertEqual(t["writes"], ["${SCHEMA}.stage", "a.b", "a.m"])
        self.assertEqual(t["reads"], ["s.src"])

    def test_ctes_comments_and_strings_ignored(self):
        t = pdi_sql.tables("-- FROM fake.one\nWITH t AS (SELECT * FROM src.orders) SELECT 'FROM fake.two' FROM t, [ref].[X]")
        self.assertEqual(t["reads"], ["ref.x", "src.orders"])

    def test_select_list(self):
        sel = pdi_sql.select_fields("SELECT s.store_id, SUM(qty) total, CAST(a AS int) AS a2 FROM t")
        self.assertEqual(sel, {"fields": ["store_id", "total", "a2"], "star": False, "complete": True})

    def test_select_star(self):
        sel = pdi_sql.select_fields("select t.*, x from t")
        self.assertTrue(sel["star"])
        self.assertFalse(sel["complete"])

    def test_empty(self):
        self.assertEqual(pdi_sql.tables(None), {"reads": [], "writes": []})
        self.assertFalse(pdi_sql.select_fields("").get("complete"))


if __name__ == "__main__":
    unittest.main()
