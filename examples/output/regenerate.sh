#!/bin/sh
# Rebuild the golden files under examples/output from the sample estate. Run from the repo root.
# tests/test_golden.py fails when these are out of date.
set -e
MAP=skills/pdi-pipeline-mapper/scripts/pdi_map.py
python "$MAP" examples/estate --out examples/output --title "PDI estate map: invented Larkspur Retail" > /dev/null
mkdir -p examples/output/jobs
for job in jb_nightly_master jb_weekly_promo; do
  python "$MAP" "examples/estate/jobs/$job.kjb" --format md --title "Job map: $job" > "examples/output/jobs/$job.md"
done
