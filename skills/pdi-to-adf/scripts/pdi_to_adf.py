#!/usr/bin/env python3
"""pdi-to-adf: convert Pentaho PDI jobs and transformations into Azure Data Factory pipelines and data flows.

    python pdi_to_adf.py path/to/estate --out adf/                  # factory JSON, backlog and plan
    python pdi_to_adf.py jobs/jb_nightly.kjb --out adf/ --factory adf-sales
    python pdi_to_adf.py path/to/estate --format md                  # just the plan, to stdout
    python pdi_to_adf.py path/to/estate --out adf/ --strict          # exit 1 if the converted factory fails its checks

--out writes adf/ (pipeline, dataflow, dataset, linkedService, trigger, integrationRuntime and factory folders,
laid out the way ADF keeps them in git), backlog.csv, migration-plan.json, migration-plan.md and
migration-plan.html. Python 3.11 or newer, standard library only. No credential reaches any output.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(HERE)), "pdi-pipeline-mapper", "scripts"))

import adf_convert  # noqa: E402
import pdi_core  # noqa: E402
import render_plan  # noqa: E402

FORMATS = ("json", "md", "csv", "html")


def _link(value: str) -> tuple[str, str]:
    if "=" not in value:
        raise argparse.ArgumentTypeError('use --link "Label=URL"')
    label, url = value.split("=", 1)
    return label.strip(), url.strip()


def _hours(value: str) -> dict:
    out = {}
    for part in value.split(","):
        k, _, v = part.partition("=")
        if k.strip().upper() not in ("S", "M", "L", "XL"):
            raise argparse.ArgumentTypeError("use --hours S=1,M=4,L=8,XL=16")
        out[k.strip().upper()] = float(v)
    return out


def dumps(obj) -> str:
    return json.dumps(obj, indent=4, ensure_ascii=False) + "\n"


def render(result: dict, fmt: str, args) -> str:
    plan = result["plan"]
    if fmt == "json":
        return json.dumps(plan, indent=2, ensure_ascii=False) + "\n"
    if fmt == "md":
        return render_plan.render_md(plan, args.title)
    if fmt == "csv":
        return render_plan.render_csv(plan)
    return render_plan.render_html(plan, result["files"], args.title, args.link, args.map_url)


def write(result: dict, out: str, args) -> int:
    factory = os.path.join(out, "adf")
    for rel, obj in result["files"].items():
        path = os.path.join(factory, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(dumps(obj))
    for fmt, name in (("json", "migration-plan.json"), ("md", "migration-plan.md"), ("csv", "backlog.csv"),
                      ("html", "migration-plan.html")):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render(result, fmt, args))
    return len(result["files"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pdi_to_adf.py", description="Convert PDI jobs and transformations to ADF.")
    ap.add_argument("inputs", nargs="+", help="a .kjb job, a .ktr transformation, or a folder of them")
    ap.add_argument("--out", help="write the factory JSON, backlog.csv and the migration plan to this folder")
    ap.add_argument("--format", choices=FORMATS, help="print the plan in one format to stdout")
    ap.add_argument("--properties", action="append", default=[], help="a kettle.properties file (repeatable)")
    ap.add_argument("--factory", help="the factory's name (default adf-pdi-migration)")
    ap.add_argument("--lake-url", help="the ADLS Gen2 account URL that takes the place of the PDI server's folders")
    ap.add_argument("--container", help="the lake container the PDI file paths map into (default pdi)")
    ap.add_argument("--key-vault-url", help="the Key Vault URL the linked services read passwords from")
    ap.add_argument("--time-zone", help="the time zone for triggers, as ADF names it (default UTC)")
    ap.add_argument("--hours", type=_hours, help="hours per size, for example S=1,M=4,L=8,XL=16")
    ap.add_argument("--title", help="title for the plan")
    ap.add_argument("--link", action="append", type=_link, default=[], help='add "Label=URL" to the page header')
    ap.add_argument("--map-url", help="URL of the pdi-pipeline-mapper page for this estate, to link each step to it")
    ap.add_argument("--strict", action="store_true", help="exit with code 1 if the converted factory fails its checks")
    args = ap.parse_args(argv)

    try:
        model = pdi_core.build_model(args.inputs, args.properties)
    except FileNotFoundError as exc:
        print(f"pdi_to_adf.py: not found: {exc}", file=sys.stderr)
        return 2
    result = adf_convert.convert(model, factory=args.factory, lake_url=args.lake_url, container=args.container,
                                 key_vault_url=args.key_vault_url, time_zone=args.time_zone, hours=args.hours)
    plan = result["plan"]
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        n = write(result, args.out, args)
        s = plan["summary"]
        print(f"Converted {plan['source']['jobs']} jobs and {plan['source']['transformations']} transformations into "
              f"{n} ADF files. {s['steps_and_entries_by_rating']['as_is']} steps convert as is, "
              f"{s['steps_and_entries_by_rating']['review']} need review, {s['steps_and_entries_by_rating']['rewrite']} need "
              f"a rewrite; {s['hours']:g} hours in the backlog. Wrote {args.out}", file=sys.stderr)
    if args.format or not args.out:
        sys.stdout.write(render(result, args.format or "md", args))
    for c in plan["checks"]:
        print(f"pdi_to_adf.py: check failed: {c['message']}", file=sys.stderr)
    if args.strict and plan["checks"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
