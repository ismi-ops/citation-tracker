"""Look up location, country and type for every institution that appears in citations.csv.
Usage: python3 -I geocode_institutions.py citations.csv institutions.csv
Uses OpenAlex (city-level coordinates). Already-known institutions are kept, so re-runs only look up new ones.
"""
import csv, json, os, sys, time, urllib.parse, urllib.request

cit_p, out_p = sys.argv[1:3]
need = set()
for r in csv.DictReader(open(cit_p, encoding="utf-8")):
    need.update(i for i in r.get("inst_ids", "").split(";") if i)
known = {}
if os.path.exists(out_p):
    known = {r["id"]: r for r in csv.DictReader(open(out_p, encoding="utf-8"))}
todo = sorted(need - set(known))
print(f"{len(need)} institutions in citations, {len(known)} already known, {len(todo)} to look up")

def get(url):
    err = None
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "cell-science-citation-tracker"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2 * (i + 1))
    print("  failed:", err, file=sys.stderr)
    return None

for i in range(0, len(todo), 50):
    batch = todo[i:i + 50]
    d = get("https://api.openalex.org/institutions?filter=openalex:" + urllib.parse.quote("|".join(batch)) +
            "&per-page=50&select=id,display_name,country_code,type,geo")
    got = set()
    for r in (d or {}).get("results", []):
        geo = r.get("geo") or {}
        iid = r["id"].rsplit("/", 1)[-1]
        known[iid] = {"id": iid, "name": r.get("display_name") or "", "country": r.get("country_code") or "",
                      "type": r.get("type") or "", "lat": geo.get("latitude") if geo.get("latitude") is not None else "",
                      "lon": geo.get("longitude") if geo.get("longitude") is not None else "", "city": geo.get("city") or ""}
        got.add(iid)
    for iid in batch:               # keep a row even if OpenAlex returned nothing, so we do not ask again forever
        if iid not in got and iid not in known:
            known[iid] = {"id": iid, "name": "", "country": "", "type": "", "lat": "", "lon": "", "city": ""}
    print(f"  {min(i + 50, len(todo))}/{len(todo)}", flush=True)
    time.sleep(0.2)

rows = sorted(known.values(), key=lambda r: r["id"])
with open(out_p, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["id", "name", "country", "type", "lat", "lon", "city"]); w.writeheader(); w.writerows(rows)
print("with coordinates:", sum(1 for r in rows if r["lat"] != ""), "of", len(rows))
