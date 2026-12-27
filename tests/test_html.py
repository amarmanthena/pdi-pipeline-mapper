import json
import re
import shutil
import subprocess
import tempfile
import unittest

from helpers import ESTATE, Estate, ktr, step
import adf_convert
import pdi_core
import render_html
import render_plan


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


    def test_switching_views_resets_the_scroll(self):
        page = render_html.render(pdi_core.build_model([ESTATE]), "T")
        script = page.rsplit("<script>", 1)[1]
        self.assertIn('newView("f:" + f.path);', script)
        self.assertIn('newView("estate");', script)
        self.assertIn("reveal(t.s);", script)


class PlanPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = adf_convert.convert(pdi_core.build_model([ESTATE]))
        cls.page = render_plan.render_html(cls.result["plan"], cls.result["files"], "T", [("x", "https://example.test/")], "../")

    def test_plan_and_files_round_trip(self):
        plan = re.search(r'<script id="plan" type="application/json">(.*?)</script>', self.page, re.S).group(1)
        adf = re.search(r'<script id="adf" type="application/json">(.*?)</script>', self.page, re.S).group(1)
        self.assertEqual(json.loads(plan), self.result["plan"])
        self.assertEqual(json.loads(adf), self.result["files"])

    def test_no_outside_resources_and_no_markup_from_data(self):
        self.assertNotRegex(self.page, r'<(script|link|img)[^>]+(src|href)=')
        self.assertNotIn("innerHTML", self.page)
        self.assertEqual(self.page.count("<script"), 4)

    def test_text_cannot_break_out(self):
        evil = "</script><script>alert(1)</script>"
        with Estate({"t.ktr": ktr(step(evil.replace("<", "&lt;"), "Dummy"))}) as e:
            r = adf_convert.convert(e.model())
        page = render_plan.render_html(r["plan"], r["files"], "<b>t</b>")
        self.assertNotIn(evil, page)
        self.assertNotIn("<b>t</b>", page)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_script_parses(self):
        script = self.page.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as fh:
            fh.write(script)
        subprocess.run(["node", "--check", fh.name], check=True)


if __name__ == "__main__":
    unittest.main()
