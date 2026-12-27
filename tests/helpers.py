"""Shared helpers for the tests: import path, sample paths and tiny PDI files built in a temp folder."""

import os
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "pdi-pipeline-mapper", "scripts")
CONVERT_SCRIPTS = os.path.join(ROOT, "skills", "pdi-to-adf", "scripts")
ESTATE = os.path.join(ROOT, "examples", "estate")
OUTPUT = os.path.join(ROOT, "examples", "output")
sys.path.insert(0, SCRIPTS)
sys.path.insert(1, CONVERT_SCRIPTS)

import pdi_core  # noqa: E402


def step_xml(type_id: str, body: str, name: str = "S") -> ET.Element:
    """One <step> element, as a handler sees it."""
    return ET.fromstring(f"<step><name>{name}</name><type>{type_id}</type>{body}</step>")


def entry_xml(type_id: str, body: str, name: str = "E") -> ET.Element:
    return ET.fromstring(f"<entry><name>{name}</name><type>{type_id}</type>{body}</entry>")


def ktr(steps: str, hops: str = "", extra: str = "", params: str = "") -> str:
    return (f"<transformation><info><name>t</name><parameters>{params}</parameters></info>{extra}"
            f"<order>{hops}</order>{steps}</transformation>")


def hop(frm: str, to: str, enabled: str = "Y") -> str:
    return f"<hop><from>{frm}</from><to>{to}</to><enabled>{enabled}</enabled></hop>"


def step(name: str, type_id: str, body: str = "") -> str:
    return f"<step><name>{name}</name><type>{type_id}</type>{body}</step>"


def kjb(entries: str, hops: str = "", params: str = "", extra: str = "") -> str:
    return f"<job><name>j</name><parameters>{params}</parameters>{extra}<entries>{entries}</entries><hops>{hops}</hops></job>"


def start() -> str:
    return "<entry><name>START</name><type>SPECIAL</type><start>Y</start><dummy>N</dummy><schedulerType>0</schedulerType></entry>"


def jhop(frm: str, to: str, cond: str = "success") -> str:
    ev = "N" if cond == "failure" else "Y"
    un = "Y" if cond == "always" else "N"
    return (f"<hop><from>{frm}</from><to>{to}</to><enabled>Y</enabled><evaluation>{ev}</evaluation>"
            f"<unconditional>{un}</unconditional></hop>")


class Estate:
    """A temporary folder of PDI files."""

    def __init__(self, files: dict[str, str]):
        self.dir = tempfile.TemporaryDirectory()
        for rel, body in files.items():
            path = os.path.join(self.dir.name, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)

    def path(self, rel: str = "") -> str:
        return os.path.join(self.dir.name, rel)

    def model(self, *rels: str) -> dict:
        targets = [self.path(r) for r in rels] or [self.dir.name]
        return pdi_core.build_model(targets)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.dir.cleanup()


def codes(model: dict) -> list[str]:
    return [i["code"] for i in model["issues"]]
