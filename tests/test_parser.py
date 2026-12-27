"""The core parser: hops, conditions, error paths, fields, recursion, variables and graceful degradation."""

import unittest

from helpers import Estate, codes, hop, jhop, kjb, ktr, start, step
import pdi_core

DW = ("<connection><name>dw</name><server>${DW_HOST}</server><type>MSSQLNATIVE</type><database>d</database>"
      "<username>u</username><password>${DW_PASSWORD}</password></connection>")


class TransformationTests(unittest.TestCase):
    def test_fields_flow_through_steps(self):
        files = {"t.ktr": ktr(
            step("In", "TableInput", "<connection>dw</connection><sql>SELECT a, b FROM s.x</sql>")
            + step("Calc", "Calculator", "<calculation><field_name>c</field_name><calc_type>ADD</calc_type></calculation>")
            + step("Pick", "SelectValues", "<fields><field><name>c</name><rename>total</rename></field></fields>"),
            hop("In", "Calc") + hop("Calc", "Pick"), DW)}
        with Estate(files) as e:
            m = e.model()
        steps = {s["name"]: s for s in m["files"]["t.ktr"]["steps"]}
        self.assertEqual(steps["Calc"]["fields_in"], ["a", "b"])
        self.assertEqual(steps["Calc"]["fields_out"], ["a", "b", "c"])
        self.assertEqual(steps["Pick"]["fields_out"], ["total"])
        self.assertTrue(steps["Pick"]["fields_complete"])

    def test_error_hops_and_error_fields(self):
        body = ktr(step("In", "RowGenerator", "<fields><field><name>a</name></field></fields>")
                   + step("Out", "TableOutput", "<connection>dw</connection><table>t</table>") + step("Bad", "Dummy"),
                   hop("In", "Out") + hop("Out", "Bad"), DW
                   + "<step_error_handling><error><source_step>Out</source_step><target_step>Bad</target_step>"
                   "<is_enabled>Y</is_enabled><nr_valuename>n_err</nr_valuename></error></step_error_handling>")
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        f = m["files"]["t.ktr"]
        self.assertTrue([h for h in f["hops"] if h["to"] == "Bad"][0]["error"])
        bad = [s for s in f["steps"] if s["name"] == "Bad"][0]
        self.assertEqual(bad["fields_in"], ["a", "n_err"])
        self.assertNotIn("TABLE_OUTPUT_NO_ERROR_HANDLING", codes(m))

    def test_filter_targets_label_hops(self):
        body = ktr(step("F", "FilterRows", "<send_true_to>Y</send_true_to><send_false_to>N</send_false_to>")
                   + step("Y", "Dummy") + step("N", "Dummy"), hop("F", "Y") + hop("F", "N"))
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        labels = {h["to"]: h["label"] for h in m["files"]["t.ktr"]["hops"]}
        self.assertEqual(labels, {"Y": "true", "N": "false"})

    def test_stream_lookup_separates_lookup_stream(self):
        body = ktr(step("Main", "RowGenerator", "<fields><field><name>sku</name></field></fields>")
                   + step("Ref", "RowGenerator", "<fields><field><name>sku</name></field><field><name>key</name></field>"
                                                 "</fields>")
                   + step("L", "StreamLookup", "<from>Ref</from><lookup><value><name>key</name></value></lookup>"),
                   hop("Main", "L") + hop("Ref", "L"))
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        lk = [s for s in m["files"]["t.ktr"]["steps"] if s["name"] == "L"][0]
        self.assertEqual(lk["fields_in"], ["sku"])
        self.assertEqual(lk["fields_lookup"], ["sku", "key"])
        self.assertEqual(lk["fields_out"], ["sku", "key"])

    def test_unknown_step_degrades(self):
        body = ktr(step("In", "RowGenerator", "<fields><field><name>a</name></field></fields>")
                   + step("Odd", "SomeVendorPlugin", "<anything>x</anything>") + step("Out", "Dummy"),
                   hop("In", "Odd") + hop("Odd", "Out"))
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        steps = {s["name"]: s for s in m["files"]["t.ktr"]["steps"]}
        self.assertFalse(steps["Odd"]["known"])
        self.assertFalse(steps["Out"]["fields_complete"])
        self.assertEqual(steps["Out"]["fields_out"], ["a"])
        self.assertIn("UNKNOWN_STEP", codes(m))
        self.assertEqual(m["unknown_types"], [{"kind": "step", "type": "SomeVendorPlugin", "count": 1, "files": ["t.ktr"]}])

    def test_handler_crash_is_contained(self):
        import pdi_steps
        original = pdi_steps.STEP_HANDLERS["Dummy"]
        pdi_steps.STEP_HANDLERS["Dummy"] = lambda el: 1 / 0
        try:
            with Estate({"t.ktr": ktr(step("D", "Dummy"))}) as e:
                m = e.model()
        finally:
            pdi_steps.STEP_HANDLERS["Dummy"] = original
        s = m["files"]["t.ktr"]["steps"][0]
        self.assertFalse(s["known"])
        self.assertIn("ZeroDivisionError", s["handler_error"])

    def test_broken_hop(self):
        body = ktr(step("A", "Dummy") + step("B", "Dummy"), hop("A", "B") + hop("Gone", "B"))
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        self.assertIn("BROKEN_HOP", codes(m))
        self.assertEqual([h["broken"] for h in m["files"]["t.ktr"]["hops"]], [False, True])

    def test_disabled_hop_and_orphan_step(self):
        body = ktr(step("A", "Dummy") + step("B", "Dummy") + step("C", "Dummy")
                   + step("Init SQL", "ExecSQL", "<execute_each_row>N</execute_each_row>"), hop("A", "B", "N"))
        with Estate({"t.ktr": body}) as e:
            m = e.model()
        self.assertIn("DISABLED_HOP", codes(m))
        orphans = [i["where"] for i in m["issues"] if i["code"] == "ORPHAN_STEP"]
        self.assertEqual(orphans, ["C"])

    def test_parse_error_never_crashes(self):
        with Estate({"bad.ktr": "<transformation><step>", "good.ktr": ktr(step("A", "Dummy"))}) as e:
            m = e.model()
        self.assertEqual(m["files"]["bad.ktr"]["parse_error"] is not None, True)
        self.assertIn("PARSE_ERROR", codes(m))
        self.assertEqual(m["summary"]["transformations"], 2)

    def test_wrong_root_element(self):
        with Estate({"x.ktr": "<html/>"}) as e:
            m = e.model()
        self.assertIn("PARSE_ERROR", codes(m))


class JobTests(unittest.TestCase):
    def test_hop_conditions_and_failure_paths(self):
        body = kjb(start() + "<entry><name>Run</name><type>TRANS</type><filename>${Internal.Entry.Current.Directory}/t.ktr"
                   "</filename></entry><entry><name>Ok</name><type>SUCCESS</type></entry>"
                   "<entry><name>Stop</name><type>ABORT</type></entry>",
                   jhop("START", "Run", "always") + jhop("Run", "Ok") + jhop("Run", "Stop", "failure"))
        with Estate({"j.kjb": body, "t.ktr": ktr(step("A", "Dummy"))}) as e:
            m = e.model()
        f = m["files"]["j.kjb"]
        self.assertEqual([h["condition"] for h in f["hops"]], ["unconditional", "success", "failure"])
        run = [x for x in f["entries"] if x["name"] == "Run"][0]
        self.assertEqual(run["on_failure"], ["Stop"])
        self.assertEqual(run["call"], "t.ktr")
        self.assertEqual(m["files"]["t.ktr"]["called_by"], [{"file": "j.kjb", "entry": "Run"}])

    def test_sub_jobs_load_recursively_from_one_job(self):
        top = kjb(start() + "<entry><name>Sub</name><type>JOB</type><filename>${Internal.Job.Filename.Directory}/sub/s.kjb"
                  "</filename></entry>", jhop("START", "Sub", "always"))
        sub = kjb(start() + "<entry><name>T</name><type>TRANS</type><filename>../t/x</filename></entry>",
                  jhop("START", "T", "always"))
        with Estate({"top.kjb": top, "sub/s.kjb": sub, "t/x.ktr": ktr(step("A", "Dummy")), "other.ktr": ktr("")}) as e:
            m = e.model("top.kjb")
        self.assertEqual(sorted(m["files"]), ["sub/s.kjb", "t/x.ktr", "top.kjb"])
        self.assertEqual(m["roots"], ["top.kjb"])

    def test_missing_unresolved_and_repository_files(self):
        body = kjb(start() + "<entry><name>Gone</name><type>TRANS</type><filename>nope.ktr</filename></entry>"
                   "<entry><name>Var</name><type>TRANS</type><filename>${SOMEWHERE}/x.ktr</filename></entry>"
                   "<entry><name>Repo</name><type>JOB</type><specification_method>rep_name</specification_method>"
                   "<jobname>j</jobname></entry>",
                   jhop("START", "Gone", "always") + jhop("Gone", "Var") + jhop("Var", "Repo"))
        with Estate({"j.kjb": body}) as e:
            m = e.model()
        statuses = {c["entry"]: c["status"] for c in m["files"]["j.kjb"]["calls"]}
        self.assertEqual(statuses, {"Gone": "missing", "Var": "unresolved", "Repo": "repository"})
        self.assertTrue({"MISSING_FILE", "UNRESOLVED_FILE", "REPOSITORY_REFERENCE"} <= set(codes(m)))

    def test_paths_resolve_from_kettle_properties(self):
        body = kjb(start() + "<entry><name>T</name><type>TRANS</type><filename>${TR_DIR}/x.ktr</filename></entry>",
                   jhop("START", "T", "always"))
        with Estate({"jobs/j.kjb": body, "trans/x.ktr": ktr(step("A", "Dummy")), "kettle.properties": "TR_DIR=../trans\n"}) as e:
            m = e.model()
        self.assertEqual(m["files"]["jobs/j.kjb"]["calls"][0]["status"], "found")

    def test_call_cycle_is_reported_and_terminates(self):
        a = kjb(start() + "<entry><name>B</name><type>JOB</type><filename>b.kjb</filename></entry>", jhop("START", "B", "always"))
        b = kjb(start() + "<entry><name>A</name><type>JOB</type><filename>a.kjb</filename></entry>", jhop("START", "A", "always"))
        with Estate({"a.kjb": a, "b.kjb": b}) as e:
            m = e.model("a.kjb")
        self.assertEqual(codes(m).count("CALL_CYCLE"), 1)

    def test_no_start_and_unreachable_entries(self):
        with Estate({"j.kjb": kjb("<entry><name>X</name><type>SUCCESS</type></entry>")}) as e:
            self.assertIn("NO_START", codes(e.model()))
        body = kjb(start() + "<entry><name>Island</name><type>SUCCESS</type></entry>")
        with Estate({"j.kjb": body}) as e:
            self.assertIn("UNREACHABLE_ENTRY", codes(e.model()))

    def test_unknown_entry_is_listed(self):
        body = kjb(start() + "<entry><name>X</name><type>VENDOR_THING</type></entry>", jhop("START", "X", "always"))
        with Estate({"j.kjb": body}) as e:
            m = e.model()
        self.assertIn("UNKNOWN_ENTRY", codes(m))
        self.assertFalse(m["files"]["j.kjb"]["entries"][1]["known"])

    def test_parameter_not_declared(self):
        body = kjb(start() + "<entry><name>T</name><type>TRANS</type><filename>t.ktr</filename><parameters><parameter>"
                   "<name>NOPE</name><value>1</value></parameter></parameters></entry>", jhop("START", "T", "always"))
        with Estate({"j.kjb": body, "t.ktr": ktr(step("A", "Dummy"))}) as e:
            self.assertIn("PARAMETER_NOT_DECLARED", codes(e.model()))


class VariableTests(unittest.TestCase):
    def test_sources_and_checks(self):
        job = kjb(start() + "<entry><name>Set</name><type>SET_VARIABLES</type><fields><field><variable_name>USED</variable_name>"
                  "<variable_value>1</variable_value></field><field><variable_name>NEVER_READ</variable_name>"
                  "<variable_value>2</variable_value></field></fields></entry>"
                  "<entry><name>T</name><type>TRANS</type><filename>t.ktr</filename></entry>",
                  jhop("START", "Set", "always") + jhop("Set", "T"))
        trans = ktr(step("In", "TableInput", "<connection>dw</connection><sql>SELECT a FROM x WHERE u = ${USED} "
                                             "AND m = '${MISSING}' AND d = '${D}' AND h = '%%java.io.tmpdir%%'</sql>"),
                    extra=DW, params="<parameter><name>D</name></parameter><parameter><name>IDLE</name></parameter>")
        with Estate({"j.kjb": job, "t.ktr": trans, "kettle.properties": "DW_HOST=h\nDW_PASSWORD=Encrypted 2be98afc86aa\n"}) as e:
            m = e.model()
        v = m["variables"]
        self.assertEqual(v["USED"]["source"], "set")
        self.assertEqual(v["MISSING"]["source"], "missing")
        self.assertEqual(v["D"]["source"], "parameter")
        self.assertEqual(v["DW_HOST"]["source"], "kettle.properties")
        self.assertEqual(v["java.io.tmpdir"]["source"], "built in")
        self.assertEqual(m["properties"]["DW_PASSWORD"], "***")
        found = {(i["code"], i["where"]) for i in m["issues"]}
        self.assertIn(("VARIABLE_NEVER_SET", "MISSING"), found)
        self.assertIn(("UNUSED_VARIABLE", "NEVER_READ"), found)
        self.assertIn(("UNUSED_PARAMETER", "IDLE"), found)
        self.assertNotIn(("UNUSED_VARIABLE", "USED"), found)

    def test_model_is_versioned(self):
        with Estate({"t.ktr": ktr(step("A", "Dummy"))}) as e:
            m = e.model()
        self.assertEqual(m["schema_version"], pdi_core.SCHEMA_VERSION)
        self.assertEqual(m["tool"], {"name": "pdi-pipeline-mapper", "version": pdi_core.TOOL_VERSION})


if __name__ == "__main__":
    unittest.main()
