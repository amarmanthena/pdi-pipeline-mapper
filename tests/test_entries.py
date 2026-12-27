"""Job entry handlers."""

import unittest

from helpers import entry_xml
import pdi_entries

H = pdi_entries.ENTRY_HANDLERS


class EntryHandlerTests(unittest.TestCase):
    def test_start_schedule(self):
        r = H["SPECIAL"](entry_xml("SPECIAL", "<start>Y</start><dummy>N</dummy><schedulerType>3</schedulerType>"
                                             "<hour>5</hour><minutes>0</minutes><weekDay>1</weekDay>"))
        self.assertEqual(r["details"]["schedule"], {"type": "weekly", "repeat": False, "at": "05:00", "day": "Monday"})

    def test_transformation_call(self):
        r = H["TRANS"](entry_xml("TRANS", "<specification_method>filename</specification_method><filename>a.ktr</filename>"
                                         "<parameters><pass_all_parameters>N</pass_all_parameters><parameter><name>D"
                                         "</name><value>${D}</value></parameter></parameters>"))
        self.assertEqual(r["call"]["kind"], "transformation")
        self.assertEqual(r["call"]["filename"], "a.ktr")
        self.assertFalse(r["call"]["pass_all"])
        self.assertEqual(r["call"]["parameters"], [{"name": "D", "value": "${D}", "from_field": ""}])

    def test_job_call_from_repository(self):
        r = H["JOB"](entry_xml("JOB", "<specification_method>rep_name</specification_method><jobname>sub</jobname>"
                                     "<directory>/etl</directory>"))
        self.assertEqual(r["call"]["repository"], {"name": "sub", "directory": "/etl", "reference": None})

    def test_sql_entry(self):
        r = H["SQL"](entry_xml("SQL", "<connection>dw</connection><sql>TRUNCATE TABLE stg.x</sql>"))
        self.assertEqual(r["writes"], [{"kind": "table", "connection": "dw", "name": "stg.x"}])

    def test_sql_from_file(self):
        r = H["SQL"](entry_xml("SQL", "<sqlfromfile>Y</sqlfromfile><sqlfilename>/sql/a.sql</sqlfilename>"))
        self.assertEqual(r["reads"], [{"kind": "file", "name": "/sql/a.sql"}])

    def test_set_variables_entry(self):
        r = H["SET_VARIABLES"](entry_xml("SET_VARIABLES", "<fields><field><variable_name>A</variable_name><variable_value>1"
                                                         "</variable_value><variable_type>ROOT_JOB</variable_type></field>"
                                                         "</fields>"))
        self.assertEqual(r["variables_set"], [{"name": "A", "scope": "root job"}])

    def test_mail_keeps_no_password(self):
        r = H["MAIL"](entry_xml("MAIL", "<server>smtp</server><auth_password>hunter22</auth_password><use_auth>Y</use_auth>"))
        self.assertNotIn("hunter22", repr(r))
        self.assertTrue(r["details"]["authentication"])

    def test_file_entries(self):
        self.assertEqual(H["FILE_EXISTS"](entry_xml("FILE_EXISTS", "<filename>/in/a</filename>"))["reads"][0]["name"], "/in/a")
        self.assertEqual(H["DELETE_FILE"](entry_xml("DELETE_FILE", "<filename>/in/a</filename>"))["writes"][0]["name"], "/in/a")

    def test_small_entries(self):
        self.assertEqual(H["ABORT"](entry_xml("ABORT", "<message>stop</message>"))["details"]["message"], "stop")
        self.assertEqual(H["WRITE_TO_LOG"](entry_xml("WRITE_TO_LOG", "<loglevel>Error</loglevel>"))["details"]["level"], "Error")
        self.assertEqual(H["SFTP"](entry_xml("SFTP", "<servername>h</servername>"))["details"]["server"], "h")
        self.assertIn("script", H["EVAL"](entry_xml("EVAL", "<script>true</script>"))["details"])

    def test_handlers_survive_empty_entries(self):
        for type_id, handler in H.items():
            with self.subTest(type_id=type_id):
                self.assertIn("details", handler(entry_xml(type_id, "")))


if __name__ == "__main__":
    unittest.main()
