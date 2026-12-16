"""Pull papers citing each watchlist entry from OpenAlex.
Usage: SSL_CERT_FILE=/root/.ccr/ca-bundle.crt python3 -I pull_citations.py watchlist.csv out.csv
Skips watchlist rows that were dropped (status not 'matched'). Re-runnable: output is
rebuilt each time; 'first_seen' is preserved from the previous output so new papers can be flagged.
"""
import csv, datetime, fnmatch, json, os, re, sys, time, unicodedata, urllib.parse, urllib.request

API = "https://api.openalex.org/works"
SEL = "id,doi,title,publication_date,publication_year,type,primary_location,authorships"

def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cell-science-citation-tracker"}), timeout=60) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2 * (i + 1))
    print("  failed:", err, file=sys.stderr); return None

src, out = sys.argv[1], sys.argv[2]
excl_p = sys.argv[3] if len(sys.argv) > 3 else None   # optional: file of author names whose papers are left out

def norm(name):
    return "".join(ch for ch in unicodedata.normalize("NFKD", name.lower()) if not unicodedata.combining(ch)).strip()
excluded = [norm(l) for l in open(excl_p, encoding="utf-8").read().splitlines() if l.strip() and not l.startswith("#")] if excl_p and os.path.exists(excl_p) else []
def is_ours_inst(name):
    """Only the Allen Institute for Cell Science counts as ours. Brain Science, Neural Dynamics, the plain
    "Allen Institute" label and the Allen Institute for AI are other groups, so their papers stay in."""
    return name.lower().startswith("allen institute for cell science")

keep_p = os.path.join(os.path.dirname(os.path.abspath(excl_p)), "keep_citing_dois.txt") if excl_p else None
keep_dois = {l.strip().lower() for l in open(keep_p, encoding="utf-8")
             if l.strip() and not l.startswith("#")} if keep_p and os.path.exists(keep_p) else set()

def is_excluded(author_names, inst_names, doi=""):
    """Left out as our own work when the Allen Institute for Cell Science is listed as an affiliation, or when ALL the listed people
    are authors. (The people alone are not enough when only some appear: they can be namesakes or collaborators.)"""
    if doi and doi.lower() in keep_dois:      # hand-picked papers that stay in despite the rule
        return False
    if any(is_ours_inst(i) for i in inst_names):
        return True
    hit = {pat for pat in excluded if any(fnmatch.fnmatch(norm(a), pat) for a in author_names)}
    return bool(excluded) and len(hit) == len(excluded)
skipped = set()
prev = {}
if os.path.exists(out):
    for r in csv.DictReader(open(out, encoding="utf-8")):
        prev[(r["cited_oa_id"], r["citing_oa_id"])] = r["first_seen"]
today = datetime.date.today().isoformat()

rows = []
watch = [r for r in csv.DictReader(open(src, encoding="utf-8")) if r["status"] == "matched" and r["oa_id"]]
for n, w in enumerate(watch, 1):
    wid = w["oa_id"].rsplit("/", 1)[-1]
    page, got = 1, 0
    while True:
        d = get(f"{API}?filter=cites:{wid}&per-page=200&page={page}&select={SEL}")
        if not d: break
        for c in d["results"]:
            auths = c.get("authorships") or []
            seen = {}
            for a in auths:
                for i in a.get("institutions", []):
                    if i.get("id") and i.get("display_name"):
                        seen[i["id"].rsplit("/", 1)[-1]] = i["display_name"]
            if is_excluded([a["author"]["display_name"] for a in auths if a.get("author", {}).get("display_name")], seen.values(), (c.get("doi") or "").replace("https://doi.org/", "")):
                skipped.add(c["id"]); continue
            ordered = sorted(seen.items(), key=lambda kv: kv[1])[:60]   # cap huge consortium papers
            pl = c.get("primary_location") or {}
            loc = pl.get("source") or {}
            key = (w["oa_id"], c["id"])
            rows.append({
                "cited_oa_id": w["oa_id"], "cited_doi": w["doi"], "cited_title": w["title"],
                "citing_oa_id": c["id"], "citing_doi": (c.get("doi") or "").replace("https://doi.org/", ""),
                "citing_title": c.get("title") or "", "citing_date": c.get("publication_date") or "",
                "citing_year": c.get("publication_year") or "", "citing_type": c.get("type") or "",
                "venue": loc.get("display_name") or "",
                # papers without a DOI (theses, some conference items) still get a link: the repository page, else OpenAlex
                "citing_url": "" if c.get("doi") else (pl.get("landing_page_url") or c["id"]),
                "authors": "; ".join(a["author"]["display_name"] for a in auths if a.get("author", {}).get("display_name")),
                "first_author": auths[0]["author"]["display_name"] if auths else "",
                "last_author": auths[-1]["author"]["display_name"] if auths else "",
                "n_authors": len(auths), "institutions": "; ".join(n for _, n in ordered),
                "inst_ids": ";".join(i for i, _ in ordered),
                "first_seen": prev.get(key, today),
            })
            got += 1
        if len(d["results"]) < 200 or page >= 50:   # last page (page paging caps at 10,000 results)
            break
        page += 1
        time.sleep(0.2)
    print(f"{n:>2}/{len(watch)} {got:>5} citing  (OpenAlex says {w['cited_by_count']})  {w['title'][:55]}")

with open(out, "w", newline="", encoding="utf-8") as f:
    wr = csv.DictWriter(f, fieldnames=list(rows[0].keys())); wr.writeheader(); wr.writerows(rows)
if skipped: print("left out (excluded authors):", len(skipped), "papers")
print("total rows:", len(rows), "| unique citing papers:", len({r['citing_oa_id'] for r in rows}))
