"""Job to pipeline: one handler per PDI job entry type, and the hop to dependency wiring.

A handler turns one entry into zero or more activities. It names the activity that failure hops hang from
(main) and the one success hops hang from (tail), which differ when an entry needs a few activities, such as a
staging Copy before a data flow. An entry with no activities (START, Success, a check with no converter) passes
its dependencies through to what follows it.
"""

from __future__ import annotations

from adf_common import (PipelineScope, Rating, activity_name, escape_outside, glob_from_regex, interpolated, object_name,
                        param_name, split_path)

ENTRY_CONVERTERS: dict = {}
CONDITION = {"success": "Succeeded", "failure": "Failed", "unconditional": "Completed"}


def converter(*type_ids):
    def wrap(fn):
        for t in type_ids:
            ENTRY_CONVERTERS[t] = fn
        return fn
    return wrap


def ref(kind: str, name: str, params: dict | None = None) -> dict:
    out = {"referenceName": name, "type": kind}
    if params is not None:
        out["parameters"] = params
    return out


POLICY = {"timeout": "0.12:00:00", "retry": 0, "retryIntervalInSeconds": 30, "secureOutput": False, "secureInput": False}


class Node:
    """The activities one entry became."""

    def __init__(self, activities: list[dict], main: str, tail: str, target: str):
        self.activities = activities
        self.main = main
        self.tail = tail
        self.target = target
        self.heads = [a["name"] for a in activities if not a["dependsOn"]]


class PipelineBuilder:
    def __init__(self, job: dict, factory, conv):
        self.job = job
        self.factory = factory
        self.conv = conv
        self.scope = PipelineScope(factory.globals, {p["name"]: p.get("default", "") for p in job.get("parameters") or []})
        self.used: set[str] = set()
        self.items: list[dict] = []
        self.nodes: dict[str, Node | None] = {}
        self.ratings: dict[str, Rating] = {}
        self.targets: dict[str, str] = {}
        # variables this job sets, known before any expression is translated
        for e in job.get("entries") or []:
            for v in e.get("variables_set") or []:
                if e["type"] == "SET_VARIABLES":
                    self.scope.set_variable(v["name"])
            if e["type"] == "TRANS" and e.get("call"):
                fb = conv.flows.get(e["call"])
                for cv in (fb.cache_vars if fb else []):
                    self.scope.set_variable(cv["var"])

    def name(self, text: str) -> str:
        return activity_name(text, self.used)

    def act(self, name: str, typ: str, tp: dict, depends: list | None = None, **extra) -> dict:
        a = {"name": name, "type": typ, "dependsOn": [{"activity": d, "dependencyConditions": ["Succeeded"]}
                                                       for d in depends or []]}
        if typ not in ("SetVariable", "Fail", "ExecutePipeline", "Validation", "IfCondition"):
            a["policy"] = dict(POLICY)
        a.update(extra)
        a["userProperties"] = []
        a["typeProperties"] = tp
        return a

    def df_value(self, pdi_text: str) -> dict:
        """A PDI value passed to a data flow string parameter: a pipeline expression that yields a quoted string."""
        s = interpolated(self.scope.text(pdi_text))
        s = escape_outside(s, lambda p: p.replace("\\", "\\\\").replace("'", "\\'"))
        return {"value": "'" + s + "'", "type": "Expression"}

    def placeholder(self, entry: dict, r: Rating, reason: str, todo: str) -> Node:
        n = self.name(entry["name"])
        r.rewrite(reason, todo)
        a = self.act(n, "Fail", {"message": f"Not converted yet: PDI entry {entry['name']} ({entry['label']}). "
                                            f"{reason[:1].upper() + reason[1:]}.",
                                 "errorCode": "PDI_NOT_CONVERTED"})
        a["description"] = "Placeholder from pdi-to-adf: fails on purpose until this entry is rewritten."
        return Node([a], n, n, "placeholder Fail activity")


def _short(call: dict) -> str:
    name = (call.get("path") or call.get("filename") or "unknown").replace("\\", "/")
    return name.rsplit("/", 1)[-1]


# --- entries ------------------------------------------------------------------------------------------

def _passthrough(target: str):
    def fn(pb, entry, r):
        r.ok(target)
        return None
    return fn


converter("SUCCESS")(_passthrough("not needed: an ADF pipeline succeeds when its last activity does"))
converter("DUMMY")(_passthrough("does nothing, so it is left out"))


@converter("SPECIAL")
def special(pb, entry, r):
    if entry["details"].get("start"):
        r.ok("the pipeline's start")
    else:
        r.ok("a dummy entry, left out")
    return None


@converter("SET_VARIABLES")
def set_variables(pb, entry, r):
    acts, prev = [], None
    for v in entry["details"].get("variables") or []:
        n = pb.name(f"{entry['name']} {v['name']}" if len(entry["details"]["variables"]) > 1 else entry["name"])
        value = pb.scope.text(v.get("value") or "")
        acts.append(pb.act(n, "SetVariable", {"variableName": param_name(v["name"]), "value": value},
                           [prev] if prev else None))
        prev = n
        if (v.get("scope") or "").lower() in ("jvm", "valid in the java virtual machine", "system"):
            r.review(f"PDI set {v['name']} for the whole server", "pass it as a parameter wherever it is read")
    r.ok("Set Variable activities; called pipelines and data flows get the values as parameters")
    if not acts:
        return None
    return Node(acts, prev, prev, "Set Variable")


def _callee_params(pb, entry, callee_params: dict, declared: set | None) -> tuple[dict, list[str]]:
    call = next((c for c in pb.job["calls"] if c["entry"] == entry["name"]), None) or {}
    explicit = {p["name"]: p for p in call.get("parameters") or []}
    dropped = [p for p in explicit if declared is not None and p not in declared]
    out = {}
    for n, spec in callee_params.items():
        p = explicit.get(spec["pdi"])
        if p and p.get("from_field"):
            out[n] = "${" + spec["pdi"] + "}"
        else:
            out[n] = (p.get("value") if p and p.get("value") else "${" + spec["pdi"] + "}")
    return out, dropped


@converter("JOB")
def job_entry(pb, entry, r):
    call = next((c for c in pb.job["calls"] if c["entry"] == entry["name"]), None) or {}
    if call.get("status") != "found":
        return pb.placeholder(entry, r, f"the job it runs ({_short(call)}) was not found",
                              "find the job, map and convert it, and swap this for Execute Pipeline")
    callee = pb.conv.pipeline_for(call["path"])
    if callee is None:
        return pb.placeholder(entry, r, "the job it runs calls back into this one", "break the loop")
    pname, cparams = callee
    values, dropped = _callee_params(pb, entry, cparams, {v["pdi"] for v in cparams.values()})
    params = {n: pb.scope.text(v) for n, v in values.items()}
    n = pb.name(entry["name"])
    d = entry["details"]
    a = pb.act(n, "ExecutePipeline", {"pipeline": ref("PipelineReference", pname), "waitOnCompletion": bool(d.get("wait_for_finish", True)),
                                      "parameters": params})
    r.ok(f"Execute Pipeline {pname}, passing {len(params)} parameter{'s' if len(params) != 1 else ''}")
    if d.get("run_each_row"):
        r.rewrite("PDI ran the job once per incoming row", "wrap it in a ForEach over a Lookup")
    if not d.get("wait_for_finish", True):
        r.review("PDI did not wait for the job to finish", "check what runs after it")
    return Node([a], n, n, f"Execute Pipeline {pname}")


@converter("TRANS")
def trans_entry(pb, entry, r):
    call = next((c for c in pb.job["calls"] if c["entry"] == entry["name"]), None) or {}
    if call.get("status") != "found":
        return pb.placeholder(entry, r, f"the transformation it runs ({_short(call)}) was not found",
                              "find the transformation, map and convert it, and swap this for Execute Data Flow")
    fb, dfname = pb.conv.flows[call["path"]], pb.conv.flow_names[call["path"]]
    trans = pb.conv.files[call["path"]]
    declared = {p["name"] for p in trans.get("parameters") or []}
    explicit = {p["name"]: p for p in call.get("parameters") or []}
    dropped = [p for p in explicit if p not in declared]
    if dropped:
        r.review(f"PDI passes {', '.join(dropped)}, which the transformation does not declare, so the value never "
                 "arrived; the converter leaves it out", "check whether the data flow needs it")
    acts = []
    copies = []
    for c in fb.pre_copies:
        cn = pb.name(f"Stage {c['step']}")
        conn = c["connection"]
        copies.append(cn)
        acts.append(pb.act(cn, "Copy", {
            "source": {"type": conn["source_type"], conn["query_key"]: pb.scope.text(c["query"])},
            "sink": {"type": "ParquetSink", "storeSettings": {"type": "AzureBlobFSWriteSettings"},
                     "formatSettings": {"type": "ParquetWriteSettings"}},
            "enableStaging": False},
            inputs=[ref("DatasetReference", pb.factory.query_dataset(conn), {})],
            outputs=[ref("DatasetReference", pb.factory.lake_dataset("parquet"), {"FolderPath": c["folder"]})]))
    n = pb.name(entry["name"])
    params = {}
    for p, var in sorted(fb.scope.params.items()):
        p_explicit = explicit.get(var)
        params[p] = pb.df_value(p_explicit["value"] if p_explicit and p_explicit.get("value") else "${" + var + "}")
    ds_params = {stream: {k: pb.scope.text(v) for k, v in vals.items()} for stream, vals in fb.stream_params.items()}
    edf = pb.act(n, "ExecuteDataFlow", {
        "dataflow": {"referenceName": dfname, "type": "DataFlowReference", "parameters": params,
                     "datasetParameters": ds_params},
        "compute": {"coreCount": 8, "computeType": "General"}, "traceLevel": "Fine"}, copies)
    acts.append(edf)
    tail = n
    for cv in fb.cache_vars:
        sn = pb.name(f"Set {cv['var']} from {entry['name']}")
        acts.append(pb.act(sn, "SetVariable", {
            "variableName": param_name(cv["var"]),
            "value": {"value": f"@string(activity('{n}').output.runStatus.output.{cv['sink']}.value[0].{cv['var']})",
                      "type": "Expression"}}, [tail]))
        tail = sn
        r.review(f"the transformation sets {cv['var']} for the job; the pipeline reads it from the data flow's cache "
                 "sink output", "check the expression after a test run")
    for c in fb.post_copies:
        cn = pb.name(f"Load {c['table']}")
        conn = c["connection"]
        acts.append(pb.act(cn, "Copy", {
            "source": {"type": "ParquetSource", "storeSettings": {"type": "AzureBlobFSReadSettings", "recursive": True}},
            "sink": {"type": conn["sink_type"]}, "enableStaging": False},
            [tail],
            inputs=[ref("DatasetReference", pb.factory.lake_dataset("parquet"), {"FolderPath": c["folder"]})],
            outputs=[ref("DatasetReference", pb.factory.table_dataset(conn), {"SchemaName": c["schema"], "TableName": c["name"]})]))
        tail = cn
    if copies or fb.post_copies:
        r.review("the entry became several activities; a failure hop only covers the data flow itself",
                 "check the failure path also covers the staging Copy activities")
    r.ok(f"Execute Data Flow {dfname}")
    if entry["details"].get("run_each_row"):
        r.rewrite("PDI ran the transformation once per incoming row", "wrap it in a ForEach over a Lookup")
    return Node(acts, n, tail, f"Execute Data Flow {dfname}")


@converter("SQL")
def sql_entry(pb, entry, r):
    conn = pb.factory.connection(entry.get("connection"))
    n = pb.name(entry["name"])
    a = pb.act(n, "Script", {"scripts": [{"type": "NonQuery", "text": pb.scope.text(entry.get("sql") or "")}],
                             "scriptBlockExecutionTimeout": "02:00:00"},
               linkedServiceName=ref("LinkedServiceReference", conn["ls"]))
    r.ok(f"a Script activity on {conn['ls']}")
    if not conn["script"]:
        r.review(f"the Script activity does not support {conn['adf_type']}", "use a Lookup or a stored procedure instead")
    return Node([a], n, n, f"Script on {conn['ls']}")


@converter("FILE_EXISTS")
def file_exists(pb, entry, r):
    folder, fname = split_path(entry["details"].get("file") or "")
    n = pb.name(entry["name"])
    a = pb.act(n, "Validation", {"dataset": ref("DatasetReference", pb.factory.lake_dataset("binary"),
                                                 {"FolderPath": pb.scope.text(folder), "FileName": pb.scope.text(fname)}),
                                 "timeout": "0.00:01:00", "sleep": 10})
    r.review("a Validation activity: it fails when the file is not there, so the failure hop still runs; it waits up "
             "to a minute where PDI checked once", "set the timeout you want")
    r.review("the file now lives in the lake instead of a server folder", "point the path at the lake folder")
    return Node([a], n, n, "Validation (file exists)")


@converter("ABORT")
def abort(pb, entry, r):
    n = pb.name(entry["name"])
    msg = entry["details"].get("message") or f"Stopped by {entry['name']}"
    a = pb.act(n, "Fail", {"message": pb.scope.text(msg), "errorCode": "PDI_ABORT"})
    r.ok("a Fail activity with the same message")
    return Node([a], n, n, "Fail")


@converter("WRITE_TO_LOG")
def write_to_log(pb, entry, r):
    n = pb.name(entry["name"])
    pb.scope.variables["pdi_log"] = "pdi_log"
    msg = entry["details"].get("message") or ""
    a = pb.act(n, "SetVariable", {"variableName": "pdi_log", "value": pb.scope.text(msg)})
    r.review("ADF has no log entry; the message goes into a pipeline variable, which shows in the run's output",
             "send it to Log Analytics or a table if you need it kept")
    return Node([a], n, n, "Set Variable pdi_log")


@converter("MAIL")
def mail(pb, entry, r):
    d = entry["details"]
    n = pb.name(entry["name"])
    url = pb.factory.add_global("ALERT_WEBHOOK_URL", "")
    pb.scope.used_globals.add(url)

    def j(text):
        return escape_outside(interpolated(pb.scope.text(text or "")), lambda p: p.replace("\\", "\\\\").replace('"', '\\"'))
    body = ('{"to":"' + j(d.get("to")) + '","subject":"' + j(d.get("subject")) +
            '","pipeline":"@{pipeline().Pipeline}","runId":"@{pipeline().RunId}"}')
    a = pb.act(n, "WebActivity", {"method": "POST", "url": {"value": f"@pipeline().globalParameters.{url}", "type": "Expression"},
                                  "headers": {"Content-Type": "application/json"},
                                  "body": {"value": body, "type": "Expression"}})
    r.review("ADF has no mail activity; a Web activity posts the message to a Logic App that sends the mail",
             "build the Logic App and keep its URL in Key Vault, since the URL carries a signature")
    if d.get("attach_log"):
        r.review("PDI attached the job log", "link to the ADF run in the mail instead")
    return Node([a], n, n, "Web activity to a Logic App")


def _transfer(pb, entry, r, direction: str):
    d = entry["details"]
    ls, remote = pb.factory.file_server(entry, "Sftp" if entry["type"].startswith("SFTP") else "FtpServer")
    n = pb.name(entry["name"])
    wildcard, exact = glob_from_regex(d.get("wildcard") or "*")
    if not exact:
        r.review(f"the PDI wildcard {d.get('wildcard')} is a regular expression; ADF wildcards are simpler",
                 "check the file pattern")
    lake = ref("DatasetReference", pb.factory.lake_dataset("binary"),
               {"FolderPath": pb.scope.text(d.get("local_directory") or ""), "FileName": ""})
    far = ref("DatasetReference", remote, {"FolderPath": pb.scope.text(d.get("remote_directory") or "")})
    read_type = "SftpReadSettings" if entry["type"].startswith("SFTP") else "FtpReadSettings"
    if direction == "get":
        tp = {"source": {"type": "BinarySource", "storeSettings": {"type": read_type, "recursive": False,
                                                                   "wildcardFileName": wildcard,
                                                                   "deleteFilesAfterCompletion": False},
                         "formatSettings": {"type": "BinaryReadSettings"}},
              "sink": {"type": "BinarySink", "storeSettings": {"type": "AzureBlobFSWriteSettings"}}}
        a = pb.act(n, "Copy", tp, inputs=[far], outputs=[lake])
    else:
        tp = {"source": {"type": "BinarySource", "storeSettings": {"type": "AzureBlobFSReadSettings", "recursive": False,
                                                                   "wildcardFileName": wildcard}},
              "sink": {"type": "BinarySink", "storeSettings": {"type": "SftpWriteSettings"}}}
        a = pb.act(n, "Copy", tp, inputs=[lake], outputs=[far])
    r.review(f"a Copy activity between {ls} and the lake; the password comes from Key Vault", "add the secret to Key "
             "Vault and check the host key")
    return Node([a], n, n, "Copy (file transfer)")


converter("SFTP", "FTP")(lambda pb, e, r: _transfer(pb, e, r, "get"))
converter("SFTPPUT")(lambda pb, e, r: _transfer(pb, e, r, "put"))


@converter("DELETE_FILE", "DELETE_FILES")
def delete_file(pb, entry, r):
    d = entry["details"]
    files = d.get("files") or [d.get("file") or ""]
    folder, fname = split_path(files[0])
    n = pb.name(entry["name"])
    a = pb.act(n, "Delete", {"dataset": ref("DatasetReference", pb.factory.lake_dataset("binary"),
                                             {"FolderPath": pb.scope.text(folder), "FileName": pb.scope.text(fname)}),
                             "enableLogging": False})
    r.review("a Delete activity on the lake", "point the path at the lake folder")
    if len(files) > 1:
        r.review(f"PDI deleted {len(files)} patterns; this deletes the first", "add a Delete per pattern")
    return Node([a], n, n, "Delete")


@converter("SHELL")
def shell(pb, entry, r):
    return pb.placeholder(entry, r, "ADF can't run a shell script", "run it from a Custom activity on Azure Batch, an "
                          "Azure Function, or retire it")


@converter("EVAL", "SIMPLE_EVAL")
def evaluate(pb, entry, r):
    return pb.placeholder(entry, r, "an evaluation that picks the success or failure path maps to an If Condition, "
                          "which needs the following activities moved inside it", "build the If Condition by hand")


@converter("HTTP")
def http(pb, entry, r):
    return pb.placeholder(entry, r, "downloading a file over HTTP needs a Copy activity with an HTTP linked service",
                          "build the HTTP linked service and Copy")


# --- wiring -------------------------------------------------------------------------------------------

def _reachable(job: dict) -> set[str]:
    starts = [e["name"] for e in job["entries"] if e.get("start")]
    seen, todo = set(starts), list(starts)
    while todo:
        cur = todo.pop()
        for hp in job["hops"]:
            if hp["from"] == cur and hp.get("enabled", True) and not hp.get("broken") and hp["to"] not in seen:
                seen.add(hp["to"])
                todo.append(hp["to"])
    return seen


def _success_reach(job: dict, a: str, b: str) -> bool:
    seen, todo = {a}, [a]
    while todo:
        cur = todo.pop()
        for hp in job["hops"]:
            if hp["from"] == cur and hp.get("condition") == "success" and hp.get("enabled", True) and not hp.get("broken"):
                if hp["to"] == b:
                    return True
                if hp["to"] not in seen:
                    seen.add(hp["to"])
                    todo.append(hp["to"])
    return False


def build_pipeline(job: dict, factory, conv) -> PipelineBuilder:
    pb = PipelineBuilder(job, factory, conv)
    entries = {e["name"]: e for e in job["entries"]}
    reach = _reachable(job)
    for e in job["entries"]:
        r = Rating()
        pb.ratings[e["name"]] = r
        if e["name"] not in reach:
            r.review("nothing reaches it from START, so it never runs in PDI; the converter left it out",
                     "drop it, or wire it in and convert it", size="S")
            pb.nodes[e["name"]] = None
            pb.targets[e["name"]] = "nothing (never runs)"
            continue
        fn = ENTRY_CONVERTERS.get(e["type"])
        if fn is None:
            r.rewrite(f"{e['label']} has no converter yet and its settings were not read; the converter left it out "
                      "and wired what follows to what came before it", "convert it by hand")
            node = None
        else:
            node = fn(pb, e, r)
        pb.nodes[e["name"]] = node
        pb.targets[e["name"]] = node.target if node else "nothing (passes through)"
        unset = [v for v in e.get("variables_read") or [] if factory.never_set(v) and not factory.is_secret(v)]
        secret_unset = [v for v in e.get("variables_read") or [] if factory.never_set(v) and factory.is_secret(v)]
        if secret_unset:
            r.review(f"PDI never sets {', '.join(secret_unset)}, so the password was always empty there",
                     "put the real password in Key Vault")
        if unset:
            r.review(f"reads {', '.join(unset)}, which nothing in PDI sets; it becomes a parameter with an empty default",
                     f"give {', '.join(unset)} a real value")
        outs = [hp for hp in job["hops"] if hp["from"] == e["name"]]
        if any(hp.get("broken") for hp in outs):
            gone = ", ".join(hp["to"] for hp in outs if hp.get("broken"))
            r.review(f"a hop points at {gone}, which no longer exists; it is left out", "decide what should run there")
        if any(not hp.get("enabled", True) for hp in outs):
            r.review("a disabled hop leaves this entry and was left out", "decide whether it should run")
        if not e.get("parallel") and sum(1 for hp in outs if hp.get("condition") == "success" and not hp.get("broken")) > 1:
            r.review("PDI runs the next entries one after another; ADF starts them at the same time",
                     "chain them if the order matters")

    def resolve(name: str, cond: str, guard: frozenset) -> list[tuple[str, str]] | None:
        """The (activity, condition) pairs that stand for a hop from this entry. [] means the pipeline's start."""
        e = entries.get(name)
        if e is None:
            return None
        if e.get("start"):
            return []
        node = pb.nodes.get(name)
        if node is None:
            if name not in reach or cond == "failure" or name in guard:
                return None
            out: list = []
            got = False
            for hp in job["hops"]:
                if hp["to"] == name and hp.get("enabled", True) and not hp.get("broken"):
                    res = resolve(hp["from"], hp["condition"], guard | {name})
                    if res is not None:
                        got = True
                        out += res
            return out if got else None
        if cond == "success":
            return [(node.tail, "Succeeded")]
        if cond == "failure":
            return [(node.main, "Failed")]
        return [(node.main, "Completed")]

    activities = []
    for e in job["entries"]:
        node = pb.nodes.get(e["name"])
        if node is None:
            continue
        r = pb.ratings[e["name"]]
        deps: dict[str, list[str]] = {}
        sources: dict[str, str] = {}
        for hp in job["hops"]:
            if hp["to"] != e["name"] or not hp.get("enabled", True) or hp.get("broken"):
                continue
            res = resolve(hp["from"], hp["condition"], frozenset())
            for act, c in res or []:
                if c not in deps.setdefault(act, []):
                    deps[act].append(c)
                sources[act] = hp["from"]
        if len(deps) > 1:
            if all(cs == ["Failed"] for cs in deps.values()):
                names = list(deps)
                ents = [sources[a] for a in names]
                last = [x for x in ents if not any(_success_reach(job, x, y) for y in ents if y != x)]
                chain = len(last) == 1 and all(x == last[0] or _success_reach(job, x, last[0]) for x in ents)
                if chain:
                    keep = next(a for a in names if sources[a] == last[0])
                    deps = {keep: ["Failed", "Skipped"]}
                    r.review(f"PDI runs this when any of {', '.join(ents)} fails; ADF needs every dependency met, so it "
                             f"waits on {last[0]} failing or being skipped (the ADF generic error handling pattern)",
                             "check it also fires for failures earlier in the chain")
                else:
                    r.rewrite(f"PDI runs this when any of {', '.join(ents)} fails; ADF would wait for all of them",
                              "give each branch its own handler, or use a parent pipeline with a failure path")
            else:
                r.review("PDI runs this once for each hop that reaches it; ADF runs it once, after all of them",
                         "check that waiting for all of them is right")
        depends = [{"activity": a, "dependencyConditions": cs} for a, cs in deps.items()]
        for a in node.activities:
            if a["name"] in node.heads:
                a["dependsOn"] = list(depends)
            activities.append(a)
    for e in job["entries"]:
        pb.items.append({"kind": "entry", "name": e["name"], "pdi_type": e["type"], "pdi_label": e["label"],
                         "adf": pb.targets.get(e["name"], ""), "rating": pb.ratings[e["name"]]})
    pb.activities = activities
    return pb


def pipeline_json(pb: PipelineBuilder, name: str, folder: str) -> dict:
    params = {n: {"type": "string", "defaultValue": spec.get("default") or ""} for n, spec in sorted(pb.scope.params.items())}
    variables = {n: {"type": "String"} for n in sorted(pb.scope.variables)}
    return {"name": name, "properties": {
        "description": f"Converted from PDI job {pb.job['path']} by pdi-to-adf. " + (pb.job.get("description") or ""),
        "activities": pb.activities, "parameters": params, "variables": variables,
        "folder": {"name": folder}, "annotations": ["pdi-to-adf"]}}


def pipeline_name(job: dict) -> str:
    return object_name(job["name"])
