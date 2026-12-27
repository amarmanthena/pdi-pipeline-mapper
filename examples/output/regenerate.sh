#!/bin/sh
# Rebuild the golden files under examples/output from the sample estate: the map, the job reports and the
# converted factory with its migration plan. Run from the repo root.
# tests/test_golden.py fails when these are out of date.
set -e
MAP=skills/pdi-pipeline-mapper/scripts/pdi_map.py
python "$MAP" examples/estate --out examples/output --title "PDI estate map: invented Larkspur Retail" > /dev/null
mkdir -p examples/output/jobs
for job in jb_nightly_master jb_weekly_promo; do
  python "$MAP" "examples/estate/jobs/$job.kjb" --format md --title "Job map: $job" > "examples/output/jobs/$job.md"
done
rm -rf examples/output/convert
python skills/pdi-to-adf/scripts/pdi_to_adf.py examples/estate --out examples/output/convert --factory adf-larkspur-pdi \
  --title "PDI to ADF migration plan: invented Larkspur Retail" --map-url ../pdi-map.html 2> /dev/null
