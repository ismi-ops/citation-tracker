# Cell Science citation tracker

Internal dashboard showing when and by whom Allen Institute for Cell Science publications are cited.
Data comes from [OpenAlex](https://openalex.org). The publication list is read from the public
[Cell Explorer publications page](https://www.allencell.org/publications.html). Refreshed weekly.

## How it works
`scripts/refresh.sh` runs these steps (also run weekly by `.github/workflows/refresh.yml`):

1. `parse_publications.py` reads the website's publication list.
2. `match_dois.py` finds each paper's DOI / OpenAlex record (title match, flags weak matches).
3. `build_watchlist.py` keeps matched articles and protocols (preprints are left out).
4. `pull_citations.py` pulls every paper citing each publication, with its institutions, and records the date it first appeared.
5. `geocode_institutions.py` looks up each citing institution's country, type and city-level location (OpenAlex; only new institutions are looked up).
6. `build_site.py` writes `index.html` with the data **encrypted** (AES-256-GCM). Without the password the page and site files contain no readable data.

## What the dashboard shows
Four tabs: **Papers** (citing papers by year, top institutions, per-publication view), **Cell lines** (papers naming an AICS line),
**Institutions** (every citing institution, by country and type) and **Map** (where we are cited, colored by institution type).
Every section can be collapsed, and filters are shared across tabs (shown as chips under the tabs).

## One-time setup (repo admin)
1. **Settings → Secrets and variables → Actions → New repository secret:** name `SITE_PASSWORD`, value = the password the team will use (8+ characters). Never commit it.
2. **Settings → Pages → Source: GitHub Actions.** (Pages from a private repo needs a GitHub plan that supports it.)
3. **Actions → Refresh dashboard → Run workflow** to publish the first version.

## Fixing the publication list by hand
Edit `data/overrides.csv` (`url,action,doi,note`):
- `exclude` drops an entry (e.g. a news item with no DOI).
- `doi` forces a DOI when the automatic match is wrong or missing.

The refresh prints any entry that could not be matched.

## Local build
```bash
pip install -r requirements.txt
SITE_PASSWORD='choose-a-password' ./scripts/refresh.sh   # writes site-out/index.html
```

## Cell line search and the map outline
- `scripts/find_cell_line_mentions.py` searches Europe PMC full text for each AICS ID. It is slow (about 40 minutes) and Europe PMC is sometimes unreliable,
  so it is run by hand, not weekly; the weekly build reuses `data/cell_line_mentions.csv`.
  `RETRY_UNVERIFIED=1` re-reads papers whose full text failed to load.
- `site/world.path.txt` is the land outline for the map. Regenerate with `scripts/make_world_path.py` from a `world-atlas` `land-110m.json` file.

## Not yet built
Cell line mentions (`data/cell_lines.csv` holds the 55 AICS lines to search for; Europe PMC full-text search is planned).
