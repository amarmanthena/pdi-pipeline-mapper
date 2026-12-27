"""One test per transformation step handler, on the smallest XML that handler reads."""

import unittest

from helpers import step_xml
import pdi_steps

H = pdi_steps.STEP_HANDLERS


class StepHandlerTests(unittest.TestCase):
    def test_every_required_step_has_a_handler(self):
        for type_id in ("TableInput", "TableOutput", "MergeJoin", "JoinRows", "DBLookup", "StreamLookup", "Calculator",
                        "FilterRows", "SortRows", "GroupBy", "ScriptValueMod", "ExecSQL", "TextFileInput",
                        "TextFileOutput", "GetVariable", "SetVariable"):
            self.assertIn(type_id, H)
            self.assertIn(type_id, pdi_steps.STEP_LABELS)

    def test_table_input(self):
        r = H["TableInput"](step_xml("TableInput", "<connection>dw</connection><sql>SELECT id, name AS n FROM dbo.Customers"
                                                  "</sql><variables_active>Y</variables_active>"))
        self.assertEqual(r["reads"], [{"kind": "table", "connection": "dw", "name": "dbo.customers"}])
        self.assertEqual(r["fields"]["names"], ["id", "n"])
        self.assertEqual(r["fields"]["mode"], "source")
        self.assertFalse(r["details"]["select_star"])
        self.assertTrue(r["details"]["variables_replaced"])

    def test_table_input_select_star(self):
        r = H["TableInput"](step_xml("TableInput", "<connection>dw</connection><sql>SELECT * FROM t</sql>"))
        self.assertTrue(r["details"]["select_star"])
        self.assertFalse(r["fields"]["complete"])

    def test_table_output(self):
        r = H["TableOutput"](step_xml("TableOutput", "<connection>dw</connection><schema>dw</schema><table>Fact</table>"
                                                    "<truncate>Y</truncate><specify_fields>Y</specify_fields><fields><field>"
                                                    "<column_name>c</column_name><stream_name>s</stream_name></field></fields>"))
        self.assertEqual(r["writes"], [{"kind": "table", "connection": "dw", "name": "dw.fact"}])
        self.assertTrue(r["details"]["truncate"])
        self.assertEqual(r["details"]["columns"], [{"column": "c", "stream": "s"}])
        self.assertEqual(r["fields"]["mode"], "passthrough")

    def test_exec_sql(self):
        r = H["ExecSQL"](step_xml("ExecSQL", "<connection>dw</connection><sql>DELETE FROM a.b; INSERT INTO a.c SELECT * "
                                            "FROM a.d</sql><execute_each_row>N</execute_each_row>"))
        self.assertEqual([w["name"] for w in r["writes"]], ["a.b", "a.c"])
        self.assertEqual([x["name"] for x in r["reads"]], ["a.d"])
        self.assertFalse(r["details"]["execute_each_row"])

    def test_database_lookup(self):
        r = H["DBLookup"](step_xml("DBLookup", "<connection>dw</connection><lookup><schema>dw</schema><table>dim_x</table>"
                                              "<key><name>code</name><field>x_code</field><condition>=</condition></key>"
                                              "<value><name>x_key</name><rename>key</rename></value></lookup>"))
        self.assertEqual(r["reads"][0]["name"], "dw.dim_x")
        self.assertEqual(r["fields"], {"mode": "add", "names": ["key"], "complete": True})
        self.assertEqual(r["details"]["keys"][0]["column"], "x_code")

    def test_merge_join(self):
        r = H["MergeJoin"](step_xml("MergeJoin", "<join_type>LEFT OUTER</join_type><step1>A</step1><step2>B</step2>"
                                                "<keys_1><key>id</key></keys_1><keys_2><key>a_id</key></keys_2>"))
        self.assertEqual(r["targets"], {"left": "A", "right": "B"})
        self.assertEqual(r["details"]["left_keys"], ["id"])
        self.assertEqual(r["details"]["right_keys"], ["a_id"])
        self.assertEqual(r["fields"]["mode"], "join")

    def test_join_rows(self):
        r = H["JoinRows"](step_xml("JoinRows", "<main>A</main>"))
        self.assertEqual(r["fields"]["mode"], "join")
        self.assertEqual(r["details"]["main_step"], "A")

    def test_stream_lookup(self):
        r = H["StreamLookup"](step_xml("StreamLookup", "<from>Products</from><lookup><key><name>sku</name><field>sku</field>"
                                                      "</key><value><name>product_key</name><rename/></value></lookup>"))
        self.assertEqual(r["targets"], {"lookup": "Products"})
        self.assertEqual(r["fields"]["names"], ["product_key"])

    def test_calculator(self):
        r = H["Calculator"](step_xml("Calculator", "<calculation><field_name>total</field_name><calc_type>MULTIPLY</calc_type>"
                                                  "<field_a>q</field_a><field_b>p</field_b><remove>N</remove></calculation>"
                                                  "<calculation><field_name>tmp</field_name><calc_type>CONSTANT</calc_type>"
                                                  "<remove>Y</remove></calculation>"))
        self.assertEqual(r["fields"]["names"], ["total"])
        self.assertEqual(r["details"]["temporary_fields"], ["tmp"])
        self.assertEqual(r["details"]["calculations"][0]["calculation"], "MULTIPLY")

    def test_filter_rows(self):
        r = H["FilterRows"](step_xml("FilterRows", "<send_true_to>Yes</send_true_to><send_false_to>No</send_false_to>"
                                                  "<compare><condition><negate>N</negate><leftvalue>qty</leftvalue>"
                                                  "<function>&gt;</function><value><text>0</text></value></condition></compare>"))
        self.assertEqual(r["targets"], {"true": "Yes", "false": "No"})
        self.assertEqual(r["details"]["condition"], "qty > 0")

    def test_filter_rows_nested_condition(self):
        body = ("<compare><condition><negate>N</negate><conditions>"
                "<condition><negate>N</negate><leftvalue>a</leftvalue><function>=</function><rightvalue>b</rightvalue></condition>"
                "<condition><negate>N</negate><operator>OR</operator><leftvalue>c</leftvalue><function>IS NULL</function>"
                "</condition></conditions></condition></compare>")
        r = H["FilterRows"](step_xml("FilterRows", body))
        self.assertEqual(r["details"]["condition"], "(a = b OR c IS NULL)")

    def test_sort_rows(self):
        r = H["SortRows"](step_xml("SortRows", "<fields><field><name>d</name><ascending>N</ascending></field></fields>"))
        self.assertEqual(r["details"]["keys"], [{"field": "d", "ascending": False}])

    def test_group_by(self):
        r = H["GroupBy"](step_xml("GroupBy", "<group><field><name>store</name></field></group><fields><field>"
                                            "<aggregate>units</aggregate><subject>qty</subject><type>SUM</type></field></fields>"))
        self.assertEqual(r["fields"], {"mode": "source", "names": ["store", "units"], "complete": True})
        self.assertEqual(r["details"]["aggregates"][0]["function"], "SUM")

    def test_memory_group_by(self):
        r = H["MemoryGroupBy"](step_xml("MemoryGroupBy", "<group><field><name>k</name></field></group>"))
        self.assertEqual(r["fields"]["names"], ["k"])

    def test_javascript(self):
        script = ('var out = getVariable("REGION", "");\nsetVariable("ROWS_SEEN", 1, "r");\n'
                  'setVariable("FLAG", "x", "s");')
        r = H["ScriptValueMod"](step_xml("ScriptValueMod", f"<jsScripts><jsScript><jsScript_name>s</jsScript_name>"
                                                          f"<jsScript_script>{script}</jsScript_script></jsScript></jsScripts>"
                                                          "<fields><field><name>out</name><rename>out</rename>"
                                                          "<replace>N</replace></field><field><name>a</name><rename>b"
                                                          "</rename><replace>Y</replace></field></fields>"))
        self.assertEqual(r["variables_read"], ["REGION"])
        self.assertEqual(r["variables_set"], [{"name": "ROWS_SEEN", "scope": "root job"},
                                              {"name": "FLAG", "scope": "system"}])
        self.assertEqual(r["fields"]["names"], ["out"])
        self.assertEqual(r["fields"]["renamed"], {"a": "b"})
        self.assertEqual(r["details"]["lines"], 3)

    def test_text_file_input(self):
        r = H["TextFileInput"](step_xml("TextFileInput", "<separator>,</separator><header>Y</header><file><name>${DIR}/in"
                                                        "</name><filemask>.*\\.csv</filemask></file><fields><field><name>a"
                                                        "</name></field><field><name>b</name></field></fields>"))
        self.assertEqual(r["reads"], [{"kind": "file", "name": "${DIR}/in/.*\\.csv"}])
        self.assertEqual(r["fields"]["names"], ["a", "b"])

    def test_csv_input(self):
        r = H["CsvInput"](step_xml("CsvInput", "<filename>/data/x.csv</filename><fields><field><name>a</name></field></fields>"))
        self.assertEqual(r["reads"][0]["name"], "/data/x.csv")

    def test_text_file_output(self):
        r = H["TextFileOutput"](step_xml("TextFileOutput", "<file><name>/out/sales</name><extention>csv</extention></file>"
                                                          "<fields><field><name>a</name></field></fields>"))
        self.assertEqual(r["writes"], [{"kind": "file", "name": "/out/sales.csv"}])
        self.assertEqual(r["details"]["columns"], ["a"])

    def test_get_variables(self):
        r = H["GetVariable"](step_xml("GetVariable", "<fields><field><name>d</name><variable>${LOAD_DATE}</variable></field>"
                                                    "<field><name>h</name><variable>%%HOST%%</variable></field></fields>"))
        self.assertEqual(r["variables_read"], ["HOST", "LOAD_DATE"])
        self.assertEqual(r["fields"]["names"], ["d", "h"])

    def test_set_variables(self):
        r = H["SetVariable"](step_xml("SetVariable", "<fields><field><field_name>d</field_name><variable_name>LAST</variable_name>"
                                                    "<variable_type>ROOT_JOB</variable_type></field></fields>"))
        self.assertEqual(r["variables_set"], [{"name": "LAST", "scope": "root job"}])

    def test_select_values(self):
        r = H["SelectValues"](step_xml("SelectValues", "<fields><field><name>a</name><rename>b</rename></field>"
                                                      "<field><name>c</name></field><remove><name>z</name></remove></fields>"))
        self.assertEqual(r["fields"]["names"], ["b", "c"])
        self.assertEqual(r["fields"]["renamed"], {"a": "b"})

    def test_small_handlers(self):
        self.assertEqual(H["Dummy"](step_xml("Dummy", ""))["fields"]["mode"], "passthrough")
        self.assertEqual(H["Constant"](step_xml("Constant", "<fields><field><name>k</name></field></fields>"))["fields"]["names"],
                         ["k"])
        self.assertEqual(H["RowGenerator"](step_xml("RowGenerator", "<limit>5</limit>"))["details"]["limit"], "5")

    def test_handlers_survive_empty_steps(self):
        for type_id, handler in H.items():
            with self.subTest(type_id=type_id):
                result = handler(step_xml(type_id, ""))
                self.assertIn("fields", result)


if __name__ == "__main__":
    unittest.main()
