# Changelog

All notable changes to this project are written down here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-27

### Added

- `pdi-to-adf` skill and `pdi_to_adf.py`: converts a PDI estate into Azure Data Factory git JSON, one pipeline per
  job and one mapping data flow per transformation, with the linked services, datasets, triggers, global
  parameters and self-hosted runtime they need. It reads the mapper's model, so it takes the same inputs.
- A converter per step type (22) and per job entry type (20), each in a registry like the mapper's. Steps and
  entries with no converter become placeholders that keep the flow wired: an empty Derived Column or a parquet
  source for steps, and a pass-through or a Fail activity for entries.
- Every step, entry and connection is rated converts as is, needs review, or rewrite by hand, with the reasons and
  what to do. The backlog adds a parity test per pipeline and data flow and the factory's setup, sized S, M, L or
  XL (1, 4, 8 and 16 hours by default, `--hours` to change).
- Outputs: `adf/` (ADF git JSON), `backlog.csv`, and the migration plan as JSON, Markdown and a self-contained
  HTML page that shows the ADF JSON and data flow script behind each step.
- Conversion rules for the cases ADF handles differently: PDI failure hops that fire on any failure (ADF waits on
  the last entry of the chain failing or being skipped), variables set in a transformation and read by the job
  (a cache sink and a Set Variable activity), on-premises databases that data flows can't reach (a staging Copy
  to the lake), error hops (the sink's error handling), and Execute SQL steps with no hops (a pre-SQL script).
- Passwords become Key Vault secret references; no credential reaches any output, and the redaction test now
  checks every file the converter writes.
- A self check of every reference in the converted factory (`--strict` exits with 1 on a broken one), and a test
  that reads the converted sample back with adf-pipeline-mapper's own parser: no errors, no warnings.
- The live demo also publishes the migration plan and a map of the converted factory drawn by adf-pipeline-mapper.
- Golden files for the converted sample under `examples/output/convert`. 120 tests.

### Fixed

- The estate map kept the old scroll position when switching from the estate graph to a flow view, so the step
  you clicked could start off screen. A new view now starts at the top left, and a selected step is scrolled into
  view.

## [0.1.0] - 2026-12-27

### Added

- `pdi-pipeline-mapper` skill and `pdi_map.py`: reads Pentaho PDI jobs (`.kjb`) and transformations (`.ktr`), from
  one job or a whole folder, and follows Job and Transformation entries recursively, resolving
  `${Internal.Entry.Current.Directory}`, job parameter defaults and `kettle.properties`.
- One core parser that writes a single versioned JSON model (`schema_version` 1.0); the Markdown and HTML outputs
  read only that model.
- Job entries, hops with success, failure and unconditional conditions, failure paths and START schedules.
  Transformation steps, hops including error hops and filter targets, and the fields going in and out of each step.
- A handler registry with 22 step handlers (Table input and output, Execute SQL script, Database lookup, Merge join,
  Join rows, Stream lookup, Calculator, Filter rows, Sort rows, Group by, Memory group by, Select values, Add
  constants, Dummy, Generate rows, Modified JavaScript value, Text file input and output, CSV file input, Get and Set
  variables) and 19 job entry handlers. Unknown types are listed, keep their hops and pass fields on as incomplete.
- Tables and files read and written by every step and entry, from settings and from SQL.
- Variables and parameters: where each is declared, set (with scope), passed and read, and where its value comes from.
- 19 issue codes, including broken hops, missing sub-files, variables read and never set, unused variables,
  hardcoded and Kettle-obfuscated passwords, `SELECT *`, Table outputs with no error handling, unreachable entries
  and call loops. `--strict` exits with 1 on errors.
- Credentials redacted in every output, with a test that no secret from the sample reaches JSON, Markdown or HTML.
- Outputs: JSON, Markdown with Mermaid diagrams, and a self-contained interactive HTML page with an estate graph
  (job to transformation to table, click a table for every reader and writer) and a flow view per file.
- Invented sample estate (Larkspur Retail: 3 jobs, 6 transformations, planted problems) with golden files under
  `examples/output`.
- A mapping table from PDI steps and job entries to Azure Data Factory, Microsoft Fabric and dbt in the README.
- GitHub Actions: tests on Python 3.11 and 3.13, and a Pages workflow that publishes the live demo.
- 84 tests.
