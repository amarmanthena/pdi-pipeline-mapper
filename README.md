# pdi-pipeline-mapper

Point it at a Pentaho Data Integration (PDI, also called Kettle) job or a folder of jobs and transformations, and get one map of the estate: which job runs which sub-job and transformation, on which success and failure paths, which fields flow through every step, which variables are set and read where, and which tables and files each step reads and writes.
It flags what will break before a run does (a broken hop, a missing sub-transformation, a variable nobody sets, a password typed into a connection), and it needs no Pentaho install and no repository login.
It is the first step of moving a PDI estate to Azure Data Factory, Microsoft Fabric or dbt: you can't plan a move until you know what is there.

[![ci](https://github.com/amarmanthena/pdi-pipeline-mapper/actions/workflows/ci.yml/badge.svg)](https://github.com/amarmanthena/pdi-pipeline-mapper/actions/workflows/ci.yml)
[![live demo](https://img.shields.io/badge/estate%20map-live%20demo-2e7d32)](https://amarmanthena.github.io/pdi-pipeline-mapper/)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

## Run it

Python 3.11 or newer, standard library only:

```bash
python skills/pdi-pipeline-mapper/scripts/pdi_map.py jobs/jb_nightly_master.kjb --format md      # one job and everything it runs
python skills/pdi-pipeline-mapper/scripts/pdi_map.py path/to/estate --format html > estate.html   # every job and transformation in a folder
python skills/pdi-pipeline-mapper/scripts/pdi_map.py path/to/estate --format json > estate.json   # the full model
python skills/pdi-pipeline-mapper/scripts/pdi_map.py path/to/estate --out map/                    # all three into a folder
python skills/pdi-pipeline-mapper/scripts/pdi_map.py path/to/estate --strict                      # exit 1 on errors, for CI
```

Give it a `.kjb`, a `.ktr` or a folder. From a job it follows every Job and Transformation entry recursively,
resolving `${Internal.Entry.Current.Directory}` and friends, and variables from `kettle.properties` (found next to
the files, or passed with `--properties`). From a folder it maps every file and starts from the ones nothing else runs.

Try it on the sample:

```bash
python skills/pdi-pipeline-mapper/scripts/pdi_map.py examples/estate --out map/
```

| Option | Use it to |
|---|---|
| `--format json\|md\|html` | print one format to stdout (Markdown when `--out` is not given) |
| `--out DIR` | write `pdi-map.json`, `pdi-map.md` and `pdi-map.html` |
| `--properties FILE` | read variables from a `kettle.properties` file (repeatable) |
| `--title TEXT` | title for the report and the page |
| `--link "Label=URL"` | add a link to the page's header (repeatable) |
| `--strict` | exit with code 1 if any error is found |

To use it as a Claude skill, copy `skills/pdi-pipeline-mapper` into your skills folder (for Claude Code,
`.claude/skills/`) and ask Claude about your estate. [`SKILL.md`](skills/pdi-pipeline-mapper/SKILL.md) tells Claude
how to run it and read the result, and [`output-schema.md`](skills/pdi-pipeline-mapper/reference/output-schema.md)
documents every field of the model.

## See it

[![Estate graph of the invented sample: two scheduled jobs run a sub-job and six transformations, which read and write ten tables and seven files; one transformation the weekly job runs is missing](docs/estate-graph.svg)](https://amarmanthena.github.io/pdi-pipeline-mapper/)

The HTML page is one file with no outside scripts or fonts, so you can map your own estate and open it offline.

- **Estate graph:** jobs on the left run the transformations in the middle, which read (blue, dashed) and write
  (orange) the tables and files on the right. Click a table to see every step that reads or writes it. A missing
  sub-file shows as a red box. A number on a box counts its errors (red) or warnings (amber).
- **Flow view:** open any job or transformation to see it laid out the way Spoon saved it. Job hops are coloured by
  condition (on success, on failure, always); transformation hops show filter true and false targets, error rows
  and hops whose step no longer exists. Click a step for its SQL, the fields coming in and going out, the variables
  it reads and sets, and its settings.

[![Flow view of the nightly job: set variables, load stores, build the product dimension and daily facts, export to finance and log the load, with every failure going to a log, a mail and an abort](docs/nightly-job-flow.svg)](https://amarmanthena.github.io/pdi-pipeline-mapper/#f=jobs%2Fjb_nightly_master.kjb)

[![Flow view of the daily sales facts transformation: the staged sales never reach the join, because the hop still names a sort step that was renamed](docs/fact-sales-flow.svg)](https://amarmanthena.github.io/pdi-pipeline-mapper/#f=transformations%2Ftr_build_fact_sales.ktr)

GitHub Pages rebuilds the demo from `examples/estate` on every push.

## What it maps

| Piece | What you get |
|---|---|
| Jobs (`.kjb`) | every entry, hops with their condition (on success, on failure, always), what each entry does on failure, the START schedule, and entries nothing can reach |
| Sub-jobs and transformations | followed recursively from Job and Transformation entries, with the parameters each call passes; missing files, paths that depend on an unset variable, repository references and call loops are reported |
| Transformations (`.ktr`) | every step, hops including error hops and filter true and false targets, and the fields going in and out of each step, traced through the stream |
| SQL and tables | the SQL of Table input, Execute SQL script and SQL entries, with the tables read and written; Table output, Database lookup and file steps by their settings |
| Variables and parameters | where each variable is declared, set (and in which scope), passed and read, and whether it comes from a parameter, `kettle.properties`, a set step, PDI itself, or nowhere |
| Connections | type, host, database and user, with every password replaced by where it lives: a variable, typed in, or Kettle-obfuscated |
| Step types | 22 step handlers and 19 job entry handlers; any other type is listed, keeps its hops, and passes its fields on marked incomplete |

The core parser writes one versioned JSON model (`schema_version`), and the Markdown and HTML outputs only read
that model. Each step type has one small handler in a registry ([`pdi_steps.py`](skills/pdi-pipeline-mapper/scripts/pdi_steps.py),
[`pdi_entries.py`](skills/pdi-pipeline-mapper/scripts/pdi_entries.py)), so adding a step type is one function.

## What it checks

| Code | Severity | What it means |
|---|---|---|
| `BROKEN_HOP` | error | a hop or a filter target names a step or entry that is not in the file |
| `MISSING_FILE` | error | a Job or Transformation entry runs a file that does not exist |
| `HARDCODED_PASSWORD` | error | a password or key is typed into a connection, entry, step, script or SQL, in plain text or Kettle-obfuscated (which anyone can reverse) |
| `CALL_CYCLE` | error | jobs run each other in a loop |
| `NO_START` | error | a job has no START entry |
| `PARSE_ERROR` | error | a file is not readable PDI XML; the rest of the estate is still mapped |
| `VARIABLE_NEVER_SET` | warning | a variable is read but no parameter, set step, `kettle.properties` or PDI itself provides it |
| `UNUSED_VARIABLE` | warning | a variable is set but nothing reads it |
| `SELECT_STAR` | warning | a Table input runs `SELECT *`, so a column added or dropped upstream changes the stream |
| `TABLE_OUTPUT_NO_ERROR_HANDLING` | warning | a Table output has no error hop, so one bad row stops the transformation |
| `UNREACHABLE_ENTRY` | warning | a job entry cannot be reached from START |
| `PARAMETER_NOT_DECLARED` | warning | an entry passes a parameter the sub-file does not declare, so the value is dropped |
| `UNRESOLVED_FILE` | warning | an entry's file path depends on a variable that is not set here |
| `ORPHAN_STEP` | warning | a step has no hops |
| `UNUSED_PARAMETER`, `DISABLED_HOP`, `UNKNOWN_STEP`, `UNKNOWN_ENTRY`, `REPOSITORY_REFERENCE` | info | worth knowing, not wrong |

## The sample estate

`examples/estate` is an invented Pentaho estate for Larkspur Retail, the same invented retailer as the sample
factory in [adf-pipeline-mapper](https://github.com/amarmanthena/adf-pipeline-mapper). Its store systems team still
runs the store sales load in PDI: a nightly job (`jb_nightly_master`) runs a sub-job that checks the stores' POS
files arrived and loads them, then builds the product dimension and the daily sales facts, exports a file for
finance and logs the load; a weekly job loads the marketing team's promo calendar. Three jobs, six
transformations, 33 steps, four connections and a `kettle.properties`. None of it comes from a real system. It has
problems planted in it, and the mapper finds every one:

| Where | What the mapper reports |
|---|---|
| tr_build_fact_sales | a hop still names "Sort by store", renamed to "Sort sales by store", so the day's sales never reach the join; the SQL reads `${REGION_CODE}`, which nothing sets |
| jb_weekly_promo | runs `tr_promo_cleanup.ktr`, which does not exist; a failure hop points at an entry that was deleted; the SFTP password variable is never set |
| tr_load_store_master | the store operations connection keeps a Kettle-obfuscated password in the file; `SELECT * FROM stores`; the dimension load has no error handling |
| tr_legacy_promo_load | a password typed in plain text; `SELECT *`; no error handling; a Microsoft Excel input step that has no handler yet, listed and degraded |
| tr_build_dim_product | an API key typed into a JavaScript step, and a variable the script sets that nobody reads |
| jb_nightly_master | the alert mail's password typed into the job, a variable set and never read, a parameter passed that the transformation does not declare, and a shell entry left on the canvas with no hops |

[`examples/output`](examples/output) holds the golden files the tests compare against: the
[JSON model](examples/output/pdi-map.json), the [Markdown report](examples/output/pdi-map.md), the HTML page, and a
report per job ([nightly](examples/output/jobs/jb_nightly_master.md), [weekly](examples/output/jobs/jb_weekly_promo.md)).
`sh examples/output/regenerate.sh` rebuilds them.

## Credentials

No password, key or token from a job, a transformation or `kettle.properties` reaches any output. The parser never
copies a password field into the model: it records where the secret lives instead. Secret-looking values in
`kettle.properties` are replaced by `***`, and a last pass removes any known secret, any `Encrypted ...` value and
any `password=...` style assignment still left in SQL, scripts or URLs. A test reads the sample's XML the way an
attacker would, collects every secret in it, and checks that none appears in the JSON, Markdown or HTML. Host,
database and user names stay, so check before you paste an output anywhere public.

## From PDI to ADF, Fabric and dbt

This is the mapping the converter in the next release will use. Round one does not convert anything; it shows
what there is to convert.

| PDI step or entry | Azure Data Factory | Microsoft Fabric | dbt |
|---|---|---|---|
| Table input | Copy activity source, or a data flow source | Copy activity, or a Dataflow Gen2 query | `source()` and a staging model |
| Table output | Copy activity sink, or a data flow sink | Copy activity sink, or a Dataflow Gen2 destination | the model's materialization (table or incremental) |
| Text file input, CSV file input | Copy activity with a DelimitedText dataset | Copy activity, or a lakehouse file read | an external source or seed loaded first |
| Text file output | Copy activity sink to DelimitedText | Copy activity to lakehouse files | not a dbt job: keep it in the pipeline |
| Merge join, Join rows | data flow Join | Dataflow Gen2 merge | `join` in the model's SQL |
| Database lookup, Stream lookup | data flow Lookup | Dataflow Gen2 merge (left outer) | `left join` to a dimension model |
| Calculator | data flow Derived Column | Dataflow Gen2 custom column | a column expression |
| Filter rows | data flow Filter, or Conditional Split for both targets | Dataflow Gen2 filter | `where`, or two models |
| Sort rows | data flow Sort | Dataflow Gen2 sort | `order by` where it matters, usually nothing |
| Group by, Memory group by | data flow Aggregate | Dataflow Gen2 group by | `group by` |
| Select values | data flow Select | Dataflow Gen2 choose and rename columns | the select list |
| Modified JavaScript value | no direct equivalent: Derived Column expressions, or an Azure Function or notebook | a notebook | rewrite as SQL, or a Python model |
| Execute SQL script | Script activity, or Stored Procedure activity | Script activity | a pre-hook, or a model |
| Get variables | pipeline parameters and system variables in expressions | pipeline parameters | `var()` |
| Set variables | Set Variable activity (pipeline scope only), or pass as parameters | Set variable activity | `var()` passed in by the run |
| Job entry: Transformation | Execute Data Flow, or Execute Pipeline | Dataflow, or Invoke pipeline | `dbt run --select` for that model |
| Job entry: Job | Execute Pipeline | Invoke pipeline | a selector or a job in the scheduler |
| Job entry: SQL | Script activity | Script activity | a model, or `run-operation` |
| Job entry: Mail | Web activity to a Logic App (ADF has no mail activity) | Office 365 Outlook activity | the scheduler's alerting |
| Job entry: File exists | Get Metadata (exists) with If Condition | Get Metadata with If Condition | a source freshness check |
| Job entry: Abort | Fail activity | Fail activity | a failing test |
| Hop on success, on failure, always | dependency Succeeded, Failed, Completed | the same three conditions | the scheduler's dependencies |
| START schedule | schedule trigger | pipeline schedule | the scheduler (dbt Cloud job, Airflow, ADF) |

## Coming next

Round two is the converter: one ADF pipeline per job and a Mapping Data Flow per transformation, written as ADF
git JSON that [adf-pipeline-mapper](https://github.com/amarmanthena/adf-pipeline-mapper) can read back and check,
with each step sorted into converts as is, needs review, or rewrite by hand (JavaScript steps above all), and a
sized backlog. Fabric and dbt targets follow.

## Limits

- Tables in SQL come from a pattern match, not a SQL parser. Stored procedure bodies are not read.
- Fields are traced through steps that have a handler. After an unknown step, fields are passed on and marked
  incomplete, and a `SELECT *` leaves the field list unknown until a step names its fields.
- Variables are checked across the files mapped, not per run: a variable set by one job and read by another counts
  as set. Map a sub-job on its own and variables its parent sets show as never set.
- Connections are matched by name. Two files that define `dw` differently are treated as one database.
- Files in a Pentaho repository (database or Pentaho Server) are listed as references and not followed.
- Expressions and variables are not evaluated, so file names keep `${PLACEHOLDERS}`.

## Related

[ssrs-rdl-mapper](https://github.com/amarmanthena/ssrs-rdl-mapper) maps SSRS report estates, and
[adf-pipeline-mapper](https://github.com/amarmanthena/adf-pipeline-mapper) maps Azure Data Factory and Synapse
factories. Together they cover the reports, the older ETL and the cloud pipelines a team has to understand before a
move to Power BI and Fabric.

MIT licensed. See [CHANGELOG.md](CHANGELOG.md) for what changed.
