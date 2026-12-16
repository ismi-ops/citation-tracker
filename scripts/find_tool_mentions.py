"""Find papers that mention our software tools by name, using Europe PMC full-text search.
Usage: python3 -I find_tool_mentions.py tools.csv citations.csv out.csv
Same idea as the cell line search: quoted full-text queries per tool, then the paper's full text is opened and the sentence
naming the tool is recorded together with the section it sits in. Incremental: papers already handled are not read again.
Only open-access full text is searchable, so this undercounts real use.
"""
import csv, datetime, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
tools_p, cit_p, out_p = sys.argv[1:4]
today = datetime.date.today().isoformat()

def fetch(url, retries=4):
    err = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "cell-science-citation-tracker"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except Exception as e:
            err = e
        time.sleep(2 * (i + 1))
    print("  failed:", url[:90], err, file=sys.stderr)
    return None

def search(query):
    out, cursor = [], "*"
    while True:
        raw = fetch(f"{BASE}/search?query={urllib.parse.quote(query)}&format=json&resultType=core"
                    f"&pageSize=500&cursorMark={urllib.parse.quote(cursor)}")
        if not raw:
            break
        d = json.loads(raw)
        res = d.get("resultList", {}).get("result", [])
        out += res
        nxt = d.get("nextCursorMark")
        if not res or not nxt or nxt == cursor:
            break
        cursor = nxt
        time.sleep(0.15)
    return out

BLOCK_TAGS = {"p", "table-wrap", "list", "disp-quote", "fig", "supplementary-material", "boxed-text"}
def blocks(root):
    out = []
    def walk(el, sect):
        for ch in el:
            if ch.tag == "sec":
                t = "".join((ch.find("title").itertext())) if ch.find("title") is not None else ""
                walk(ch, f"{sect} > {t}" if sect and t else (t or sect))
            elif ch.tag in BLOCK_TAGS:
                out.append((sect, " ".join("".join(ch.itertext()).split())))
            elif ch.tag in ("body", "back", "app-group", "app", "fn-group", "notes", "glossary"):
                walk(ch, sect)
            elif ch.tag == "ack":
                walk(ch, "Acknowledgments")
    for a in root.iter("abstract"):
        out.append(("Abstract", " ".join("".join(a.itertext()).split())))
    walk(root, "")
    return out

def role_of(section):
    s = section.lower()
    if re.search(r"method|material|key resource|cell line|cell culture|reagent|experimental|star|resource", s): return "methods"
    if re.search(r"acknowledg|funding|contribution|competing|data avail|declaration|disclos|support", s): return "acknowledgments/other"
    return "text"
ROLE_RANK = {"methods": 0, "text": 1, "acknowledgments/other": 2}


def context_for(pmcid, tools):
    """-> {tool_id: (role, section, snippet)} or None if the full text could not be read."""
    raw = fetch(f"{BASE}/{pmcid}/fullTextXML")
    if not raw:
        return None
    try:
        root = ET.fromstring(re.sub(rb"<!DOCTYPE[^>]*>", b"", raw))
    except ET.ParseError:
        return None
    found = {}
    for sect, text in blocks(root):
        for t in tools:
            m = t["_re"].search(text)
            if not m:
                continue
            if t["_ctx"] and not t["_ctx"].search(text):
                continue          # ambiguous names (AGAVE, Vol-E) must sit in a sentence that talks about imaging/viewing
            a, b = max(0, m.start() - 150), min(len(text), m.end() + 150)
            cand = (role_of(sect), sect[:80], ("…" if a else "") + text[a:b] + ("…" if b < len(text) else ""))
            if t["tool_id"] not in found or ROLE_RANK[cand[0]] < ROLE_RANK[found[t["tool_id"]][0]]:
                found[t["tool_id"]] = cand
    return found

tools = list(csv.DictReader(open(tools_p, encoding="utf-8")))
for t in tools:
    t["_re"] = re.compile(t["pattern"])
    t["_ctx"] = re.compile(t["context_pattern"], re.I) if t.get("context_pattern") else None
by_id = {t["tool_id"]: t for t in tools}
our_dois = {r["citing_doi"].lower() for r in csv.DictReader(open(cit_p, encoding="utf-8")) if r["citing_doi"]}

prev = {}
if os.path.exists(out_p):
    for r in csv.DictReader(open(out_p, encoding="utf-8")):
        prev[(r["tool_id"], r["paper_key"])] = r
checked_p = out_p + ".checked.json"
checked = set(map(tuple, json.load(open(checked_p)))) if os.path.exists(checked_p) else set()

queries = [(t["tool_id"], q) for t in tools for q in t["queries"].split("|") if q]
with ThreadPoolExecutor(max_workers=4) as ex:
    results = list(ex.map(lambda q: search(q[1]), queries))
papers, mention_of = {}, {}
for (tid, q), res in zip(queries, results):
    print(f"{tid:11} {len(res):>4} papers  {q[:60]}", flush=True)
    for r in res:
        key = r.get("pmcid") or (r.get("source", "") + ":" + str(r.get("id", "")))
        papers[key] = r
        mention_of.setdefault(key, set()).add(tid)

def is_old(key):
    return all((t, key) in prev or (t, key) in checked for t in mention_of[key])
pm = [k for k in papers if k.startswith("PMC") and not is_old(k)]
limit = int(os.environ.get("READ_LIMIT", "0") or 0)       # weekly run: read at most this many new full texts, the rest next week
postponed = set(pm[limit:]) if limit else set()
pm = pm[:limit] if limit else pm
print(f"{len(papers)} unique papers; {sum(is_old(k) for k in papers)} already handled; reading {len(pm)} full texts ...", flush=True)
with ThreadPoolExecutor(max_workers=6) as ex:
    ctx = dict(zip(pm, ex.map(lambda k: context_for(k, tools), pm)))
print("full text read for", sum(v is not None for v in ctx.values()), "of", len(pm), flush=True)

rows = list(prev.values())
for key, r in papers.items():
    authors = (r.get("authorList") or {}).get("author", []) or []
    first = authors[0].get("fullName", "") if authors else (r.get("authorString", "").split(",")[0])
    last = authors[-1].get("fullName", "") if authors else ""
    blob = (json.dumps(r.get("authorList", {})) + " " + (r.get("affiliation") or "")).lower()
    doi = (r.get("doi") or "").lower()
    c = ctx.get(key)
    if key in postponed:
        continue
    for tid in sorted(mention_of[key]):
        if (tid, key) in prev or (tid, key) in checked:
            continue
        hit = (c or {}).get(tid)
        if c is not None and not hit:
            checked.add((tid, key)); continue     # full text read, the tool is not really named there
        role, section, snip = hit if hit else ("unverified", "", "")
        rows.append({
            "tool_id": tid, "paper_key": key, "pmcid": r.get("pmcid", ""), "pmid": r.get("pmid", ""), "doi": doi,
            "source": r.get("source", ""), "title": " ".join((r.get("title") or "").split()),
            "first_author": first, "last_author": last, "n_authors": len(authors) or "",
            "journal": ((r.get("journalInfo") or {}).get("journal") or {}).get("title") or r.get("journalTitle") or (r.get("bookOrReportDetails") or {}).get("publisher", "") or "",
            "pub_date": r.get("firstPublicationDate") or r.get("pubYear", ""), "pub_year": r.get("pubYear", ""),
            "is_preprint": "yes" if r.get("source") == "PPR" or (r.get("pubTypeList", {}) or {}).get("pubType") == "preprint" else "no",
            "is_allen": "yes" if "allen institute" in blob else "no",
            "cites_ours": "yes" if doi and doi in our_dois else "no",
            "role": role, "section": section, "context": snip, "first_seen": today,
        })
rows.sort(key=lambda x: (x["pub_date"] or ""), reverse=True)
json.dump(sorted(checked), open(checked_p, "w"))
fields = ["tool_id", "paper_key", "pmcid", "pmid", "doi", "source", "title", "first_author", "last_author", "n_authors", "journal",
          "pub_date", "pub_year", "is_preprint", "is_allen", "cites_ours", "role", "section", "context", "first_seen"]
with open(out_p, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)
from collections import Counter
print("rows:", len(rows), "| papers:", len({r["paper_key"] for r in rows}))
print("per tool:", dict(Counter(r["tool_id"] for r in rows)))
print("roles:", dict(Counter(r["role"] for r in rows)))
print("outside Allen:", sum(r["is_allen"] == "no" for r in rows))
