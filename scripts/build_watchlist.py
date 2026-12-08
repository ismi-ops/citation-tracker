"""Turn the matched publication list into the final watchlist.
Usage: python3 -I build_watchlist.py matched.csv overrides.csv out.csv
Keeps matched, non-preprint entries. data/overrides.csv lets a person fix things by hand:
  url,action,doi,note
  <page url>,exclude,,why          -> drop this entry
  <page url>,doi,10.xxxx/yyyy,why  -> force this DOI (looked up again on the next match run)
"""
import csv, sys
matched, overrides, out = sys.argv[1:4]
ov = {r["url"]: r for r in csv.DictReader(open(overrides, encoding="utf-8"))}
rows = list(csv.DictReader(open(matched, encoding="utf-8")))
keep = []
for r in rows:
    o = ov.get(r["url"], {})
    if r["section"] == "Preprint" or o.get("action") == "exclude":
        continue
    if r["status"] != "matched":
        print("not matched (add a DOI or exclude in data/overrides.csv):", r["title"][:80])
        continue
    keep.append(r)
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(keep)
print(len(keep), "publications in watchlist")
