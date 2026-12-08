"""Match watchlist entries to DOIs / OpenAlex IDs.
Usage: python3 -I match_dois.py in.csv out.csv [overrides.csv]
For each entry: (1) derive a DOI from the URL when possible, (2) title-search OpenAlex,
(3) compare and assign a status: matched / review / unmatched.
"""
import csv, difflib, json, re, sys, time, urllib.parse, urllib.request

API = "https://api.openalex.org/works"
SEL = "id,doi,title,publication_year,cited_by_count,type,authorships"

def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cell-science-citation-tracker"}), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            err = e
            time.sleep(2 * (i + 1))
    print("  request failed:", err, file=sys.stderr)
    return None

def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", (s or "").lower().replace("-", " "))).strip()

def doi_from_url(u):
    u = urllib.parse.unquote(u)
    for pat in (r"doi\.org/(10\.\d{4,9}/[^\s?#]+)", r"/doi/(?:full/|abs/)?(10\.\d{4,9}/[^\s?#]+)",
                r"biorxiv\.org/content/(10\.1101/\d{4}\.\d{2}\.\d{2}\.\d+)"):
        m = re.search(pat, u)
        if m:
            return m.group(1).rstrip(".")
    m = re.search(r"nature\.com/articles/(s\d{5}-\d{3}-\d{5}-\w)", u)
    if m:
        return "10.1038/" + m.group(1)
    m = re.search(r"micropublication\.org/journals/biology/(micropub-biology-\d+)", u)
    if m:
        return "10.17912/" + m.group(1)
    return ""

def surname_set(authors_text):
    # page format: "Hookway C, Borensztejn A, ..."  -> surnames
    return {norm(a.split()[0]) for a in re.split(r",", authors_text) if a.strip() and a.split()}

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
overrides = {}
if len(sys.argv) > 3:   # optional: data/overrides.csv (url,action,doi,note)
    overrides = {r["url"]: r for r in csv.DictReader(open(sys.argv[3], encoding="utf-8"))}
out = []
for n, r in enumerate(rows, 1):
    title = r["title"]
    o = overrides.get(r["url"], {})
    cand_doi = o.get("doi") if o.get("action") == "doi" and o.get("doi") else doi_from_url(r["url"])
    best, via = None, ""
    if cand_doi:
        w = get(f"{API}/doi:{cand_doi}?select={SEL}")
        if w and w.get("id"):
            best, via = w, "url-doi"
    if not best:
        q = urllib.parse.quote(re.sub(r"[,:;]", " ", title))
        d = get(f"{API}?filter=title.search:{q}&per-page=5&select={SEL}")
        cands = (d or {}).get("results", [])
        scored = sorted(((difflib.SequenceMatcher(None, norm(title), norm(c.get("title"))).ratio(), c) for c in cands),
                        key=lambda x: -x[0])
        if scored:
            best, via = scored[0][1], "title-search"
    sim = difflib.SequenceMatcher(None, norm(title), norm((best or {}).get("title"))).ratio() if best else 0
    ours = surname_set(r["authors"])
    theirs = {norm(a["author"]["display_name"].split()[-1]) for a in (best or {}).get("authorships", [])}
    overlap = len(ours & theirs) / max(1, len(ours)) if ours else 0
    try:
        yr_ok = abs(int(r["year"]) - int(best["publication_year"])) <= 1
    except Exception:
        yr_ok = False
    if best and sim >= 0.92 and (overlap >= 0.3 or not ours):
        status = "matched"
    elif best and sim >= 0.75:
        status = "review"
    else:
        status = "unmatched"
    out.append({**r, "status": status, "match_via": via, "similarity": round(sim, 3),
                "author_overlap": round(overlap, 2), "year_close": yr_ok,
                "oa_id": (best or {}).get("id", ""), "doi": ((best or {}).get("doi") or "").replace("https://doi.org/", ""),
                "oa_title": (best or {}).get("title", ""), "oa_year": (best or {}).get("publication_year", ""),
                "oa_type": (best or {}).get("type", ""), "cited_by_count": (best or {}).get("cited_by_count", "")})
    print(f"{n:>3}/{len(rows)} {status:9} {sim:.2f} {title[:60]}")
    time.sleep(0.25)

with open(sys.argv[2], "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
    w.writeheader(); w.writerows(out)
from collections import Counter
print(Counter(o["status"] for o in out))
