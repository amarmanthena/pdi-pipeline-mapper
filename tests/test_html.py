import json
import re
import shutil
import subprocess
import tempfile
import unittest

from helpers import ESTATE, Estate, ktr, step
import pdi_core
import render_html


class HtmlTests(unittest.TestCase):
    def test_model_round_trips_through_the_page(self):
        model = pdi_core.build_model([ESTATE])
        page = render_html.render(model, "T")
        data = re.search(r'<script id="model" type="application/json">(.*?)</script>', page, re.S).group(1)
        self.assertEqual(json.loads(data), model)

    def test_text_cannot_break_out_of_the_page(self):
        evil = "</script><script>alert(1)</script>"
        with Estate({"t.ktr": ktr(step("A", "Dummy", f"<description>{evil.replace('<', '&lt;')}</description>"))}) as e:
            model = e.model()
        page = render_html.render(model, "<b>title</b>", [("x", "https://example.test/")])
        self.assertNotIn(evil, page)
        self.assertNotIn("<b>title</b>", page)
        self.assertEqual(page.count("<script"), 3)

    def test_no_outside_resources(self):
        page = render_html.render(pdi_core.build_model([ESTATE]), "T")
        self.assertNotRegex(page, r'<(script|link|img)[^>]+(src|href)=')
        self.assertNotIn("innerHTML", page)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_script_parses(self):
        page = render_html.render(pdi_core.build_model([ESTATE]), "T")
        script = page.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
            fh.write(script)
        subprocess.run(["node", "--check", fh.name], check=True)


if __name__ == "__main__":
    unittest.main()
