"""Build the encrypted dashboard page.
Usage: SITE_PASSWORD=... python3 -I build_site.py watchlist.csv citations.csv template.html out.html [mentions.csv cell_lines.csv institutions.csv world.path.txt]
The data is encrypted in the output (AES-256-GCM, key from PBKDF2-SHA256), so the page and the
site files are unreadable without the password. The password is never written to disk.
"""
import zlib, base64, csv, datetime, hashlib, html, json, os, re, sys
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

watch_p, cit_p, tpl_p, out_p = sys.argv[1:5]
pw = os.environ.get("SITE_PASSWORD", "")
if len(pw) < 8:
    sys.exit("Set SITE_PASSWORD (at least 8 characters) in the environment.")

def clean(x):
    """Titles from OpenAlex / Europe PMC can carry HTML tags and entities (<i>, &gt;): store plain text."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x or ""))).strip()

def clean_venue(v):
    """'bioRxiv (Cold Spring Harbor Laboratory)' -> 'bioRxiv' (same for medRxiv)."""
    return re.sub(r"\s*\(Cold Spring Harbor Laboratory\)", "", clean(v))

pubs = []
for r in csv.DictReader(open(watch_p, encoding="utf-8")):
    pubs.append({"id": r["oa_id"].rsplit("/", 1)[-1], "title": r["title"], "year": r["year"],
                 "venue": r["venue"], "doi": r["doi"], "url": r["url"], "section": r["section"]})
pub_ids = {p["id"] for p in pubs}

citing = {}
for r in csv.DictReader(open(cit_p, encoding="utf-8")):
    pid = r["cited_oa_id"].rsplit("/", 1)[-1]
    if pid not in pub_ids:
        continue
    c = citing.get(r["citing_oa_id"])
    if not c:
        c = citing[r["citing_oa_id"]] = {
            "t": clean(r["citing_title"]), "doi": r["citing_doi"], "url": r.get("citing_url", ""), "d": r["citing_date"], "y": r["citing_year"],
            "ty": r["citing_type"], "v": clean_venue(r["venue"]), "fa": r["first_author"], "la": r["last_author"],
            "au": [a for a in r.get("authors", "").split("; ") if a],
            "n": r["n_authors"], "in": [i for i in r.get("inst_ids", "").split(";") if i],
            "fs": r["first_seen"], "p": []}
    c["p"].append(pid)
    c["fs"] = min(c["fs"], r["first_seen"])

# abstracts (optional 9th argument): data/abstracts.csv from fetch_abstracts.py
if len(sys.argv) > 9 and os.path.exists(sys.argv[9]):
    ab = {r["citing_oa_id"]: r["abstract"] for r in csv.DictReader(open(sys.argv[9], encoding="utf-8")) if r["abstract"]}
    for oid, c in citing.items():
        if oid in ab:
            c["ab"] = clean(ab[oid])

rows = sorted(citing.values(), key=lambda c: c["d"], reverse=True)

# ---- institutions (name, country, type, lat, lon, city) for every institution that cites us
fallback = {}
for r in csv.DictReader(open(cit_p, encoding="utf-8")):
    for i, n in zip(r.get("inst_ids", "").split(";"), r["institutions"].split("; ")):
        if i:
            fallback.setdefault(i, n)
used = {i for c in rows for i in c["in"]}
insts = {i: [fallback.get(i, i), "", "", None, None, ""] for i in used}
if len(sys.argv) > 7 and os.path.exists(sys.argv[7]):
    for r in csv.DictReader(open(sys.argv[7], encoding="utf-8")):
        if r["id"] in used:
            insts[r["id"]] = [r["name"] or fallback.get(r["id"], r["id"]), r["country"], r["type"],
                              round(float(r["lat"]), 2) if r["lat"] != "" else None,
                              round(float(r["lon"]), 2) if r["lon"] != "" else None, r["city"]]
world = open(sys.argv[8], encoding="utf-8").read().strip() if len(sys.argv) > 8 and os.path.exists(sys.argv[8]) else ""

# ---- optional: cell line mentions (one entry per paper, with a note per line)
lines_out, mentions_out = [], []
if len(sys.argv) > 6 and os.path.exists(sys.argv[5]):
    meta = {r["aics_id"]: r for r in csv.DictReader(open(sys.argv[6], encoding="utf-8"))}
    lines_out = [{"id": k, "gene": v["gene_symbol"], "protein": v["protein"], "structure": v["structure"]} for k, v in meta.items()]
    lines_out.append({"id": "COLLECTION", "gene": "", "protein": "Allen Cell Collection (general mention)", "structure": ""})
    by_paper = {}
    for r in csv.DictReader(open(sys.argv[5], encoding="utf-8")):
        m = by_paper.get(r["paper_key"])
        if not m:
            m = by_paper[r["paper_key"]] = {
                "t": clean(r["title"]), "doi": r["doi"], "pmc": r["pmcid"], "d": r["pub_date"], "y": r["pub_year"],
                "j": clean_venue(r["journal"]), "fa": r["first_author"], "la": r["last_author"], "n": r["n_authors"],
                "pre": r["is_preprint"] == "yes", "al": r["is_allen"] == "yes", "ours": r["cites_ours"] == "yes",
                "fs": r["first_seen"], "l": []}
        m["l"].append([r["aics_id"], r["role"], r["section"], r["context"]])
        m["fs"] = min(m["fs"], r["first_seen"])
    rank = {"methods": 0, "text": 1, "acknowledgments/other": 2, "unverified": 3}
    for m in by_paper.values():
        m["role"] = min((x[1] for x in m["l"]), key=lambda x: rank.get(x, 9))
    mentions_out = sorted(by_paper.values(), key=lambda m: m["d"], reverse=True)
# ---- optional: our software tools (argv 10) and the papers naming them (argv 11)
tools_out, tool_mentions_out = [], []
if len(sys.argv) > 10 and os.path.exists(sys.argv[10]):
    tools_out = [{"id": r["tool_id"], "name": r["name"], "kind": r["kind"], "desc": r["description"], "url": r["url"], "gh": r.get("github", "")}
                 for r in csv.DictReader(open(sys.argv[10], encoding="utf-8"))]
    tp = {}
    if len(sys.argv) > 11 and os.path.exists(sys.argv[11]):
        for r in csv.DictReader(open(sys.argv[11], encoding="utf-8")):
            m = tp.get(r["paper_key"])
            if not m:
                m = tp[r["paper_key"]] = {
                    "t": clean(r["title"]), "doi": r["doi"], "pmc": r["pmcid"], "d": r["pub_date"], "y": r["pub_year"],
                    "j": clean_venue(r["journal"]), "fa": r["first_author"], "la": r["last_author"], "n": r["n_authors"],
                    "pre": r["is_preprint"] == "yes", "al": r["is_allen"] == "yes", "ours": r["cites_ours"] == "yes",
                    "fs": r["first_seen"], "l": []}
            m["l"].append([r["tool_id"], r["role"], r["section"], r["context"]])
            m["fs"] = min(m["fs"], r["first_seen"])
        tool_mentions_out = sorted(tp.values(), key=lambda m: m["d"], reverse=True)

first_seen = sorted({c["fs"] for c in rows})
payload = {
    "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
    "baseline": first_seen[0] if first_seen else "",   # the first-ever pull: nothing counts as "new" then
    "pubs": pubs, "citing": rows, "lines": lines_out, "mentions": mentions_out, "tools": tools_out, "toolmentions": tool_mentions_out,
    "insts": insts, "world": world,
}
data = zlib.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)   # abstracts make it big; the browser inflates after decrypting

salt, iv, iters = os.urandom(16), os.urandom(12), 250_000
key = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iters, 32)
ct = AESGCM(key).encrypt(iv, data, None)          # ciphertext || tag, as WebCrypto expects
enc = {"salt": base64.b64encode(salt).decode(), "iv": base64.b64encode(iv).decode(),
       "z": 1, "iter": iters, "ct": base64.b64encode(ct).decode()}

html = open(tpl_p, encoding="utf-8").read().replace("__ENCRYPTED__", json.dumps(enc))
os.makedirs(os.path.dirname(out_p) or ".", exist_ok=True)
open(out_p, "w", encoding="utf-8").write(html)
print(f"{len(pubs)} publications, {len(rows)} citing papers, {len(mentions_out)} papers mentioning cell lines -> {out_p} ({len(html)//1024} KB, encrypted)")
