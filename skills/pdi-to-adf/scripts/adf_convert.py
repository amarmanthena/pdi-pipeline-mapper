"""Convert a mapped PDI estate into Azure Data Factory git JSON and a sized migration plan.

    import pdi_core, adf_convert
    model = pdi_core.build_model(["examples/estate"])
    result = adf_convert.convert(model)
    result["files"]   # {"pipeline/jb_nightly_master.json": {...}, "dataflow/...": {...}, ...}
    result["plan"]    # every step and entry, rated as_is, review or rewrite, with hours and what to do

It reads only the mapper's model, which has every credential redacted already, so no secret can reach the output.
Connections become linked services that read their passwords from Key Vault.
"""

from __future__ import annotations

import re

from adf_common import (RATINGS, SIZES, PipelineScope, Rating, is_dir_var, object_name, param_name, secret_name,
                        variables_in)
from convert_entries import build_pipeline, pipeline_json, pipeline_name
from convert_steps import build_dataflow, dataflow_json, dataflow_name

TOOL_NAME = "pdi-to-adf"
TOOL_VERSION = "0.2.0"
PLAN_SCHEMA_VERSION = "1.0"

SECRET_NAME = re.compile(r"password|passwd|pwd|secret|token|api_?key|credential", re.I)
DEFAULTS = {
    "factory": "adf-pdi-migration",
    "lake_url": "https://REPLACE-WITH-LAKE-ACCOUNT.dfs.core.windows.net/",
    "key_vault_url": "https://REPLACE-WITH-KEY-VAULT.vault.azure.net/",
    "container": "pdi",
    "time_zone": "UTC",
    "start_time": "2027-01-01T00:00:00",
    "hours": dict(SIZES),
}
IR_NAME = "ir_selfhosted_pdi"

# PDI connection type -> (linked service, dataset, copy source, copy sink, query key, reachable from data flows,
#                         Script activity support, default port)
CONN_TYPES = {
    "MSSQL": ("AzureSqlDatabase", "AzureSqlTable", "AzureSqlSource", "AzureSqlSink", "sqlReaderQuery", True, True, "1433"),
    "MSSQLNATIVE": ("AzureSqlDatabase", "AzureSqlTable", "AzureSqlSource", "AzureSqlSink", "sqlReaderQuery", True, True,
                    "1433"),
    "POSTGRESQL": ("AzurePostgreSql", "AzurePostgreSqlTable", "AzurePostgreSqlSource", "AzurePostgreSqlSink", "query",
                   True, True, "5432"),
    "ORACLE": ("Oracle", "OracleTable", "OracleSource", "OracleSink", "oracleReaderQuery", False, True, "1521"),
    "MYSQL": ("MySql", "MySqlTable", "MySqlSource", None, "query", False, False, "3306"),
    "DB2": ("Db2", "Db2Table", "Db2Source", None, "query", False, False, "50000"),
}
ODBC = ("Odbc", "OdbcTable", "OdbcSource", "OdbcSink", "query", False, False, "")


def _json_ref(kind: str, name: str) -> dict:
    return {"referenceName": name, "type": kind}


class Factory:
    """The linked services, datasets and runtimes the converted pipelines and data flows use, made on first use."""

    def __init__(self, model: dict, opts: dict):
        self.model = model
        self.opts = opts
        props = model.get("properties") or {}
        self.secret_props = {k for k in props if SECRET_NAME.search(k)}
        self.globals = {k: v for k, v in props.items() if k not in self.secret_props}
        self.extra_globals: dict[str, str] = {}
        self.linked_services: dict[str, dict] = {}
        self.datasets: dict[str, dict] = {}
        self.runtimes: dict[str, dict] = {}
        self.conns: dict[str, dict] = {}
        self.key_vault_secrets: dict[str, str] = {}   # secret name -> where it is used
        self.items: list[dict] = []
        self._defs = {}
        for f in model["files"].values():
            for c in f.get("connections") or []:
                self._defs.setdefault(c["name"], c)

    # values
    def resolve(self, text: str, what: str, r: Rating) -> str:
        def sub(m):
            var = m.group(1) or m.group(2)
            if var in self.globals:
                return self.globals[var]
            r.review(f"the {what} comes from {var}, which is not in kettle.properties", f"set the {what}")
            return f"REPLACE-WITH-{param_name(var).upper()}"
        return re.sub(r"\$\{([^}]+)\}|%%([^%]+)%%", sub, text or "")

    def never_set(self, var: str) -> bool:
        return (self.model.get("variables") or {}).get(var, {}).get("source") == "missing"

    def is_secret(self, var: str) -> bool:
        return bool(SECRET_NAME.search(var))

    def add_global(self, name: str, value: str) -> str:
        self.extra_globals[name] = value
        return name

    def key_vault(self) -> str:
        if "LS_KeyVault" not in self.linked_services:
            self.linked_services["LS_KeyVault"] = {"name": "LS_KeyVault", "properties": {
                "type": "AzureKeyVault", "annotations": ["pdi-to-adf"],
                "typeProperties": {"baseUrl": self.opts["key_vault_url"]}}}
        return "LS_KeyVault"

    def secret(self, name: str, used_by: str) -> dict:
        self.key_vault_secrets.setdefault(name, used_by)
        return {"type": "AzureKeyVaultSecret", "store": {"referenceName": self.key_vault(),
                                                          "type": "LinkedServiceReference"}, "secretName": name}

    def runtime(self) -> str:
        if IR_NAME not in self.runtimes:
            self.runtimes[IR_NAME] = {"name": IR_NAME, "properties": {
                "type": "SelfHosted", "description": "Self-hosted integration runtime for the databases and servers "
                                                     "that stay on premises. Converted by pdi-to-adf."}}
        return IR_NAME

    # connections
    def connection(self, name: str | None) -> dict:
        name = name or "unknown_connection"
        if name in self.conns:
            return self.conns[name]
        c = self._defs.get(name) or {"name": name, "type": "", "host": "", "database": "", "port": "", "username": "",
                                     "password": {"kind": "none"}}
        r = Rating()
        if name not in self._defs:
            r.rewrite("a step uses this connection, but no file in the estate defines it", "define the linked service")
        spec = CONN_TYPES.get((c.get("type") or "").upper(), ODBC)
        ls_type, ds_type, src, sink, qkey, cloud, script, port = spec
        if spec is ODBC:
            r.review(f"PDI connection type {c.get('type') or 'unknown'} has no direct ADF connector; the converter used ODBC "
                     "through the self-hosted runtime", "pick the right connector")
        host = self.resolve(c.get("host") or "", "host", r)
        db = self.resolve(c.get("database") or "", "database", r)
        port = self.resolve(c.get("port") or "", "port", r) or port
        user = self.resolve(c.get("username") or "", "user", r)
        lsname = object_name(name, "LS_")
        pw = c.get("password") or {"kind": "none"}
        if pw.get("kind") == "variable":
            sname = secret_name(pw["variables"][0])
            r.ok(f"the password comes from Key Vault secret {sname}, as PDI read it from {pw['variables'][0]}")
        elif pw.get("kind") in ("plain_text", "obfuscated"):
            sname = secret_name(name + "_PASSWORD")
            how = "typed into" if pw["kind"] == "plain_text" else "Kettle-obfuscated in"
            r.review(f"the password was {how} the PDI file; the linked service reads Key Vault secret {sname} instead",
                     f"store the password in Key Vault as {sname}, and change it, since the old one was readable")
        else:
            sname = None
            r.review("PDI keeps no password for this connection", "set the linked service's authentication")
        tp: dict
        if ls_type == "AzureSqlDatabase":
            tp = {"connectionString": f"Data Source=tcp:{host},{port};Initial Catalog={db};User ID={user};Encrypt=True;"
                                      "Connection Timeout=30"}
            r.review("the converter assumes this SQL Server database moves to Azure SQL Database",
                     "if it stays on premises, switch to the SqlServer connector on the self-hosted runtime and stage "
                     "data flow reads to the lake")
        elif ls_type == "AzurePostgreSql":
            tp = {"connectionString": f"Host={host};Port={port};Database={db};UID={user};EncryptionMethod=1"}
            r.review("the converter assumes this PostgreSQL database moves to Azure Database for PostgreSQL",
                     "confirm the target")
        elif ls_type == "Oracle":
            tp = {"connectionString": f"Host={host};Port={port};Sid={db};User Id={user};"}
        elif ls_type == "MySql":
            tp = {"connectionString": f"Server={host};Port={port};Database={db};UID={user};SSLMode=1;"}
        else:
            tp = {"connectionString": f"Server={host};Database={db}", "authenticationType": "Basic", "userName": user}
        if sname:
            tp["password"] = self.secret(sname, f"linked service {lsname}")
        props = {"type": ls_type, "annotations": ["pdi-to-adf"],
                 "description": f"Converted from PDI connection {name} ({c.get('type') or 'unknown type'}).",
                 "typeProperties": tp}
        if not cloud:
            props["connectVia"] = {"referenceName": self.runtime(), "type": "IntegrationRuntimeReference"}
            r.review(f"{ls_type} stays on premises and is reached through the self-hosted runtime {IR_NAME}",
                     "install the runtime where it can reach the database")
        self.linked_services[lsname] = {"name": lsname, "properties": props}
        info = {"name": name, "ls": lsname, "adf_type": ls_type, "ds_type": ds_type, "source_type": src,
                "sink_type": sink, "query_key": qkey, "cloud": cloud, "script": script}
        self.conns[name] = info
        self.items.append({"kind": "connection", "name": name, "pdi_type": c.get("type") or "", "pdi_label": "Connection",
                           "adf": f"linked service {lsname}", "rating": r, "file": None})
        return info

    def query_dataset(self, conn: dict) -> str:
        name = object_name(conn["name"], "DS_") + "_Query"
        if name not in self.datasets:
            self.datasets[name] = {"name": name, "properties": {
                "linkedServiceName": _json_ref("LinkedServiceReference", conn["ls"]), "annotations": ["pdi-to-adf"],
                "type": conn["ds_type"], "schema": [], "typeProperties": {}}}
        return name

    def table_dataset(self, conn: dict) -> str:
        name = object_name(conn["name"], "DS_") + "_Table"
        if name not in self.datasets:
            if conn["ds_type"] in ("MySqlTable", "OdbcTable", "Db2Table"):
                tp = {"tableName": {"value": "@concat(dataset().SchemaName, '.', dataset().TableName)", "type": "Expression"}}
            else:
                tp = {"schema": {"value": "@dataset().SchemaName", "type": "Expression"},
                      "table": {"value": "@dataset().TableName", "type": "Expression"}}
            self.datasets[name] = {"name": name, "properties": {
                "linkedServiceName": _json_ref("LinkedServiceReference", conn["ls"]), "annotations": ["pdi-to-adf"],
                "parameters": {"SchemaName": {"type": "string"}, "TableName": {"type": "string"}},
                "type": conn["ds_type"], "schema": [], "typeProperties": tp}}
        return name

    def lake(self) -> str:
        if "LS_Lake" not in self.linked_services:
            self.linked_services["LS_Lake"] = {"name": "LS_Lake", "properties": {
                "type": "AzureBlobFS", "annotations": ["pdi-to-adf"],
                "description": "The lake that takes the place of the PDI server's folders. Uses the factory's managed identity.",
                "typeProperties": {"url": self.opts["lake_url"]}}}
        return "LS_Lake"

    def lake_dataset(self, kind: str) -> str:
        names = {"csv": "DS_Lake_Csv", "parquet": "DS_Lake_Parquet", "binary": "DS_Lake_Binary"}
        name = names[kind]
        if name in self.datasets:
            return name
        loc = {"type": "AzureBlobFSLocation", "fileSystem": self.opts["container"],
               "folderPath": {"value": "@dataset().FolderPath", "type": "Expression"}}
        params = {"FolderPath": {"type": "string"}}
        if kind in ("csv", "binary"):
            loc["fileName"] = {"value": "@dataset().FileName", "type": "Expression"}
            params["FileName"] = {"type": "string", "defaultValue": ""}
        if kind == "csv":
            params["Delimiter"] = {"type": "string", "defaultValue": ","}
            tp = {"location": loc, "columnDelimiter": {"value": "@dataset().Delimiter", "type": "Expression"},
                  "escapeChar": "\\", "firstRowAsHeader": True, "quoteChar": "\""}
            typ = "DelimitedText"
        elif kind == "parquet":
            tp = {"location": loc, "compressionCodec": "snappy"}
            typ = "Parquet"
        else:
            tp = {"location": loc}
            typ = "Binary"
        self.datasets[name] = {"name": name, "properties": {
            "linkedServiceName": _json_ref("LinkedServiceReference", self.lake()), "annotations": ["pdi-to-adf"],
            "parameters": params, "type": typ, "schema": [], "typeProperties": tp}}
        return name

    def file_server(self, entry: dict, ls_type: str) -> tuple[str, str]:
        d = entry["details"]
        host = self.resolve(d.get("server") or "", "server", Rating())
        lsname = object_name(host or entry["name"], "LS_" + ("Sftp_" if ls_type == "Sftp" else "Ftp_"))
        if lsname not in self.linked_services:
            pw = next((s for s in entry.get("secrets") or [] if s.get("kind") != "none"), None)
            if pw and pw.get("kind") == "variable":
                sname = secret_name(pw["variables"][0])
            else:
                sname = secret_name(lsname.replace("LS_", "") + "_PASSWORD")
            tp = {"host": host, "port": int(d.get("port") or (22 if ls_type == "Sftp" else 21)),
                  "authenticationType": "Basic", "userName": d.get("user") or "", "password": self.secret(sname, f"linked service {lsname}")}
            if ls_type == "Sftp":
                tp["skipHostKeyValidation"] = False
            self.linked_services[lsname] = {"name": lsname, "properties": {
                "type": ls_type, "annotations": ["pdi-to-adf"], "typeProperties": tp,
                "description": f"Converted from PDI entry {entry['name']}."}}
        dsname = lsname.replace("LS_", "DS_", 1)
        if dsname not in self.datasets:
            self.datasets[dsname] = {"name": dsname, "properties": {
                "linkedServiceName": _json_ref("LinkedServiceReference", lsname), "annotations": ["pdi-to-adf"],
                "parameters": {"FolderPath": {"type": "string"}}, "type": "Binary", "schema": [],
                "typeProperties": {"location": {"type": "SftpLocation" if ls_type == "Sftp" else "FtpServerLocation",
                                                "folderPath": {"value": "@dataset().FolderPath", "type": "Expression"}}}}}
        return lsname, dsname


class Converter:
    def __init__(self, model: dict, opts: dict):
        self.model = model
        self.opts = opts
        self.files = model["files"]
        self.factory = Factory(model, opts)
        self.flows: dict = {}
        self.flow_names: dict[str, str] = {}
        self.pipes: dict[str, tuple] = {}       # job path -> (pipeline name, builder)
        self.building: set[str] = set()
        self.used_names: set[str] = set()
        self.wrappers: dict[str, tuple] = {}

    def unique(self, name: str) -> str:
        out, n = name, 2
        while out in self.used_names:
            out = f"{name}_{n}"
            n += 1
        self.used_names.add(out)
        return out

    def pipeline_for(self, path: str):
        if path in self.pipes:
            name, pb = self.pipes[path]
            return name, pb.scope.params
        if path in self.building or path not in self.files:
            return None
        self.building.add(path)
        job = self.files[path]
        pb = build_pipeline(job, self.factory, self)
        name = self.unique(pipeline_name(job))
        self.pipes[path] = (name, pb)
        self.building.discard(path)
        return name, pb.scope.params

    def run(self) -> dict:
        for path, f in self.files.items():
            if f["kind"] == "transformation" and not f.get("parse_error"):
                self.flows[path] = build_dataflow(f, self.factory)
                self.flow_names[path] = self.unique(dataflow_name(f))
        for path, f in self.files.items():
            if f["kind"] == "job" and not f.get("parse_error"):
                self.pipeline_for(path)
        for path, f in self.files.items():
            if f["kind"] == "transformation" and path in self.flows and not f.get("called_by"):
                job = {"kind": "job", "path": path, "name": "run_" + f["name"], "description": "Runs the data flow on its own.",
                       "parameters": f.get("parameters") or [], "connections": [],
                       "entries": [{"name": "START", "type": "SPECIAL", "label": "Start", "start": True,
                                    "details": {"start": True, "schedule": {"type": "none"}}, "variables_read": [],
                                    "variables_set": [], "secrets": [], "parallel": False},
                                   {"name": f["name"], "type": "TRANS", "label": "Transformation", "start": False,
                                    "details": {"wait_for_finish": True}, "variables_read": [], "variables_set": [],
                                    "secrets": [], "parallel": False, "call": path}],
                       "hops": [{"from": "START", "to": f["name"], "enabled": True, "condition": "unconditional", "broken": False}],
                       "calls": [{"entry": f["name"], "kind": "transformation", "status": "found", "path": path,
                                  "parameters": [], "filename": path}]}
                pb = build_pipeline(job, self.factory, self)
                self.wrappers[path] = (self.unique(object_name(job["name"])), pb)
        return self.assemble()

    # --- output ---------------------------------------------------------------------------------------

    def triggers(self) -> dict:
        out = {}
        roots = set(self.model.get("roots") or [])
        for path, (pname, pb) in self.pipes.items():
            if path not in roots:
                continue
            start = next((e for e in self.files[path]["entries"] if e.get("start")), None)
            sched = ((start or {}).get("details") or {}).get("schedule") or {}
            if sched.get("type") in (None, "none"):
                continue
            hh, mm = (sched.get("at") or "00:00").split(":")
            rec = {"interval": 1, "startTime": self.opts["start_time"], "timeZone": self.opts["time_zone"]}
            if sched["type"] == "daily":
                rec.update(frequency="Day", schedule={"hours": [int(hh)], "minutes": [int(mm)]})
            elif sched["type"] == "weekly":
                rec.update(frequency="Week", schedule={"weekDays": [sched.get("day") or "Monday"], "hours": [int(hh)],
                                                       "minutes": [int(mm)]})
            elif sched["type"] == "monthly":
                rec.update(frequency="Month", schedule={"monthDays": [int(sched.get("day_of_month") or 1)],
                                                        "hours": [int(hh)], "minutes": [int(mm)]})
            else:
                minutes = int(sched.get("every_minutes") or 0) + int(sched.get("every_seconds") or 0) // 60
                rec.update(frequency="Minute", interval=max(1, minutes))
            params = {}
            for n, spec in pb.scope.params.items():
                if not spec.get("default") and "DATE" in n.upper():
                    params[n] = {"value": "@formatDateTime(trigger().scheduledTime, 'yyyy-MM-dd')", "type": "Expression"}
            tname = self.unique(object_name(pname, "TR_"))
            out[tname] = {"name": tname, "properties": {
                "description": f"Converted from the START schedule of PDI job {path}. Created stopped: start it once the "
                               "pipeline is tested.",
                "annotations": ["pdi-to-adf"], "runtimeState": "Stopped", "type": "ScheduleTrigger",
                "pipelines": [{"pipelineReference": {"referenceName": pname, "type": "PipelineReference"},
                               "parameters": params}],
                "typeProperties": {"recurrence": rec}}}
            r = pb.ratings[start["name"]]
            r.review(f"the {sched['type']} schedule becomes trigger {tname}, created stopped, in {self.opts['time_zone']}; "
                     "PDI ran on the server's clock", "set the time zone and start the trigger after testing")
            if params:
                r.review(f"the trigger passes the run date as {', '.join(params)}, which PDI left blank",
                         "check whether the load expects today or yesterday")
            pb.targets[start["name"]] = f"trigger {tname}"
            for it in pb.items:
                if it["name"] == start["name"]:
                    it["adf"] = f"trigger {tname}"
        return out

    def assemble(self) -> dict:
        written: dict[str, dict] = {}
        triggers = self.triggers()
        for path, fb in self.flows.items():
            written[f"dataflow/{self.flow_names[path]}.json"] = dataflow_json(fb, self.flow_names[path], "pdi/transformations")
        for path, (name, pb) in list(self.pipes.items()) + list(self.wrappers.items()):
            written[f"pipeline/{name}.json"] = pipeline_json(pb, name, "pdi/jobs")
        used_globals = set()
        for _, pb in list(self.pipes.values()) + list(self.wrappers.values()):
            used_globals |= pb.scope.used_globals
        gparams = {}
        for n in sorted(used_globals):
            pdi = next((k for k in self.factory.globals if param_name(k) == n), None)
            value = self.factory.globals.get(pdi) if pdi else self.factory.extra_globals.get(n, "")
            gparams[n] = {"type": "String", "value": value or ""}
        for n, v in sorted(self.factory.extra_globals.items()):
            gparams.setdefault(n, {"type": "String", "value": v})
        fname = self.opts["factory"]
        written[f"factory/{fname}.json"] = {"name": fname, "properties": {"globalParameters": gparams},
                                            "identity": {"type": "SystemAssigned"}}
        for n, ls in self.factory.linked_services.items():
            written[f"linkedService/{n}.json"] = ls
        for n, ds in self.factory.datasets.items():
            written[f"dataset/{n}.json"] = ds
        for n, ir in self.factory.runtimes.items():
            written[f"integrationRuntime/{n}.json"] = ir
        for n, t in triggers.items():
            written[f"trigger/{n}.json"] = t
        written = dict(sorted(written.items()))
        checks = validate(written)
        plan = self.plan(written, gparams, checks)
        return {"files": written, "plan": plan}

    def plan(self, written: dict, gparams: dict, checks: list) -> dict:
        hours = self.opts["hours"]
        items, files = [], []

        def add(item, file_path):
            r: Rating = item["rating"]
            size = r.final_size()
            items.append({"id": f"{len(items) + 1:03d}", "file": file_path, "kind": item["kind"], "name": item["name"],
                          "pdi_type": item["pdi_type"], "pdi_label": item["pdi_label"], "adf": item["adf"],
                          "rating": r.rating, "size": size, "hours": hours[size], "reasons": r.reasons, "todo": r.todo})
            return items[-1]["id"]

        def test_item(name, size):
            r = Rating().review("run the PDI version and the ADF version on the same day's data and compare row counts "
                                "and totals", "test against PDI", size=size)
            return {"kind": "test", "name": f"Test {name} against PDI", "pdi_type": "test", "pdi_label": "Parity test",
                    "adf": name, "rating": r}

        for path, f in self.files.items():
            ids = []
            if f.get("parse_error"):
                r = Rating().rewrite("PDI could not read this file, so nothing was converted", "fix the file and run again")
                ids.append(add({"kind": "file", "name": f["name"], "pdi_type": f["kind"], "pdi_label": f["kind"],
                                "adf": "nothing", "rating": r}, path))
                files.append({"path": path, "kind": f["kind"], "name": f["name"], "adf_kind": None, "adf_name": None,
                              "items": ids})
                continue
            if f["kind"] == "job":
                adf_name, pb = self.pipes[path]
                for it in pb.items:
                    ids.append(add(it, path))
                ids.append(add(test_item(f"pipeline {adf_name}", "S"), path))
                adf_kind = "pipeline"
            else:
                fb = self.flows[path]
                adf_name = self.flow_names[path]
                for it in fb.items:
                    ids.append(add(it, path))
                ids.append(add(test_item(f"data flow {adf_name}", "M"), path))
                adf_kind = "dataflow"
            files.append({"path": path, "kind": f["kind"], "name": f["name"], "adf_kind": adf_kind, "adf_name": adf_name,
                          "items": ids})
        setup = []
        for it in self.factory.items:
            setup.append(add(it, None))
        if self.factory.key_vault_secrets:
            r = Rating().review(f"the linked services read {len(self.factory.key_vault_secrets)} secrets from Key Vault: "
                                + ", ".join(sorted(self.factory.key_vault_secrets)),
                                "set the vault URL and add each secret", size="S")
            setup.append(add({"kind": "setup", "name": "Key Vault", "pdi_type": "setup", "pdi_label": "Setup",
                              "adf": "linked service LS_KeyVault", "rating": r}, None))
        if "LS_Lake" in self.factory.linked_services:
            r = Rating().review(f"PDI's server folders map into container {self.opts['container']} on one lake; the path "
                                "variables keep their PDI values as defaults", "set the lake URL and the folder global "
                                "parameters", size="S")
            setup.append(add({"kind": "setup", "name": "Lake", "pdi_type": "setup", "pdi_label": "Setup",
                              "adf": "linked service LS_Lake", "rating": r}, None))
        if self.factory.runtimes:
            r = Rating().review("databases that stay on premises need a self-hosted integration runtime",
                                "install it on a server that can reach them")
            setup.append(add({"kind": "setup", "name": "Self-hosted runtime", "pdi_type": "setup", "pdi_label": "Setup",
                              "adf": f"integration runtime {IR_NAME}", "rating": r}, None))
        if "ALERT_WEBHOOK_URL" in gparams:
            r = Rating().review("failure mails go through a Logic App that the factory calls",
                                "build the Logic App and set ALERT_WEBHOOK_URL")
            setup.append(add({"kind": "setup", "name": "Alert Logic App", "pdi_type": "setup", "pdi_label": "Setup",
                              "adf": "global parameter ALERT_WEBHOOK_URL", "rating": r}, None))
        for f in files:
            mine = [i for i in items if i["id"] in f["items"]]
            f["rating"] = max((i["rating"] for i in mine), key=RATINGS.index, default="as_is")
            f["hours"] = sum(i["hours"] for i in mine)
        by_rating = {k: sum(1 for i in items if i["rating"] == k) for k in RATINGS}
        hours_by_rating = {k: sum(i["hours"] for i in items if i["rating"] == k) for k in RATINGS}
        kinds = {}
        for p in written:
            kinds[p.split("/")[0]] = kinds.get(p.split("/")[0], 0) + 1
        converted = [i for i in items if i["kind"] in ("step", "entry")]
        return {
            "schema_version": PLAN_SCHEMA_VERSION,
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            "source": {"base": self.model.get("base"), "mapper_schema_version": self.model.get("schema_version"),
                       "jobs": sum(1 for f in self.files.values() if f["kind"] == "job"),
                       "transformations": sum(1 for f in self.files.values() if f["kind"] == "transformation")},
            "options": {k: v for k, v in self.opts.items() if k != "hours"},
            "hours_per_size": hours,
            "summary": {"items": len(items), "steps_and_entries": len(converted),
                        "by_rating": by_rating, "steps_and_entries_by_rating":
                            {k: sum(1 for i in converted if i["rating"] == k) for k in RATINGS},
                        "hours": sum(i["hours"] for i in items), "hours_by_rating": hours_by_rating,
                        "adf_files": kinds, "checks": len(checks)},
            "files": files,
            "setup": setup,
            "items": items,
            "variables": self.variables(gparams),
            "written": list(written),
            "checks": checks,
        }

    def variables(self, gparams: dict) -> list[dict]:
        out = []
        pipes = list(self.pipes.items())
        for name, v in (self.model.get("variables") or {}).items():
            n = param_name(name)
            homes = []
            if name in self.factory.secret_props:
                homes.append(f"Key Vault secret {secret_name(name)}")
            elif n in gparams:
                homes.append(f"global parameter {n}")
            if name in ("Internal.Job.Batch.ID", "Internal.Transformation.Batch.ID", "Internal.Job.Run.ID"):
                homes.append("pipeline().RunId")
            elif is_dir_var(name) or name in ("java.io.tmpdir", "user.dir", "user.home"):
                homes.append("not needed: the converter sets file paths itself")
            for path, (pname, pb) in pipes:
                if n in pb.scope.variables:
                    homes.append(f"variable in pipeline {pname}")
                elif n in pb.scope.params:
                    homes.append(f"parameter of pipeline {pname}")
            for path, fb in self.flows.items():
                if n in fb.scope.params:
                    homes.append(f"parameter of data flow {self.flow_names[path]}")
            if not homes:
                homes.append("not used by anything converted")
            out.append({"name": name, "source": v.get("source"), "adf": homes,
                        "never_set": v.get("source") == "missing"})
        return out


# --- self check ---------------------------------------------------------------------------------------

NAME_OK = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]*$")


def validate(files: dict) -> list[dict]:
    """Checks the converter makes on its own output, so a broken reference shows even without adf-pipeline-mapper."""
    out = []
    have = {k: {p.split("/", 1)[1][:-5] for p in files if p.startswith(k + "/")}
            for k in ("pipeline", "dataflow", "dataset", "linkedService", "integrationRuntime", "trigger")}

    def bad(msg):
        out.append({"severity": "error", "message": msg})

    def refs(obj, where):
        if isinstance(obj, dict):
            t, rn = obj.get("type"), obj.get("referenceName")
            kind = {"PipelineReference": "pipeline", "DataFlowReference": "dataflow", "DatasetReference": "dataset",
                    "LinkedServiceReference": "linkedService", "IntegrationRuntimeReference": "integrationRuntime"}.get(t)
            if kind and rn not in have[kind] and not (kind == "integrationRuntime" and rn == "AutoResolveIntegrationRuntime"):
                bad(f"{where} references {kind} {rn}, which was not written")
            for v in obj.values():
                refs(v, where)
        elif isinstance(obj, list):
            for v in obj:
                refs(v, where)

    for path, obj in files.items():
        name = obj.get("name") or ""
        if not NAME_OK.match(name):
            bad(f"{path}: {name!r} is not a valid ADF name")
        refs(obj, path)
        props = obj.get("properties") or {}
        if path.startswith("pipeline/"):
            names = [a["name"] for a in props.get("activities") or []]
            if len(names) != len(set(names)):
                bad(f"{path}: activity names repeat")
            for a in props.get("activities") or []:
                if len(a["name"]) > 55 or re.search(r"[.+?/<>*%&:\\]", a["name"]):
                    bad(f"{path}: activity name {a['name']!r} is not allowed")
                for d in a.get("dependsOn") or []:
                    if d["activity"] not in names:
                        bad(f"{path}: {a['name']} depends on {d['activity']}, which is not in the pipeline")
            text = str(props)
            for p in re.findall(r"pipeline\(\)\.parameters\.(\w+)", text):
                if p not in (props.get("parameters") or {}):
                    bad(f"{path}: uses parameter {p}, which it does not declare")
            for v in re.findall(r"variables\('([^']+)'\)", text):
                if v not in (props.get("variables") or {}):
                    bad(f"{path}: uses variable {v}, which it does not declare")
        if path.startswith("dataflow/"):
            tp = props.get("typeProperties") or {}
            script = "\n".join(tp.get("scriptLines") or [])
            for s in (tp.get("sources") or []) + (tp.get("sinks") or []) + (tp.get("transformations") or []):
                if f"~> {s['name']}" not in script and f"~> {s['name']}@" not in script:
                    bad(f"{path}: stream {s['name']} is not defined in the script")
            declared = set(re.findall(r"^\t(\w+) as ", script, re.M))
            for p in set(re.findall(r"\$(\w+)", script)):
                if p not in declared:
                    bad(f"{path}: uses data flow parameter ${p}, which it does not declare")
    return out


def convert(model: dict, **options) -> dict:
    opts = dict(DEFAULTS)
    opts["hours"] = dict(DEFAULTS["hours"])
    for k, v in options.items():
        if v is None:
            continue
        if k == "hours":
            opts["hours"].update(v)
        else:
            opts[k] = v
    return Converter(model, opts).run()


__all__ = ["convert", "validate", "TOOL_VERSION", "variables_in", "PipelineScope"]
