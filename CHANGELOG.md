# Changelog

All notable changes to this project are written down here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
