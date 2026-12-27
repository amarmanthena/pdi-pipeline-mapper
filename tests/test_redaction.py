"""No credential from a job, transformation or kettle.properties file appears in any output."""

import io
import os
import re
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout

from helpers import ESTATE, Estate, hop, kjb, ktr, start, step, jhop
import pdi_core
import pdi_map
import pdi_to_adf

SECRET_TAG = re.compile(r"password|passwd|passphrase|pwd|secret|token|apikey|api_key|keyfilepass", re.I)


def outputs(paths):
    texts = []
    for fmt in ("json", "md", "html"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            pdi_map.main([*paths, "--format", fmt])
        texts.append(buf.getvalue())
    return texts


def converter_outputs(paths):
    """Every file the converter writes: the ADF JSON, the backlog and the plan in each format."""
    import tempfile
    texts = []
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        pdi_to_adf.main([*paths, "--out", tmp])
        for dirpath, _, names in os.walk(tmp):
            for n in names:
                with open(os.path.join(dirpath, n), encoding="utf-8") as fh:
                    texts.append(fh.read())
    return texts


def secrets_in(folder):
    """Every typed-in secret in the folder, read straight from the XML and properties, the way an attacker would."""
    found = set()
    for dirpath, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(dirpath, n)
            if n.endswith((".kjb", ".ktr")):
                for el in ET.parse(path).getroot().iter():
                    value = (el.text or "").strip()
                    if SECRET_TAG.search(el.tag) and value and not value.startswith("${"):
                        found.add(value)
                    if el.tag == "jsScript_script":
                        found.update(re.findall(r'apiKey = "([^"]+)"', el.text or ""))
            if n == "kettle.properties":
                with open(path, encoding="utf-8") as fh:
                    for line in fh:
                        key, _, value = line.strip().partition("=")
                        if SECRET_TAG.search(key) and value:
                            found.add(value)
    pieces = set(found)
    for s in found:
        if s.startswith("Encrypted "):
            pieces.add(s.split(None, 1)[1])
    return pieces


class RedactionTests(unittest.TestCase):
    def test_sample_estate_secrets_never_appear(self):
        secrets = secrets_in(ESTATE)
        self.assertGreaterEqual(len(secrets), 6, secrets)  # the sample plants at least this many
        for text in outputs([ESTATE]) + outputs([os.path.join(ESTATE, "jobs", "jb_nightly_master.kjb")]):
            for secret in secrets:
                self.assertNotIn(secret, text)

    def test_converter_output_has_no_secrets(self):
        secrets = secrets_in(ESTATE)
        texts = converter_outputs([ESTATE])
        self.assertGreaterEqual(len(texts), 30)
        for text in texts:
            for secret in secrets:
                self.assertNotIn(secret, text)

    def test_secrets_in_every_place_are_scrubbed(self):
        conn = ("<connection><name>c</name><server>h</server><type>POSTGRESQL</type><username>u</username>"
                "<password>plainPass123</password><attributes><attribute><code>EXTRA_OPTION_POSTGRESQL.password</code>"
                "<attribute>attrPass456</attribute></attribute></attributes></connection>")
        trans = ktr(step("In", "TableInput", "<connection>c</connection><sql>SELECT 1 FROM t -- password=sqlPass789"
                                              "</sql>")
                    + step("JS", "ScriptValueMod", "<jsScripts><jsScript><jsScript_script>var token = 'jsTok3n!';"
                                                    "</jsScript_script></jsScript></jsScripts>")
                    + step("Http", "HTTP", "<httpPassword>httpPass000</httpPassword>"),
                    hop("In", "JS") + hop("JS", "Http"), conn)
        job = kjb(start() + "<entry><name>Mail</name><type>MAIL</type><auth_password>Encrypted 2be98afc86aa7f2e4cb7"
                  "</auth_password></entry><entry><name>Ftp</name><type>FTP</type><password>ftpPass111</password></entry>",
                  jhop("START", "Mail", "always") + jhop("Mail", "Ftp"),
                  extra="<slaveservers><slaveserver><name>s</name><password>slavePass222</password></slaveserver>"
                        "</slaveservers>")
        with Estate({"t.ktr": trans, "j.kjb": job, "kettle.properties": "DB_SECRET=propSecret333\nHOST=x\n"}) as e:
            texts = outputs([e.path()]) + converter_outputs([e.path()])
            model = pdi_core.build_model([e.path()])
        for secret in ("plainPass123", "attrPass456", "sqlPass789", "jsTok3n!", "httpPass000", "2be98afc86aa7f2e4cb7",
                       "ftpPass111", "slavePass222", "propSecret333"):
            for text in texts:
                self.assertNotIn(secret, text)
        hardcoded = [i for i in model["issues"] if i["code"] == "HARDCODED_PASSWORD"]
        self.assertGreaterEqual(len(hardcoded), 7)

    def test_password_kind_is_described(self):
        self.assertEqual(pdi_core.classify_secret("${DW_PASSWORD}"),
                         {"present": True, "kind": "variable", "variables": ["DW_PASSWORD"]})
        self.assertEqual(pdi_core.classify_secret("Encrypted 2be98afc"), {"present": True, "kind": "obfuscated"})
        self.assertEqual(pdi_core.classify_secret("x"), {"present": True, "kind": "plain_text"})
        self.assertEqual(pdi_core.classify_secret(""), {"present": False, "kind": "none"})

    def test_variable_passwords_are_not_flagged(self):
        conn = "<connection><name>c</name><password>${P}</password></connection>"
        with Estate({"t.ktr": ktr(step("A", "Dummy"), extra=conn)}) as e:
            m = e.model()
        self.assertNotIn("HARDCODED_PASSWORD", [i["code"] for i in m["issues"]])
        self.assertEqual(m["files"]["t.ktr"]["connections"][0]["password"]["kind"], "variable")


if __name__ == "__main__":
    unittest.main()
