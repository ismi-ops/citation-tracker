"""Find papers that mention Allen Cell Collection lines, using Europe PMC full-text search.
Usage: python3 -I find_cell_line_mentions.py cell_lines.csv citations.csv out.csv [max_lines]

For every AICS-xxxx ID (plus the phrase "Allen Cell Collection") it
  1. runs a quoted full-text search on Europe PMC,
  2. opens each hit's full text (when available) and records the sentence naming the line and the
     section it sits in, so a methods-section use can be told apart from an acknowledgment,
  3. flags papers from the Allen Institute and papers that also cite one of our tracked publications.
'first_seen' is kept from the previous output so new mentions can be flagged on later runs.
Only open-access full text is searchable, so this undercounts real use.
"""
import csv, datetime, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
lines_p, cit_p, out_p = sys.argv[1:4]
max_lines = int(sys.argv[4]) if len(sys.argv) > 4 else None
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

# ---------- full-text context ----------
ID_RE = re.compile(r"AICS[\s\-‐-―_]*0*(\d{1,4})(?!\d)")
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

def context_for(pmcid):
    """-> {int line number: (role, section, snippet)} or None if no full text."""
    raw = fetch(f"{BASE}/{pmcid}/fullTextXML")
    if not raw:
        return None
    try:
        root = ET.fromstring(re.sub(rb"<!DOCTYPE[^>]*>", b"", raw))
    except ET.ParseError:
        return None
    found = {}
    for sect, text in blocks(root):
        for m in ID_RE.finditer(text):
            n = int(m.group(1))
            a, b = max(0, m.start() - 150), min(len(text), m.end() + 150)
            snip = ("…" if a else "") + text[a:b] + ("…" if b < len(text) else "")
            cand = (role_of(sect), sect[:80], snip)
            if n not in found or ROLE_RANK[cand[0]] < ROLE_RANK[found[n][0]]:
                found[n] = cand
        if "allen cell collection" in text.lower():
            m = re.search(r"allen cell collection", text, re.I)
            a, b = max(0, m.start() - 150), min(len(text), m.end() + 150)
            cand = (role_of(sect), sect[:80], ("…" if a else "") + text[a:b] + ("…" if b < len(text) else ""))
            if -1 not in found or ROLE_RANK[cand[0]] < ROLE_RANK[found[-1][0]]:
                found[-1] = cand
    return found

# ---------- run ----------
if os.environ.get("RETRY_UNVERIFIED") and os.path.exists(out_p):
    # Cheap repair pass over an existing output: re-read full text that failed before (gently, 2 at a time)
    # and fill in journal names. No new searching.
    rows = list(csv.DictReader(open(out_p, encoding="utf-8")))
    todo = sorted({r["pmcid"] for r in rows if r["role"] == "unverified" and r["pmcid"]})
    limit = int(os.environ.get("RETRY_LIMIT", "0") or 0)   # weekly run: a random handful, so a bad week cannot stall it
    if limit and len(todo) > limit:
        import random
        todo = random.sample(todo, limit)
    print(len(todo), "papers to retry", flush=True)
    with ThreadPoolExecutor(max_workers=2) as ex:
        got = dict(zip(todo, ex.map(context_for, todo)))
    keep, fixed, dropped = [], 0, 0
    for r in rows:
        c = got.get(r["pmcid"]) if r["role"] == "unverified" and r["pmcid"] else None
        if c is None:
            keep.append(r); continue
        num = -1 if r["aics_id"] == "COLLECTION" else int(r["aics_id"].split("-")[1])
        hit = c.get(num)
        if not hit:
            dropped += 1; continue          # full text read, ID not actually there
        r["role"], r["section"], r["context"] = hit
        fixed += 1; keep.append(r)
    need = sorted({r["pmcid"] for r in keep if r["pmcid"] and not r["journal"]})
    jmap = {}
    for i in range(0, len(need), 40):
        q = " OR ".join(f"PMCID:{x}" for x in need[i:i + 40])
        raw = fetch(f"{BASE}/search?query={urllib.parse.quote(q)}&format=json&resultType=lite&pageSize=100")
        for x in (json.loads(raw).get("resultList", {}).get("result", []) if raw else []):
            jmap[x.get("pmcid")] = x.get("journalTitle", "")
    for r in keep:
        if not r["journal"] and r["pmcid"] in jmap:
            r["journal"] = jmap[r["pmcid"]]
    with open(out_p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(keep[0].keys())); w.writeheader(); w.writerows(keep)
    from collections import Counter
    print(f"verified {fixed} rows, dropped {dropped} false hits, journals filled {sum(1 for r in keep if r['journal'])}/{len(keep)}")
    print("roles:", dict(Counter(r["role"] for r in keep)))
    sys.exit(0)

lines = list(csv.DictReader(open(lines_p, encoding="utf-8")))[:max_lines]
if os.environ.get("ONLY"):            # e.g. ONLY=AICS-0036,AICS-0097 for a quick test
    keep_ids = set(os.environ["ONLY"].split(","))
    lines = [l for l in lines if l["aics_id"] in keep_ids]
our_dois = {r["citing_doi"].lower() for r in csv.DictReader(open(cit_p, encoding="utf-8")) if r["citing_doi"]}
prev = {}          # (line, paper) -> previous output row (kept, not re-read: this is what makes runs incremental)
if os.path.exists(out_p):
    for r in csv.DictReader(open(out_p, encoding="utf-8")):
        prev[(r["aics_id"], r["paper_key"])] = r
checked_p = out_p + ".checked.json"     # (line, paper) pairs whose full text was read and did NOT name the line
checked = set(map(tuple, json.load(open(checked_p)))) if os.path.exists(checked_p) else set()

def short_form(aics_id):
    """AICS-0036 -> AICS-36 (None if identical)."""
    n = int(aics_id.split("-")[1])
    s = f"AICS-{n}"
    return s if s != aics_id else None

queries = []     # (line id, gene, query, form)
for l in lines:
    queries.append((l["aics_id"], l["gene_symbol"], f'"{l["aics_id"]}"', "full"))
    sf = short_form(l["aics_id"]) if os.environ.get("SHORT_FORMS", "1") == "1" else None
    if sf:
        queries.append((l["aics_id"], l["gene_symbol"], f'"{sf}"', "short"))
queries.append(("COLLECTION", "", '"Allen Cell Collection"', "full"))

papers, mention_of = {}, {}
with ThreadPoolExecutor(max_workers=4) as ex:
    results = list(ex.map(lambda q: search(q[2]), queries))
for (qid, gene, q, form), res in zip(queries, results):
    print(f"{qid:11} {form:5} {len(res):>4} papers", flush=True)
    for r in res:
        key = r.get("pmcid") or (r.get("source", "") + ":" + str(r.get("id", "")))
        papers[key] = r
        mention_of.setdefault(key, {}).setdefault(qid, set()).add(form)

def is_old(key):
    return all((q, key) in prev or (q, key) in checked for q in mention_of[key])
print(f"{len(papers)} unique papers; {sum(is_old(k) for k in papers)} already handled, reading the rest ...", flush=True)
pm = [k for k in papers if k.startswith("PMC") and not is_old(k)]
with ThreadPoolExecutor(max_workers=6) as ex:
    ctx = dict(zip(pm, ex.map(context_for, pm)))
print("full text read for", sum(v is not None for v in ctx.values()), "of", len(pm), flush=True)

rows = [r for r in prev.values()]
for r in rows:
    r.setdefault("form", "full")
gene_of = {l["aics_id"]: l["gene_symbol"] for l in lines}
for key, r in papers.items():
    authors = (r.get("authorList") or {}).get("author", []) or []
    first = authors[0].get("fullName", "") if authors else (r.get("authorString", "").split(",")[0])
    last = authors[-1].get("fullName", "") if authors else ""
    blob = (json.dumps(r.get("authorList", {})) + " " + (r.get("affiliation") or "")).lower()
    doi = (r.get("doi") or "").lower()
    c = ctx.get(key)
    for qid in sorted(mention_of[key]):
        if (qid, key) in prev:      # already recorded; only note if a short form also matched
            continue
        if (qid, key) in checked:
            continue
        num = -1 if qid == "COLLECTION" else int(qid.split("-")[1])
        hit = (c or {}).get(num)
        if c is not None and not hit:
            checked.add((qid, key))
            continue   # full text read, but the ID is not actually there (search artefact): drop
        if not hit and mention_of[key][qid] == {"short"}:
            continue   # short form found only by the search and full text could not confirm it: too noisy (AICS-36 is not unique)
        role, section, snip = hit if hit else ("unverified", "", "")
        rows.append({
            "aics_id": qid, "gene_symbol": gene_of.get(qid, ""), "paper_key": key,
            "pmcid": r.get("pmcid", ""), "pmid": r.get("pmid", ""), "doi": doi, "source": r.get("source", ""),
            "title": " ".join((r.get("title") or "").split()), "first_author": first, "last_author": last,
            "n_authors": len(authors) or "", "journal": ((r.get("journalInfo") or {}).get("journal") or {}).get("title") or r.get("journalTitle") or (r.get("bookOrReportDetails") or {}).get("publisher", "") or "",
            "pub_date": r.get("firstPublicationDate") or r.get("pubYear", ""), "pub_year": r.get("pubYear", ""),
            "is_preprint": "yes" if r.get("source") == "PPR" or (r.get("pubTypeList", {}) or {}).get("pubType") == "preprint" else "no",
            "is_allen": "yes" if "allen institute" in blob else "no",
            "cites_ours": "yes" if doi and doi in our_dois else "no",
            "role": role, "section": section, "context": snip,
            "form": "+".join(sorted(mention_of[key][qid])),
            "first_seen": today,
        })
rows.sort(key=lambda x: (x["pub_date"] or ""), reverse=True)
json.dump(sorted(checked), open(checked_p, "w"))
with open(out_p, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
from collections import Counter
print("rows:", len(rows), "| papers:", len({r['paper_key'] for r in rows}))
print("roles:", dict(Counter(r["role"] for r in rows)))
print("allen-affiliated rows:", sum(r["is_allen"] == "yes" for r in rows), "| also cite our papers:", sum(r["cites_ours"] == "yes" for r in rows))
