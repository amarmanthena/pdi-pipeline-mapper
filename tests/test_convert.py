"""The PDI to ADF converter: what the sample estate becomes, and how each kind of step and entry converts."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from helpers import ESTATE, Estate, hop, jhop, kjb, ktr, start, step
import adf_common
import adf_convert
import pdi_core
import pdi_to_adf


def convert(paths=None, **opts):
    return adf_convert.convert(pdi_core.build_model(paths or [ESTATE]), **opts)


def acts(result, pipeline):
    return {a["name"]: a for a in result["files"][f"pipeline/{pipeline}.json"]["properties"]["activities"]}


def script(result, dataflow):
    return "\n".join(result["files"][f"dataflow/{dataflow}.json"]["properties"]["typeProperties"]["scriptLines"])


def item(result, file, name):
    return next(i for i in result["plan"]["items"] if i["file"] == file and i["name"] == name)


class SampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = convert(factory="adf-larkspur-pdi")

    def test_one_pipeline_per_job_and_one_data_flow_per_transformation(self):
        files = self.r["files"]
        self.assertEqual(sorted(p for p in files if p.startswith("pipeline/")),
                         ["pipeline/jb_load_stores.json", "pipeline/jb_nightly_master.json", "pipeline/jb_weekly_promo.json"])
        self.assertEqual(len([p for p in files if p.startswith("dataflow/")]), 6)
        self.assertEqual(self.r["plan"]["checks"], [])

    def test_ratings(self):
        s = self.r["plan"]["summary"]
        self.assertEqual(s["steps_and_entries"], 56)
        self.assertEqual(s["steps_and_entries_by_rating"], {"as_is": 27, "review": 25, "rewrite": 4})
        rewrites = sorted(i["name"] for i in self.r["plan"]["items"] if i["rating"] == "rewrite")
        self.assertEqual(rewrites, ["Check promo database", "Clean SKU and image URL", "Clean up expired promos",
                                    "Read promo workbook"])

    def test_failure_hops_from_a_chain_wait_on_the_last_one(self):
        a = acts(self.r, "jb_nightly_master")
        self.assertEqual(a["Write failure to log"]["dependsOn"],
                         [{"activity": "Build daily sales facts", "dependencyConditions": ["Failed", "Skipped"]}])
        self.assertEqual(a["Mail data ops"]["dependsOn"], [{"activity": "Write failure to log", "dependencyConditions": ["Completed"]}])
        self.assertEqual(a["Abort"]["type"], "Fail")
        self.assertIn("generic error handling", " ".join(item(self.r, "jobs/jb_nightly_master.kjb", "Write failure to log")["reasons"]))

    def test_unreachable_entry_is_left_out(self):
        self.assertNotIn("Rebuild store cube", acts(self.r, "jb_nightly_master"))
        self.assertEqual(item(self.r, "jobs/jb_nightly_master.kjb", "Rebuild store cube")["size"], "S")

    def test_variable_set_in_a_transformation_reaches_the_job(self):
        a = acts(self.r, "jb_nightly_master")
        setv = a["Set EXPORT_LAST_DATE from Export finance file"]
        self.assertIn("activity('Export finance file').output.runStatus.output.", setv["typeProperties"]["value"]["value"])
        self.assertEqual(setv["dependsOn"][0]["activity"], "Export finance file")
        self.assertIn("variables('EXPORT_LAST_DATE')", a["Log the load"]["typeProperties"]["scripts"][0]["text"]["value"])
        self.assertIn("store: 'cache'", script(self.r, "tr_export_finance"))

    def test_root_job_variables_pass_down_as_parameters(self):
        a = acts(self.r, "jb_nightly_master")
        self.assertEqual(a["Set load variables BATCH_ID"]["typeProperties"]["value"]["value"], "@pipeline().RunId")
        self.assertEqual(a["Load store data"]["typeProperties"]["parameters"]["BATCH_ID"]["value"], "@variables('BATCH_ID')")
        load = acts(self.r, "jb_load_stores")["Load POS sales"]["typeProperties"]["dataflow"]
        self.assertEqual(load["parameters"]["BATCH_ID"]["value"], "'@{pipeline().parameters.BATCH_ID}'")
        self.assertIn("batch_id = $BATCH_ID", script(self.r, "tr_load_pos_sales"))

    def test_on_premises_sources_are_staged_to_the_lake(self):
        a = acts(self.r, "jb_nightly_master")
        stage = a["Stage Read ERP items"]
        self.assertEqual(stage["type"], "Copy")
        self.assertEqual(stage["typeProperties"]["source"]["type"], "OracleSource")
        self.assertEqual(a["Build product dimension"]["dependsOn"][0]["activity"], "Stage Read ERP items")
        erp = self.r["files"]["linkedService/LS_erp.json"]["properties"]
        self.assertEqual(erp["connectVia"]["referenceName"], "ir_selfhosted_pdi")
        self.assertIn("format: 'parquet') ~> ReadERPItems", script(self.r, "tr_build_dim_product"))

    def test_broken_hop_into_a_join_is_rewired_and_flagged(self):
        s = script(self.r, "tr_build_fact_sales")
        self.assertIn("SortSalesByStore, ReadStores join(SortSalesByStore@store_id == ReadStores@store_id", s)
        self.assertIn("broken in PDI", " ".join(item(self.r, "transformations/tr_build_fact_sales.ktr", "Join stores")["reasons"]))
        self.assertIn("preSQLs:[concat('DELETE FROM dw.fact_sales_daily WHERE sale_date = \\'', $LOAD_DATE, '\\'')]", s)
        self.assertIn("errorHandlingOption: 'allErrors'", s)

    def test_filter_with_two_targets_becomes_a_split(self):
        s = script(self.r, "tr_load_pos_sales")
        self.assertIn("split(qty > 0,", s)
        self.assertIn("QuantityAboveZero@Yes sink(", s)
        self.assertIn("QuantityAboveZero@No sink(", s)

    def test_missing_file_and_unknown_entry(self):
        a = acts(self.r, "jb_weekly_promo")
        self.assertEqual(a["Clean up expired promos"]["type"], "Fail")
        self.assertEqual(a["Download coupon file"]["dependsOn"], [])  # the unknown check passes through to START
        self.assertNotIn("Check promo database", a)
        self.assertIn("Promo done", " ".join(item(self.r, "jobs/jb_weekly_promo.kjb", "Load promo calendar")["reasons"]))

    def test_triggers(self):
        t = self.r["files"]["trigger/TR_jb_nightly_master.json"]["properties"]
        self.assertEqual(t["runtimeState"], "Stopped")
        self.assertEqual(t["typeProperties"]["recurrence"]["schedule"], {"hours": [2], "minutes": [30]})
        self.assertIn("trigger().scheduledTime", t["pipelines"][0]["parameters"]["LOAD_DATE"]["value"])
        w = self.r["files"]["trigger/TR_jb_weekly_promo.json"]["properties"]["typeProperties"]["recurrence"]
        self.assertEqual((w["frequency"], w["schedule"]["weekDays"]), ("Week", ["Monday"]))
        self.assertNotIn("trigger/TR_jb_load_stores.json", self.r["files"])

    def test_passwords_come_from_key_vault(self):
        for path, obj in self.r["files"].items():
            if path.startswith("linkedService/"):
                pw = obj["properties"]["typeProperties"].get("password")
                if pw is not None:
                    self.assertEqual(pw["type"], "AzureKeyVaultSecret", path)
        gp = self.r["files"]["factory/adf-larkspur-pdi.json"]["properties"]["globalParameters"]
        self.assertEqual(sorted(gp), ["ALERT_TO", "ALERT_WEBHOOK_URL", "EXPORT_DIR", "STAGE_DIR"])

    def test_undeclared_parameter_is_dropped(self):
        params = acts(self.r, "jb_nightly_master")["Export finance file"]["typeProperties"]["dataflow"]["parameters"]
        self.assertNotIn("FILE_PREFIX", params)
        self.assertIn("FILE_PREFIX", " ".join(item(self.r, "jobs/jb_nightly_master.kjb", "Export finance file")["reasons"]))

    def test_never_set_variable_gets_an_empty_default(self):
        p = self.r["files"]["pipeline/jb_nightly_master.json"]["properties"]["parameters"]
        self.assertEqual(p["REGION_CODE"], {"type": "string", "defaultValue": ""})
        v = next(v for v in self.r["plan"]["variables"] if v["name"] == "REGION_CODE")
        self.assertTrue(v["never_set"])

    def test_backlog_hours_add_up(self):
        plan = self.r["plan"]
        self.assertEqual(plan["summary"]["hours"], sum(i["hours"] for i in plan["items"]))
        self.assertEqual(sum(f["hours"] for f in plan["files"]) + sum(i["hours"] for i in plan["items"] if i["file"] is None),
                         plan["summary"]["hours"])
        cheaper = convert(hours={"M": 2})["plan"]["summary"]["hours"]
        self.assertLess(cheaper, plan["summary"]["hours"])


class UnitTests(unittest.TestCase):
    def test_parallel_failures_into_one_handler_need_a_rewrite(self):
        job = kjb(start() + "<entry><name>A</name><type>SQL</type><sql>SELECT 1</sql></entry>"
                  "<entry><name>B</name><type>SQL</type><sql>SELECT 2</sql></entry>"
                  "<entry><name>Stop</name><type>ABORT</type></entry>",
                  jhop("START", "A", "always") + jhop("START", "B", "always") + jhop("A", "Stop", "failure")
                  + jhop("B", "Stop", "failure"))
        with Estate({"j.kjb": job}) as e:
            r = convert([e.path()])
        stop = next(i for i in r["plan"]["items"] if i["name"] == "Stop")
        self.assertEqual(stop["rating"], "rewrite")
        self.assertEqual(r["plan"]["checks"], [])

    def test_unknown_steps_keep_the_flow_connected(self):
        t = ktr(step("Gen", "NoSuchSource") + step("Mid", "NoSuchStep") + step("Out", "TextFileOutput",
                "<file><name>/tmp/out</name><extention>csv</extention></file>"), hop("Gen", "Mid") + hop("Mid", "Out"))
        with Estate({"t.ktr": t}) as e:
            r = convert([e.path()])
        s = script(r, "t")
        self.assertIn("format: 'parquet') ~> Gen", s)
        self.assertIn("Gen derive(pdi_todo", s)
        self.assertIn("Mid sink(", s)
        self.assertEqual([i["rating"] for i in r["plan"]["items"] if i["kind"] == "step"], ["rewrite", "rewrite", "as_is"])
        self.assertIn("pipeline/run_t.json", r["files"])   # a transformation no job runs gets its own pipeline
        self.assertEqual(r["plan"]["checks"], [])

    def test_two_hops_into_one_step_become_a_union(self):
        t = ktr(step("A", "RowGenerator") + step("B", "RowGenerator") + step("C", "SortRows"), hop("A", "C") + hop("B", "C"))
        with Estate({"t.ktr": t}) as e:
            s = script(convert([e.path()]), "t")
        self.assertIn("union(byName: true) ~> CUnion", s)

    def test_parse_error_is_a_rewrite(self):
        with Estate({"bad.ktr": "<transformation><info>", "ok.ktr": ktr(step("A", "Dummy"))}) as e:
            r = convert([e.path()])
        bad = next(i for i in r["plan"]["items"] if i["file"] == "bad.ktr")
        self.assertEqual((bad["kind"], bad["rating"]), ("file", "rewrite"))

    def test_self_check_catches_broken_references(self):
        files = {"pipeline/p.json": {"name": "p", "properties": {"activities": [
            {"name": "a", "type": "ExecuteDataFlow", "dependsOn": [{"activity": "gone", "dependencyConditions": ["Succeeded"]}],
             "typeProperties": {"dataflow": {"referenceName": "nope", "type": "DataFlowReference"}}}],
            "parameters": {}, "variables": {}}}}
        msgs = " ".join(c["message"] for c in adf_convert.validate(files))
        self.assertIn("dataflow nope", msgs)
        self.assertIn("depends on gone", msgs)


class ExpressionTests(unittest.TestCase):
    def test_pipeline_scope(self):
        sc = adf_common.PipelineScope({"STAGE_DIR": "/data"}, {"LOAD_DATE": ""})
        sc.set_variable("BATCH_ID")
        self.assertEqual(sc.text("plain"), "plain")
        self.assertEqual(sc.text("${LOAD_DATE}"), {"value": "@pipeline().parameters.LOAD_DATE", "type": "Expression"})
        self.assertEqual(sc.text("${STAGE_DIR}/x_${BATCH_ID}")["value"],
                         "@{pipeline().globalParameters.STAGE_DIR}/x_@{variables('BATCH_ID')}")
        self.assertEqual(sc.text("${Internal.Job.Batch.ID}")["value"], "@pipeline().RunId")
        sc.text("${NEW_ONE}")
        self.assertEqual(sc.params["NEW_ONE"]["default"], "")
        self.assertEqual(sc.text("@${LOAD_DATE}")["value"], "@@@{pipeline().parameters.LOAD_DATE}")

    def test_flow_scope(self):
        fs = adf_common.FlowScope()
        self.assertEqual(fs.text("it's"), "'it\\'s'")
        self.assertEqual(fs.text("${A}"), "$A")
        self.assertEqual(fs.text("x${A}y"), "concat('x', $A, 'y')")
        self.assertEqual(fs.sql("SELECT 1\n  FROM t"), "'SELECT 1 FROM t'")
        self.assertEqual(fs.sql("SELECT 1 -- note\nFROM t"), "'SELECT 1 -- note\\nFROM t'")

    def test_names(self):
        used = set()
        self.assertEqual(adf_common.activity_name("Stop: no POS file?", used), "Stop no POS file")
        self.assertEqual(adf_common.activity_name("Stop: no POS file?", used), "Stop no POS file 2")
        self.assertEqual(adf_common.stream_name("Read staged sales", set()), "ReadStagedSales")
        self.assertEqual(adf_common.secret_name("store_ops_password"), "STORE-OPS-PASSWORD")
        self.assertEqual(adf_common.glob_from_regex("coupons_.*\\.csv"), ("coupons_*.csv", True))


class CliTests(unittest.TestCase):
    def test_out_writes_the_factory_and_the_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = pdi_to_adf.main([ESTATE, "--out", tmp, "--strict"])
            self.assertEqual(code, 0)
            self.assertIn("27 steps convert as is", err.getvalue())
            for name in ("backlog.csv", "migration-plan.json", "migration-plan.md", "migration-plan.html"):
                self.assertTrue(os.path.isfile(os.path.join(tmp, name)), name)
            with open(os.path.join(tmp, "adf", "pipeline", "jb_nightly_master.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["name"], "jb_nightly_master")

    def test_format_to_stdout(self):
        out = io.StringIO()
        with redirect_stdout(out):
            pdi_to_adf.main([ESTATE, "--format", "csv"])
        self.assertTrue(out.getvalue().startswith("id,file,item,kind,pdi_type,adf,rating,size,hours,why,todo\n"))


if __name__ == "__main__":
    unittest.main()
