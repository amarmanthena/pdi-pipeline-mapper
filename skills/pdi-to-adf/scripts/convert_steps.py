"""Transformation to Mapping Data Flow: one handler per PDI step type.

A handler gets the step (as the mapper's model has it) and the streams that feed it, writes data flow script
lines, says which stream comes out, and rates the conversion. Steps with no handler become a placeholder that
keeps the flow connected and is rated rewrite by hand.
"""

from __future__ import annotations

import re

from adf_common import FlowScope, Rating, column, object_name, split_path, stream_name, variables_in

STEP_CONVERTERS: dict = {}

CALC = {"MULTIPLY": "{a} * {b}", "ADD": "{a} + {b}", "SUBTRACT": "{a} - {b}", "DIVIDE": "{a} / {b}",
        "COPY_OF_FIELD": "{a}", "SQUARE": "{a} * {a}", "ABS": "abs({a})", "ROUND_1": "round({a})",
        "ROUND_2": "round({a}, {b})", "NVL": "coalesce({a}, {b})", "ADD3": "{a} + {b} + {c}",
        "PERCENT_1": "100 * {a} / {b}", "REMAINDER_OF_DIVISION": "{a} % {b}", "UPPER_CASE": "upper({a})",
        "LOWER_CASE": "lower({a})", "STRING_LEN": "length({a})", "CONCAT": "concat({a}, {b})"}
AGG = {"SUM": "sum({f})", "AVERAGE": "avg({f})", "MIN": "min({f})", "MAX": "max({f})", "COUNT_ALL": "count()",
       "COUNT_ANY": "count()", "COUNT": "count({f})", "COUNT_DISTINCT": "countDistinct({f})", "FIRST": "first({f})",
       "LAST": "last({f})", "FIRST_INCL_NULL": "first({f}, true())", "LAST_INCL_NULL": "last({f}, true())",
       "MEDIAN": "percentile({f}, 50)", "STD_DEV": "stddev({f})"}
SIMPLE_CONDITION = re.compile(r"^[\w\s.'<>=!()+\-*/,]*$")


def converter(*type_ids):
    def wrap(fn):
        for t in type_ids:
            STEP_CONVERTERS[t] = fn
        return fn
    return wrap


class FlowBuilder:
    """Collects one data flow while its steps are converted."""

    def __init__(self, trans: dict, factory):
        self.t = trans
        self.factory = factory
        self.scope = FlowScope()
        self.used: set[str] = set()
        self.lines: list[str] = []
        self.sources: list[dict] = []
        self.sinks: list[dict] = []
        self.transformations: list[str] = []
        self.stream_params: dict[str, dict] = {}   # stream -> dataset parameters as PDI text
        self.pre_copies: list[dict] = []
        self.post_copies: list[dict] = []
        self.cache_vars: list[dict] = []
        self.out: dict[str, str] = {}               # step name -> stream reference downstream uses
        self.fields: dict[str, list | None] = {}
        self.split_refs: dict[tuple, str] = {}      # (filter step, target) -> stream reference
        self.items: list[dict] = []
        self.steps = {s["name"]: s for s in trans["steps"]}
        self.folded_errors: dict[str, str] = {}     # error target step -> the step whose error rows it took
        self.pre_sql: dict[str, list] = {}          # sink step -> SQL run before it writes

    # script writers
    def emit(self, inputs: list[str], body: str, name: str, kind: str = "transformation"):
        head = (", ".join(inputs) + " ") if inputs else ""
        text = f"{head}{body} ~> {name}"
        self.lines.extend(text.split("\n"))
        if kind == "transformation":
            self.transformations.append(name)

    def source(self, step_name: str, name: str, dataset: str, options: list[str], params: dict | None = None):
        self.sources.append({"dataset": {"referenceName": dataset, "type": "DatasetReference"}, "name": name,
                             "description": f"PDI step {step_name}"})
        if params:
            self.stream_params[name] = params
        body = "source(" + ",\n\t".join(["allowSchemaDrift: true", "validateSchema: false"] + options) + ")"
        self.emit([], body, name, kind="source")

    def sink(self, step_name: str, inp: str, name: str, dataset: str, options: list[str], params: dict | None = None):
        self.sinks.append({"dataset": {"referenceName": dataset, "type": "DatasetReference"}, "name": name,
                           "description": f"PDI step {step_name}"})
        if params:
            self.stream_params[name] = params
        body = "sink(" + ",\n\t".join(["allowSchemaDrift: true", "validateSchema: false"] + options) + ")"
        self.emit([inp], body, name, kind="sink")

    def cache_sink(self, inp: str, name: str):
        self.sinks.append({"name": name, "description": "cache sink that hands a value back to the pipeline"})
        self.emit([inp], "sink(validateSchema: false,\n\tskipDuplicateMapInputs: true,\n\tskipDuplicateMapOutputs: true,"
                         "\n\tstore: 'cache',\n\tformat: 'inline',\n\toutput: true,\n\tsaveOrder: 1)", name, kind="sink")

    def name(self, step_name: str, suffix: str = "") -> str:
        return stream_name(step_name + (" " + suffix if suffix else ""), self.used)


def _select(fields: list[str] | None, exclude=()) -> str | None:
    if not fields:
        return None
    cols = [column(f) for f in fields if f not in exclude]
    return "select(mapColumn(\n\t\t" + ",\n\t\t".join(cols) + "\n\t),\n\tskipDuplicateMapInputs: true,\n\tskipDuplicateMapOutputs: true)"


def _number(value: str) -> str | None:
    return value if re.fullmatch(r"-?\d+(\.\d+)?", (value or "").strip()) else None


def _literal(fb: FlowBuilder, value: str) -> str:
    return _number(value) or fb.scope.text(value)


def _added(step: dict) -> list[str]:
    before = set(step.get("fields_in") or [])
    return [f for f in step.get("fields_out") or [] if f not in before]


def _main_fields(fb: FlowBuilder, ins: list[str]) -> list | None:
    if not ins:
        return []
    return fb.fields.get(_step_of(fb, ins[0]))


def _condition(cond: str) -> tuple[str, bool]:
    """A PDI filter condition as a data flow expression. Returns (expression, converted cleanly)."""
    c = (cond or "").strip()
    if not c:
        return "true()", False
    clean = bool(SIMPLE_CONDITION.match(c)) and "IS " not in c.upper() and " IN " not in c.upper()
    out = re.sub(r"(?<![<>!=])=(?!=)", "==", c)
    out = out.replace("<>", "!=")
    out = re.sub(r"\bAND\b", "&&", out, flags=re.I)
    out = re.sub(r"\bOR\b", "||", out, flags=re.I)
    out = re.sub(r"\bNOT\b", "!", out, flags=re.I)
    return out, clean


# --- sources ------------------------------------------------------------------------------------------

@converter("TableInput")
def table_input(fb: FlowBuilder, step: dict, ins: list, r: Rating) -> str:
    conn = fb.factory.connection(step.get("connection"))
    name = fb.name(step["name"])
    sql = step.get("sql") or ""
    if step["details"].get("select_star"):
        r.review("SELECT * reads whatever columns the table has today, so the data flow's schema can drift",
                 "list the columns in the query")
    if step["details"].get("execute_each_row") or ins:
        r.rewrite("runs its query once per incoming row, which a data flow source can't do",
                  "use a Lookup and ForEach in the pipeline, or a join to the table")
    if conn["cloud"]:
        ds = fb.factory.query_dataset(conn)
        fb.source(step["name"], name, ds, ["isolationLevel: 'READ_UNCOMMITTED'", f"query: ({fb.scope.sql(sql)})",
                                           "format: 'query'"])
        r.ok(f"a data flow source that runs the same query on {conn['ls']}")
        target = f"source {name} (query on {conn['ls']})"
    else:
        folder = f"staging/{fb.t['name']}/{name}"
        fb.pre_copies.append({"step": step["name"], "stream": name, "connection": conn, "query": sql, "folder": folder})
        fb.source(step["name"], name, fb.factory.lake_dataset("parquet"), ["format: 'parquet'"], {"FolderPath": folder})
        r.review(f"data flows can't read {conn['adf_type']} through a self-hosted integration runtime, so a Copy "
                 f"activity stages the query to the lake ({folder}) before the data flow runs",
                 "check the staging Copy and its run time")
        target = f"Copy to lake, then source {name}"
    fb.fields[step["name"]] = step.get("fields_out") if step.get("fields_complete") else None
    fb.out[step["name"]] = name
    return target


def _file_source(fb: FlowBuilder, step: dict, ins: list, r: Rating, files: list[str]) -> str:
    name = fb.name(step["name"])
    if not files:
        r.rewrite("no file name was found in the step", "set the source's folder and file")
        files = [""]
    if len(files) > 1:
        r.review(f"reads {len(files)} file patterns; the source reads the first", "add a source per pattern, or a wildcard")
    folder, fname = split_path(files[0])
    sep = step["details"].get("separator") or ","
    fb.source(step["name"], name, fb.factory.lake_dataset("csv"),
              ["ignoreNoFilesFound: false"], {"FolderPath": folder, "FileName": fname, "Delimiter": sep})
    if ins or step["details"].get("accept_filenames_from"):
        r.rewrite("takes its file names from an incoming stream", "pass the file list from the pipeline with a ForEach")
    r.ok("a delimited text source on the lake")
    r.review("the file now lives in the lake instead of a server folder", "copy the files to the lake folder that the "
             "path maps to, or point the path variable at it")
    fb.fields[step["name"]] = step.get("fields_out") if step.get("fields_complete") else None
    fb.out[step["name"]] = name
    return f"source {name} (DelimitedText on the lake)"


@converter("TextFileInput")
def text_file_input(fb, step, ins, r):
    return _file_source(fb, step, ins, r, step["details"].get("files") or [])


@converter("CsvInput")
def csv_input(fb, step, ins, r):
    return _file_source(fb, step, ins, r, [step["details"].get("file") or ""])


@converter("RowGenerator")
def row_generator(fb, step, ins, r):
    return _placeholder_source(fb, step, r, "Generate rows has no data flow source; the converter left a placeholder",
                               "put the rows in a small file or table and read that")


def _placeholder_source(fb: FlowBuilder, step: dict, r: Rating, reason: str, todo: str) -> str:
    name = fb.name(step["name"])
    folder = f"todo/{fb.t['name']}/{name}"
    fb.source(step["name"], name, fb.factory.lake_dataset("parquet"), ["format: 'parquet'"], {"FolderPath": folder})
    r.rewrite(reason + f" (reads {folder})", todo)
    fb.fields[step["name"]] = None
    fb.out[step["name"]] = name
    return f"placeholder source {name}"


# --- row steps ----------------------------------------------------------------------------------------

@converter("Dummy")
def dummy(fb, step, ins, r):
    r.ok("does nothing, so the data flow skips it")
    _pass(fb, step, ins)
    return "nothing (rows pass through)"


def _pass(fb: FlowBuilder, step: dict, ins: list):
    fb.out[step["name"]] = ins[0] if ins else ""
    fb.fields[step["name"]] = _main_fields(fb, ins)


@converter("SortRows")
def sort_rows(fb, step, ins, r):
    name = fb.name(step["name"])
    keys = step["details"].get("keys") or []
    parts = [f"{'asc' if k.get('ascending', True) else 'desc'}({column(k['field'])}, true)" for k in keys]
    fb.emit(ins[:1], "sort(" + ", ".join(parts or ["asc(1, true)"]) + ")", name)
    r.ok("a Sort transformation")
    if step["details"].get("unique_rows"):
        r.review("PDI also removed duplicate rows", "add an Aggregate or a window to drop duplicates")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = _main_fields(fb, ins)
    return f"sort {name} (often not needed: ADF joins and lookups don't need sorted input)"


@converter("Calculator")
def calculator(fb, step, ins, r):
    name = fb.name(step["name"])
    cols = []
    for c in step["details"].get("calculations") or []:
        tpl = CALC.get(c.get("calculation"))
        a, b, cc = (column(c.get(k)) if c.get(k) else "" for k in ("a", "b", "c"))
        if tpl:
            cols.append(f"{column(c['field'])} = {tpl.format(a=a, b=b, c=cc)}")
        else:
            cols.append(f"{column(c['field'])} = toString(null())")
            r.rewrite(f"calculation {c.get('calculation')} has no direct data flow expression",
                      f"write the expression for {c['field']}")
    fb.emit(ins[:1], "derive(" + ",\n\t\t".join(cols or ["unused = 1"]) + ")", name)
    r.ok("a Derived Column with the same calculations")
    temp = step["details"].get("temporary_fields") or []
    fields = _main_fields(fb, ins)
    fields = None if fields is None else fields + [c["field"] for c in step["details"].get("calculations") or []]
    if temp:
        r.review("some results were temporary in PDI and are kept here", "drop them with a Select")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = fields
    return f"derived column {name}"


@converter("Constant")
def constants(fb, step, ins, r):
    name = fb.name(step["name"])
    added = _added(step)
    fb.emit(ins[:1], "derive(" + ",\n\t\t".join(f"{column(f)} = toString(null())" for f in added or ["constant"]) + ")", name)
    r.review("the constants' values are not read by the mapper, so the converter left them empty",
             "fill in each constant's value")
    fields = _main_fields(fb, ins)
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = None if fields is None else fields + added
    return f"derived column {name}"


@converter("GetVariable")
def get_variable(fb, step, ins, r):
    name = fb.name(step["name"])
    cols = [f"{column(f['field'])} = {fb.scope.text(f['variable'])}" for f in step["details"].get("fields") or []]
    if not ins:
        r.rewrite("with no input, Get variables makes one row; a data flow can't start from nothing",
                  "read the values as data flow parameters where they are used")
    fb.emit(ins[:1], "derive(" + ",\n\t\t".join(cols or ["unused = 1"]) + ")", name)
    r.ok("a Derived Column that reads data flow parameters the pipeline passes in")
    fields = _main_fields(fb, ins)
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = None if fields is None else fields + [f["field"] for f in step["details"].get("fields") or []]
    return f"derived column {name} (variables become data flow parameters)"


@converter("FilterRows")
def filter_rows(fb, step, ins, r):
    name = fb.name(step["name"])
    d = step["details"]
    expr, clean = _condition(d.get("condition") or "")
    if not clean:
        r.review(f"the condition \"{d.get('condition')}\" needs checking in data flow syntax", "check the expression")
    true_to, false_to = d.get("send_true_to"), d.get("send_false_to")
    fields = _main_fields(fb, ins)
    if true_to and false_to:
        fb.emit(ins[:1], f"split({expr},\n\tdisjoint: false)", name + "@(Yes, No)")
        fb.split_refs[(step["name"], true_to)] = name + "@Yes"
        fb.split_refs[(step["name"], false_to)] = name + "@No"
        fb.out[step["name"]] = name + "@Yes"
        r.ok("a Conditional Split with the true and false streams")
        target = f"conditional split {name}"
    else:
        cond = expr if true_to or not false_to else f"!({expr})"
        fb.emit(ins[:1], f"filter({cond})", name)
        fb.out[step["name"]] = name
        r.ok("a Filter")
        target = f"filter {name}"
    fb.fields[step["name"]] = fields
    return target


def _aggregate(fb, step, ins, r):
    name = fb.name(step["name"])
    d = step["details"]
    aggs = []
    for a in d.get("aggregates") or []:
        tpl = AGG.get(a.get("function"))
        if tpl:
            aggs.append(f"{column(a['as'])} = {tpl.format(f=column(a.get('field') or ''))}")
        else:
            aggs.append(f"{column(a['as'])} = first({column(a.get('field') or '')})")
            r.rewrite(f"aggregate {a.get('function')} has no direct equivalent", f"write the aggregate for {a['as']}")
    groups = ", ".join(column(g) for g in d.get("group_by") or [])
    fb.emit(ins[:1], f"aggregate(groupBy({groups}),\n\t" + ",\n\t".join(aggs or ["rows = count()"]) + ")", name)
    r.ok("an Aggregate with the same groups and totals")
    if d.get("all_rows"):
        r.review("PDI kept every row next to its totals", "use a Window transformation instead of the Aggregate")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = list(d.get("group_by") or []) + [a["as"] for a in d.get("aggregates") or []]
    return f"aggregate {name}"


converter("GroupBy", "MemoryGroupBy")(_aggregate)


@converter("SelectValues")
def select_values(fb, step, ins, r):
    name = fb.name(step["name"])
    d = step["details"]
    renamed = d.get("renamed") or {}
    if d.get("selected"):
        back = {new: old for old, new in renamed.items()}
        cols = [f"{column(f)} = {column(back[f])}" if f in back else column(f) for f in d["selected"]]
        fields = list(d["selected"])
    else:
        main = _main_fields(fb, ins)
        if main is None:
            r.review("the field list upstream is not known, so removed fields can't be listed out", "list the columns")
            cols, fields = ["each(match(true()))"], None
        else:
            keep = [f for f in main if f not in (d.get("removed") or [])]
            cols = [f"{column(renamed[f])} = {column(f)}" if f in renamed else column(f) for f in keep]
            fields = [renamed.get(f, f) for f in keep]
    fb.emit(ins[:1], "select(mapColumn(\n\t\t" + ",\n\t\t".join(cols) + "\n\t),\n\tskipDuplicateMapInputs: true,"
            "\n\tskipDuplicateMapOutputs: true)", name)
    r.ok("a Select with the same columns and renames")
    if d.get("metadata_changed"):
        r.review("PDI also changed field types or formats", "add a Derived Column with the casts")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = fields
    return f"select {name}"


@converter("ScriptValueMod")
def javascript(fb, step, ins, r):
    name = fb.name(step["name"])
    d = step["details"]
    new = d.get("new_fields") or _added(step)
    lines = sum(len((s.get("script") or "").splitlines()) for s in d.get("scripts") or [])
    fb.emit(ins[:1], "derive(" + ",\n\t\t".join(f"{column(f)} = toString(null())" for f in new or ["script_output"]) + ")",
            name)
    r.rewrite(f"JavaScript ({lines} lines) has no data flow equivalent; the converter left a Derived Column with "
              f"empty {', '.join(new) or 'outputs'}",
              "rewrite the logic as data flow expressions, or move it to a notebook or Azure Function",
              size="XL" if lines > 40 else "L")
    sets = [v["name"] for v in step.get("variables_set") or []]
    if sets:
        r.review(f"the script also sets {', '.join(sets)}", "decide whether the pipeline needs the value")
    if any(s["kind"] in ("plain_text", "obfuscated") for s in step.get("secrets") or []) or "***" in str(d.get("scripts")):
        r.review("the script holds a typed-in key, which the converter did not copy", "keep the key in Key Vault")
    fields = _main_fields(fb, ins)
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = None if fields is None else fields + [f for f in new if f not in fields]
    return f"placeholder derived column {name}"


@converter("SetVariable")
def set_variable(fb, step, ins, r):
    """Set variables hands a value from a row back to the job; a cache sink does the same for the pipeline."""
    for v in step["details"].get("variables") or []:
        name = fb.name(step["name"], v["name"])
        agg = fb.name(step["name"], v["name"] + " value")
        fb.emit(ins[:1], f"aggregate({column(v['name'])} = first({column(v.get('from_field') or v['name'])}))", agg)
        fb.cache_sink(agg, name)
        fb.cache_vars.append({"var": v["name"], "sink": name, "step": step["name"], "scope": v.get("scope")})
    r.review("a cache sink hands the value back to the pipeline, which sets a pipeline variable from the data "
             "flow's output; PDI expects exactly one row here and this takes the first",
             "check the value arrives in the pipeline variable")
    _pass(fb, step, ins)
    return "cache sink, then Set Variable in the pipeline"


# --- joins and lookups --------------------------------------------------------------------------------

def _qualified_select(fields: list | None, main: str, main_fields: list, other: str, other_fields: list) -> str | None:
    if not fields:
        return None
    cols = []
    for f in fields:
        if f in main_fields and f in other_fields:
            cols.append(f"{column(f)} = {main.split('@')[0]}@{column(f)}")
        else:
            cols.append(column(f))
    return "select(mapColumn(\n\t\t" + ",\n\t\t".join(cols) + "\n\t),\n\tskipDuplicateMapInputs: true,\n\tskipDuplicateMapOutputs: true)"


@converter("MergeJoin")
def merge_join(fb, step, ins, r):
    name = fb.name(step["name"])
    d = step["details"]
    left = fb.out.get(d.get("left_step") or "") or (ins[0] if ins else "")
    right = fb.out.get(d.get("right_step") or "") or (ins[1] if len(ins) > 1 else "")
    wired = {hp["from"] for hp in fb.t["hops"] if hp["to"] == step["name"] and not hp.get("broken") and hp.get("enabled", True)}
    if d.get("left_step") and fb.out.get(d["left_step"]) and d["left_step"] not in wired:
        r.review(f"the hop from {d['left_step']} is broken in PDI, so rows never reached the join; the converter wired "
                 f"the join's own left step setting instead", "confirm the left input")
    kind = {"INNER": "inner", "LEFT OUTER": "left", "RIGHT OUTER": "right", "FULL OUTER": "outer"}.get(
        (d.get("join_type") or "INNER").upper(), "inner")
    conds = [f"{left.split('@')[0]}@{column(a)} == {right.split('@')[0]}@{column(b)}"
             for a, b in zip(d.get("left_keys") or [], d.get("right_keys") or [])]
    joined = fb.name(step["name"], "rows")
    fb.emit([left, right], f"join({' && '.join(conds) or 'true()'},\n\tjoinType:'{kind}',\n\tmatchType:'exact',"
                           f"\n\tignoreSpaces: false,\n\tbroadcast: 'auto')", joined)
    lf, rf = fb.fields.get(_step_of(fb, left)) or [], fb.fields.get(_step_of(fb, right)) or []
    fields = None if fb.fields.get(_step_of(fb, left)) is None or fb.fields.get(_step_of(fb, right)) is None else \
        lf + [f for f in rf if f not in lf]
    sel = _qualified_select(fields, left, lf, right, rf)
    if sel:
        fb.emit([joined], sel, name)
    else:
        name = joined
        r.review("one side's columns are not known, so the join keeps both copies of shared columns",
                 "add a Select after the join")
    r.ok("a Join; ADF does not need the inputs sorted")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = fields
    return f"join {name}"


def _step_of(fb: FlowBuilder, ref: str) -> str:
    """The step whose rows a stream reference carries."""
    for k, v in fb.out.items():
        if v == ref:
            return k
    base = ref.split("@")[0]
    for k, v in fb.out.items():
        if v and v.split("@")[0] == base:
            return k
    return ref


@converter("JoinRows")
def join_rows(fb, step, ins, r):
    name = fb.name(step["name"])
    if len(ins) < 2:
        r.rewrite("a cartesian join needs two inputs", "wire both inputs")
        _pass(fb, step, ins)
        return "nothing"
    fb.emit(ins[:2], "join(true(),\n\tjoinType:'cross',\n\tbroadcast: 'auto')", name)
    r.ok("a cross Join")
    r.review("PDI joins every row to every row; check the row counts", "check the size of both inputs")
    a, b = fb.fields.get(_step_of(fb, ins[0])), fb.fields.get(_step_of(fb, ins[1]))
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = None if a is None or b is None else a + [f for f in b if f not in a]
    return f"cross join {name}"


@converter("StreamLookup")
def stream_lookup(fb, step, ins, r):
    d = step["details"]
    lookup = fb.out.get(d.get("lookup_step") or "")
    main = next((i for i in ins if i != lookup), "")
    if not lookup:
        r.rewrite("the lookup step was not found", "wire the lookup stream")
        _pass(fb, step, ins)
        return "nothing"
    return _lookup(fb, step, r, main, lookup, d.get("keys") or [], d.get("values") or [], "lookup_field", "field")


def _lookup(fb, step, r, main, lookup, keys, values, key_attr, value_attr):
    name = fb.name(step["name"])
    cond = " && ".join(f"{main.split('@')[0]}@{column(k['stream'])} == {lookup.split('@')[0]}@{column(k[key_attr])}"
                       for k in keys) or "true()"
    looked = fb.name(step["name"], "match")
    fb.emit([main, lookup], f"lookup({cond},\n\tmultiple: false,\n\tpickup: 'any',\n\tbroadcast: 'auto')", looked)
    defaults = []
    for v in values:
        out = v.get("as") or v[value_attr]
        if v.get("default") not in (None, ""):
            defaults.append(f"{column(out)} = coalesce({column(out)}, {_literal(fb, v['default'])})")
    renames = {v[value_attr]: v.get("as") for v in values if v.get("as") and v.get("as") != v[value_attr]}
    if renames:
        r.review("PDI renamed looked-up values", "check the renamed columns")
    cur = looked
    if defaults:
        cur = fb.name(step["name"], "defaults")
        fb.emit([looked], "derive(" + ",\n\t\t".join(defaults) + ")", cur)
    mf = fb.fields.get(_step_of(fb, main))
    lf = fb.fields.get(_step_of(fb, lookup)) or []
    fields = None if mf is None else mf + [v.get("as") or v[value_attr] for v in values if (v.get("as") or v[value_attr]) not in mf]
    sel = _qualified_select(fields, main, mf or [], lookup, lf) if fields else None
    if sel:
        fb.emit([cur], sel, name)
        cur = name
    r.ok("a Lookup that keeps the first match, with the same defaults when nothing matches")
    fb.out[step["name"]] = cur
    fb.fields[step["name"]] = fields
    return f"lookup {cur}"


@converter("DBLookup")
def db_lookup(fb, step, ins, r):
    d = step["details"]
    conn = fb.factory.connection(step.get("connection"))
    table = ".".join(x for x in (d.get("schema"), d.get("table")) if x)
    keys = d.get("keys") or []
    values = d.get("values") or []
    cols = [f"{k['column']} AS lkp_{k['column']}" for k in keys] + [f"{v['column']} AS {v.get('as') or v['column']}"
                                                                       for v in values]
    sql = f"SELECT {', '.join(cols) or '*'} FROM {table}"
    fake = {"name": step["name"] + " table", "connection": step.get("connection"), "sql": sql, "details": {},
            "fields_out": [f"lkp_{k['column']}" for k in keys] + [v.get("as") or v["column"] for v in values],
            "fields_complete": True}
    table_input(fb, fake, [], Rating())
    lookup_ref = fb.out[fake["name"]]
    fb.fields[fake["name"]] = fake["fields_out"]
    if any(k.get("condition", "=") != "=" for k in keys):
        r.review("some lookup keys compare with something other than =", "check the lookup condition")
    if d.get("fail_on_multiple"):
        r.review("PDI failed when a key matched several rows; the Lookup keeps any one", "check the table's keys")
    if d.get("eat_row_on_failure"):
        r.review("PDI dropped rows with no match", "add a Filter on the looked-up key")
    main = ins[0] if ins else ""
    keys2 = [{"stream": k["stream"], "column": f"lkp_{k['column']}"} for k in keys]
    vals2 = [{"column": v.get("as") or v["column"], "as": v.get("as") or v["column"], "default": v.get("default")}
             for v in values]
    target = _lookup(fb, step, r, main, lookup_ref, keys2, vals2, "column", "column")
    fields = fb.fields.get(step["name"])
    if fields:
        fb.fields[step["name"]] = [f for f in fields if not f.startswith("lkp_")]
    if not conn["cloud"]:
        r.review("the lookup table is staged to the lake first, like a table input on this database")
    return target + f" on {table}"


# --- sinks --------------------------------------------------------------------------------------------

@converter("TableOutput")
def table_output(fb, step, ins, r):
    d = step["details"]
    conn = fb.factory.connection(step.get("connection"))
    name = fb.name(step["name"])
    opts = ["deletable:false", "insertable:true", "updateable:false", "upsertable:false",
            f"truncate:{'true' if d.get('truncate') else 'false'}", "format: 'table'"]
    pre = fb.pre_sql.get(step["name"])
    if pre:
        opts.append("preSQLs:[" + ", ".join(fb.scope.sql(s) for s in pre) + "]")
    if d.get("specify_fields") and d.get("columns"):
        opts.append("mapColumn(\n\t\t" + ",\n\t\t".join(
            f"{column(c['column'])} = {column(c['field'])}" if isinstance(c, dict) else column(str(c)) for c in d["columns"])
            + "\n\t)")
    opts += ["skipDuplicateMapInputs: true", "skipDuplicateMapOutputs: true"]
    err = step.get("error_handling")
    if err and err.get("enabled"):
        opts.append("errorHandlingOption: 'allErrors'")
        r.review(f"PDI sent failed rows to {err['target']}; the sink continues on error instead",
                 f"turn on Output rejected data in the sink and point it where {err['target']} wrote")
    else:
        opts.append("errorHandlingOption: 'stopOnFirstError'")
    table = ".".join(x for x in (d.get("schema"), d.get("table")) if x)
    if conn["cloud"]:
        fb.sink(step["name"], ins[0] if ins else "", name, fb.factory.table_dataset(conn), opts,
                {"SchemaName": d.get("schema") or "dbo", "TableName": d.get("table") or ""})
        r.ok(f"a sink to {table} on {conn['ls']}")
        target = f"sink {name} ({table})"
    else:
        folder = f"staging/{fb.t['name']}/{name}"
        fb.sink(step["name"], ins[0] if ins else "", name, fb.factory.lake_dataset("parquet"), ["format: 'parquet'"],
                {"FolderPath": folder})
        fb.post_copies.append({"step": step["name"], "stream": name, "connection": conn, "table": table, "folder": folder,
                               "schema": d.get("schema") or "", "name": d.get("table") or ""})
        r.review(f"data flows can't write {conn['adf_type']} through a self-hosted runtime, so the rows go to the lake "
                 f"and a Copy activity loads {table} after the data flow", "check the Copy into the table")
        target = f"sink to lake, then Copy into {table}"
    if d.get("truncate"):
        r.ok("truncates first, as PDI did")
    fb.fields[step["name"]] = _main_fields(fb, ins)
    fb.out[step["name"]] = name
    return target


@converter("TextFileOutput")
def text_file_output(fb, step, ins, r):
    d = step["details"]
    name = fb.name(step["name"])
    folder, fname = split_path(d.get("file") or "")
    opts = [f"partitionFileNames:[({fb.scope.text(fname)})]", "umask: 0022", "preCommands: []", "postCommands: []"]
    if d.get("columns"):
        opts.append("mapColumn(\n\t\t" + ",\n\t\t".join(column(c) for c in d["columns"]) + "\n\t)")
    opts += ["skipDuplicateMapInputs: true", "skipDuplicateMapOutputs: true", "partitionBy('hash', 1)"]
    fb.sink(step["name"], ins[0] if ins else "", name, fb.factory.lake_dataset("csv"), opts,
            {"FolderPath": folder, "FileName": fname, "Delimiter": d.get("separator") or ","})
    r.ok("a delimited text sink that writes one file to the lake")
    if d.get("append"):
        r.review("PDI appended to the file; data flow sinks replace it", "write a new file per run, or union first")
    if d.get("add_date") or d.get("add_time"):
        r.review("PDI added the date or time to the file name", "add it to the file name expression")
    if (d.get("split_every") or "0") not in ("0", ""):
        r.review("PDI split the output every N rows", "set the sink's partitioning")
    fb.fields[step["name"]] = _main_fields(fb, ins)
    fb.out[step["name"]] = name
    return f"sink {name} ({fname or 'file'})"


@converter("ExecSQL")
def exec_sql(fb, step, ins, r):
    """SQL with no hops runs once before rows flow. The nearest equivalent is a pre-SQL script on a sink."""
    if ins or step["details"].get("execute_each_row"):
        r.rewrite("runs SQL for each row, which a data flow can't do", "move it to a Script activity, or a sink with "
                  "update or upsert")
        _pass(fb, step, ins)
        return "nothing"
    sink = next((s for s in fb.t["steps"] if s["type"] == "TableOutput" and s.get("connection") == step.get("connection")
                 and any(w["key"] == x["key"] for w in s["writes"] for x in step["writes"])), None)
    sink = sink or next((s for s in fb.t["steps"] if s["type"] == "TableOutput"
                         and s.get("connection") == step.get("connection")), None)
    if sink is None:
        r.rewrite("runs SQL at the start, and there is no sink on the same database to run it from",
                  "move it to a Script activity before the data flow")
        fb.out[step["name"]] = ""
        fb.fields[step["name"]] = []
        return "nothing"
    fb.pre_sql.setdefault(sink["name"], []).append(step.get("sql") or "")
    r.review(f"runs once before rows flow; the converter put it in the pre-SQL script of {sink['name']}, which runs just "
             "before that sink writes", "check nothing else needs it to run earlier")
    fb.out[step["name"]] = ""
    fb.fields[step["name"]] = []
    return f"pre-SQL script on {sink['name']}"


# --- the builder --------------------------------------------------------------------------------------

def _unknown(fb: FlowBuilder, step: dict, ins: list, r: Rating) -> str:
    if not ins:
        return _placeholder_source(fb, step, r, f"{step['label']} has no converter yet and its settings were not read",
                                   "build this source by hand (ADF has an Excel dataset, for example)")
    name = fb.name(step["name"])
    fb.emit(ins[:1], "derive(pdi_todo = 'converted by hand')", name)
    r.rewrite(f"{step['label']} has no converter yet; the converter left a Derived Column so the flow stays connected",
              "rewrite the step")
    fb.out[step["name"]] = name
    fb.fields[step["name"]] = None
    return f"placeholder {name}"


def _order(fb: FlowBuilder, inputs: dict) -> list[str]:
    order, done = [], set()
    names = [s["name"] for s in fb.t["steps"]]
    deps = {n: {i for i in inputs.get(n, [])} for n in names}
    for _ in range(len(names) + 1):
        progressed = False
        for n in names:
            if n not in done and deps[n] <= done:
                order.append(n)
                done.add(n)
                progressed = True
        if not progressed:
            break
    order += [n for n in names if n not in done]
    return order


def build_dataflow(trans: dict, factory) -> FlowBuilder:
    fb = FlowBuilder(trans, factory)
    steps = fb.steps
    inputs: dict[str, list[str]] = {}     # step -> upstream step names, hop order
    filter_from: dict[str, str] = {}     # target -> filter step
    for hp in trans["hops"]:
        if not hp.get("enabled", True) or hp.get("broken") or hp["from"] not in steps or hp["to"] not in steps:
            continue
        if hp.get("error"):
            fb.folded_errors[hp["to"]] = hp["from"]
            continue
        inputs.setdefault(hp["to"], []).append(hp["from"])
        if hp.get("label") in ("true", "false"):
            filter_from[hp["to"]] = hp["from"]
    for s in trans["steps"]:
        d = s.get("details") or {}
        for key in ("left_step", "right_step", "lookup_step"):
            if d.get(key) in steps and d[key] not in inputs.setdefault(s["name"], []):
                inputs[s["name"]].append(d[key])
    order = _order(fb, inputs)
    # ExecSQL steps run first so their SQL is known when the sinks are written
    order = [n for n in order if steps[n]["type"] == "ExecSQL"] + [n for n in order if steps[n]["type"] != "ExecSQL"]
    for n in order:
        step = steps[n]
        r = Rating()
        if n in fb.folded_errors:
            src = fb.folded_errors[n]
            r.review(f"took the error rows of {src}; in ADF that is the sink's rejected-data output, not a separate sink",
                     f"turn on Output rejected data in {src}'s sink")
            fb.items.append(_item(step, r, f"rejected rows of {src}'s sink"))
            fb.out[n] = ""
            fb.fields[n] = None
            continue
        ins = []
        for up in inputs.get(n, []):
            ref = fb.split_refs.get((up, n)) or fb.out.get(up)
            if ref:
                ins.append(ref)
        fn = STEP_CONVERTERS.get(step["type"])
        multi_ok = step["type"] in ("MergeJoin", "StreamLookup", "JoinRows")
        if len(ins) > 1 and not multi_ok:
            u = fb.name(n, "union")
            fb.emit(ins, "union(byName: true)", u)
            r.review(f"PDI mixes the rows of {len(ins)} hops into this step; ADF needs an explicit Union, added here",
                     "check the Union")
            for up in inputs.get(n, []):
                if fb.out.get(up) in ins:
                    fb.fields.setdefault(u, fb.fields.get(up))
            fb.out[u] = u
            fb.fields[u] = fb.fields.get(inputs[n][0])
            ins = [u]
        try:
            target = fn(fb, step, ins, r) if fn else _unknown(fb, step, ins, r)
        except (KeyError, TypeError, IndexError) as exc:   # a step whose settings are not as expected
            r.rewrite(f"the converter could not read this step's settings ({exc.__class__.__name__})", "convert it by hand")
            _pass(fb, step, ins)
            target = "nothing"
        if any(not (hp.get("enabled", True)) for hp in trans["hops"] if hp["to"] == n or hp["from"] == n):
            r.review("a disabled hop touches this step and was left out", "decide whether it should run")
        if any(hp.get("broken") for hp in trans["hops"] if hp["from"] == n or hp["to"] == n) and step["type"] != "MergeJoin":
            r.review("a hop that touches this step names a step that no longer exists, and was left out",
                     "check the flow around it")
        unset = [v for v in step.get("variables_read") or [] if fb.factory.never_set(v) and not fb.factory.is_secret(v)]
        if unset:
            r.review(f"reads {', '.join(unset)}, which nothing in PDI sets; it becomes a data flow parameter with an "
                     "empty default", f"give {', '.join(unset)} a real value")
        fb.items.append(_item(step, r, target))
    _close_dangling(fb)
    return fb


def _close_dangling(fb: FlowBuilder):
    """Every stream must end in a sink. A stream nothing reads gets a review note on its step."""
    read = set()
    for line in fb.lines:
        m = re.match(r"^([A-Za-z0-9_@, ]+?) (?:[a-z]+\()", line)
        if m:
            for part in m.group(1).split(","):
                read.add(part.strip().split("@")[0])
    sink_names = {s["name"] for s in fb.sinks}
    for item in fb.items:
        ref = fb.out.get(item["name"], "")
        base = ref.split("@")[0]
        if base and base not in read and base not in sink_names:
            item["rating"].review("nothing reads this step's rows, and a data flow stream must end in a sink",
                                  "add a sink or remove the step")


def _item(step: dict, r: Rating, target: str) -> dict:
    return {"kind": "step", "name": step["name"], "pdi_type": step["type"], "pdi_label": step["label"],
            "adf": target, "rating": r}


def dataflow_json(fb: FlowBuilder, name: str, folder: str) -> dict:
    params = [f"\t{p} as string ('')" for p in sorted(fb.scope.params)]
    head = (["parameters{"] + [p + ("," if i < len(params) - 1 else "") for i, p in enumerate(params)] + ["}"]) if params else []
    return {
        "name": name,
        "properties": {
            "type": "MappingDataFlow",
            "folder": {"name": folder},
            "description": f"Converted from PDI transformation {fb.t['path']} by pdi-to-adf. "
                           + (fb.t.get("description") or ""),
            "typeProperties": {"sources": fb.sources, "sinks": fb.sinks,
                               "transformations": [{"name": t} for t in fb.transformations],
                               "scriptLines": head + fb.lines},
        },
    }


def dataflow_name(trans: dict) -> str:
    return object_name(trans["name"])


__all__ = ["build_dataflow", "dataflow_json", "dataflow_name", "STEP_CONVERTERS", "variables_in"]
