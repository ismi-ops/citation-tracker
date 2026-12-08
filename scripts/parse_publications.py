"""Parse the Allen Cell Explorer publications page into a CSV watchlist.
Usage: python3 -I parse_publications.py pubs.html out.csv
"""
import csv, html, re, sys
from collections import Counter

src, out = sys.argv[1], sys.argv[2]
t = open(src, encoding="utf-8", errors="replace").read()
body = t[t.find("A comprehensive list of publications"):]

SECTION_MAP = {"Scientific articles": "Article", "Preprinted versions": "Preprint",
               "Protocols.io": "Protocol", "Posters": "Poster"}
heads = sorted(
    (m.start(), SECTION_MAP.get(re.sub(r"<[^>]+>", "", m.group(1)).strip(), "Other"))
    for m in re.finditer(r"<h2[^>]*>(.*?)</h2>", body, re.S)
)

def section_at(pos):
    cur = "Other"
    for p, n in heads:
        if p <= pos:
            cur = n
    return cur

def clean(s):
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ ​﻿]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return re.sub(r"\s+([,.;])", r"\1", s)

DATE_END = re.compile(
    r"[,.]?\s*((?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+)?(?:\d{1,2},\s*)?(?:19|20)\d\d)\s*\.?\s*$")

rows, skipped = [], []
for m in re.finditer(r'<div class="paragraph"[^>]*>(.*?)</div>', body, re.S):
    inner = m.group(1)
    sec = section_at(m.start())
    # pick the first anchor whose text looks like a title (not "here", not a bare link)
    anchors = list(re.finditer(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', inner, re.S))
    pick = next((a for a in anchors if len(clean(a.group(2))) >= 20), None)
    if not pick:
        continue
    title = re.sub(r"^Preprint:\s*", "", clean(pick.group(2)))
    url = html.unescape(pick.group(1))
    rest = clean(inner[pick.end():])
    if not rest:                       # title-only entry (e.g. protocols)
        authors = venue = date = ""
    else:
        dm = DATE_END.search(rest)
        date = dm.group(1) if dm else ""
        head = rest[:dm.start()] if dm else rest
        head = head.rstrip(" ,.")
        k = head.rfind(". ")
        authors, venue = (head[:k], head[k + 2:]) if k > 0 else (head, "")
    yr = re.search(r"(?:19|20)\d\d", date)
    if sec == "Other" and not yr:
        continue                       # site blurbs, not publications
    rows.append({
        "section": sec, "title": title, "authors": authors.strip(),
        "venue": venue.strip(), "date_text": date, "year": yr.group(0) if yr else "",
        "url": url,
    })

with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader(); w.writerows(rows)
print(len(rows), "entries", dict(Counter(r["section"] for r in rows)))
print("no year:", sum(1 for r in rows if not r["year"]), "| no venue:", sum(1 for r in rows if not r["venue"]))
