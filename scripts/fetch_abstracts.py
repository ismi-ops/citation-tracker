"""Fetch abstracts of the citing papers from OpenAlex (no key needed).
Usage: python3 -I fetch_abstracts.py citations.csv abstracts.csv
Incremental: only papers not already in abstracts.csv (or stored cut short) are looked up (a paper with no abstract is stored as empty).
OpenAlex ships abstracts as an inverted index (word -> positions); this puts the words back in order.
"""
import csv, json, os, sys, time, urllib.request

cit_p, out_p = sys.argv[1:3]
MAX_CHARS = 10000      # only a safety net: abstracts are kept whole (the page compresses them)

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

def rebuild(inv):
    if not inv:
        return ""
    words = {}
    for w, pos in inv.items():
        for p in pos:
            words[p] = w
    text = " ".join(words[k] for k in sorted(words))
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rsplit(" ", 1)[0] + " …"
    return text

have = {}
if os.path.exists(out_p):
    for r in csv.DictReader(open(out_p, encoding="utf-8")):
        have[r["citing_oa_id"]] = r["abstract"]
ids = sorted({r["citing_oa_id"] for r in csv.DictReader(open(cit_p, encoding="utf-8"))})
todo = [i for i in ids if i not in have or have[i].endswith(" …")]   # also redo abstracts an older version cut short
print(len(ids), "citing papers;", len(todo), "abstracts to fetch", flush=True)

for k in range(0, len(todo), 50):
    batch = todo[k:k + 50]
    short = "|".join(i.rsplit("/", 1)[-1] for i in batch)
    d = get(f"https://api.openalex.org/works?filter=openalex:{short}&per-page=50&select=id,abstract_inverted_index")
    if not d:
        continue                                   # leave for the next run
    got = {w["id"]: rebuild(w.get("abstract_inverted_index")) for w in d["results"]}
    for i in batch:
        if i in got:
            have[i] = got[i]
    time.sleep(0.2)
    if (k // 50) % 10 == 0:
        print(f"  {min(k + 50, len(todo))}/{len(todo)}", flush=True)

keep = set(ids)                                   # drop papers that are no longer tracked
rows = [{"citing_oa_id": i, "abstract": a} for i, a in have.items() if i in keep]
with open(out_p, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["citing_oa_id", "abstract"]); w.writeheader(); w.writerows(rows)
print("abstracts stored:", sum(1 for r in rows if r["abstract"]), "of", len(rows))
