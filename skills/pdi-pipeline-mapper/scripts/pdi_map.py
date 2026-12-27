#!/usr/bin/env python3
"""pdi-pipeline-mapper: map Pentaho PDI jobs and transformations.

    python pdi_map.py jobs/jb_nightly_master.kjb --format md      # one job and everything it runs
    python pdi_map.py path/to/estate --out map/                     # every job and transformation in a folder
    python pdi_map.py path/to/estate --format html > estate.html
    python pdi_map.py path/to/estate --strict                       # exit 1 on errors, for CI

Python 3.11 or newer, standard library only. Credentials are redacted in every output.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pdi_core  # noqa: E402
import render_html  # noqa: E402
import render_md  # noqa: E402

FORMATS = ("json", "md", "html")


def to_json(model: dict) -> str:
    return json.dumps(model, indent=2, ensure_ascii=False) + "\n"


def render(model: dict, fmt: str, title: str | None, links: list[tuple[str, str]]) -> str:
    if fmt == "json":
        return to_json(model)
    if fmt == "md":
        return render_md.render(model, title)
    return render_html.render(model, title, links)


def _link(value: str) -> tuple[str, str]:
    if "=" not in value:
        raise argparse.ArgumentTypeError('use --link "Label=URL"')
    label, url = value.split("=", 1)
    return label.strip(), url.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pdi_map.py", description="Map Pentaho PDI jobs (.kjb) and transformations (.ktr).")
    ap.add_argument("inputs", nargs="+", help="a .kjb job, a .ktr transformation, or a folder of them")
    ap.add_argument("--format", choices=FORMATS, help="print one format to stdout (default md when --out is not given)")
    ap.add_argument("--out", help="write pdi-map.json, pdi-map.md and pdi-map.html to this folder")
    ap.add_argument("--properties", action="append", default=[],
                    help="a kettle.properties file to resolve variables from (repeatable; a kettle.properties at the "
                         "top of an input folder is read automatically)")
    ap.add_argument("--title", help="title for the Markdown report and the HTML page")
    ap.add_argument("--link", action="append", type=_link, default=[], help='add "Label=URL" to the HTML header')
    ap.add_argument("--strict", action="store_true", help="exit with code 1 if any error is found")
    args = ap.parse_args(argv)

    try:
        model = pdi_core.build_model(args.inputs, args.properties)
    except FileNotFoundError as exc:
        print(f"pdi_map.py: not found: {exc}", file=sys.stderr)
        return 2

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        for fmt, name in (("json", "pdi-map.json"), ("md", "pdi-map.md"), ("html", "pdi-map.html")):
            with open(os.path.join(args.out, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(render(model, fmt, args.title, args.link))
        s = model["summary"]
        print(f"Mapped {s['jobs']} jobs and {s['transformations']} transformations: {s['issues']['error']} errors, "
              f"{s['issues']['warning']} warnings. Wrote {args.out}", file=sys.stderr)
    if args.format or not args.out:
        sys.stdout.write(render(model, args.format or "md", args.title, args.link))
    if args.strict and model["summary"]["issues"]["error"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
