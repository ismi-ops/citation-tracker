#!/usr/bin/env bash
# Full refresh: website -> publication list -> DOIs -> watchlist -> citing papers -> encrypted page.
# Needs SITE_PASSWORD in the environment. Run from the repo root.
set -euo pipefail
mkdir -p build site-out
curl -sSf --retry 3 https://www.allencell.org/publications.html -o build/pubs.html
python3 -I scripts/parse_publications.py build/pubs.html data/publications_raw.csv
python3 -I scripts/match_dois.py data/publications_raw.csv data/publications_matched.csv data/overrides.csv
python3 -I scripts/build_watchlist.py data/publications_matched.csv data/overrides.csv data/watchlist.csv

prev=$(wc -l < data/citations.csv 2>/dev/null || echo 0)
cp data/citations.csv build/citations.prev.csv 2>/dev/null || true
python3 -I scripts/pull_citations.py data/watchlist.csv data/citations.csv data/excluded_authors.txt
now=$(wc -l < data/citations.csv)
# Safety net: a partial OpenAlex outage must not wipe history (it would also reset "new" flags).
if [ "$prev" -gt 100 ] && [ "$now" -lt $(( prev * 9 / 10 )) ]; then
  echo "citations dropped from $prev to $now rows - keeping the previous file and stopping" >&2
  cp build/citations.prev.csv data/citations.csv
  exit 1
fi
python3 -I scripts/geocode_institutions.py data/citations.csv data/institutions.csv
# Gently re-read a few cell line papers whose full text failed before (Europe PMC is flaky); never fails the run.
if [ -f data/cell_line_mentions.csv ] && [ "${GITHUB_EVENT_NAME:-}" != "push" ]; then   # not on code pushes: Europe PMC can make it slow
  RETRY_UNVERIFIED=1 RETRY_LIMIT=6 timeout 15m python3 -I scripts/find_cell_line_mentions.py data/cell_lines.csv data/citations.csv data/cell_line_mentions.csv || echo "mention retry skipped" >&2
fi
if [ "${GITHUB_EVENT_NAME:-}" != "push" ]; then   # tool name search: weekly only, a bounded number of new full texts per run
  READ_LIMIT=150 timeout 20m python3 -I scripts/find_tool_mentions.py data/tools.csv data/citations.csv data/tool_mentions.csv || echo "tool search skipped" >&2
fi
python3 -I scripts/fetch_abstracts.py data/citations.csv data/abstracts.csv || echo "abstract fetch skipped" >&2
python3 -I scripts/build_site.py data/watchlist.csv data/citations.csv site/template.html site-out/index.html data/cell_line_mentions.csv data/cell_lines.csv data/institutions.csv site/world.path.txt data/abstracts.csv data/tools.csv data/tool_mentions.csv
