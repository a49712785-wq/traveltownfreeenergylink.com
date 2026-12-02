# Travel Town Free Energy Link

Independent fan site publishing verified daily Travel Town free energy links
(Moon Active — Travel Town: Merge Adventure). Seaside Teal & Sand design.

## How it works

- `data/links.json` — the machine's source of truth: live links in `days`
  buckets, single-source items in `holds`, retired links in `expired`.
- `scripts/sweep.py` — fetches the 5 tracker pages (Rewavio, AllLoot,
  GamingRoute, TheTechBasket, RollSpinGifts), corroborates each code on
  **≥2 independent trackers**, checks liveness on the official short-link
  host (`travel-town-app.com` — the api URL always returns 200 even for
  bogus codes, so it proves nothing), then rebuilds + pushes.
- `scripts/build.py` — regenerates `index.html` from the data, replacing
  ONLY the dynamic regions (hero, live badge, link board, trustbar, daily
  log). Static sections (claim steps, energy basics, sources, safety box,
  FAQ, methodology) are never touched.

## Publishing rules (owner-set)

- Official hosts ONLY: `api.traveltowngame.net` + `travel-town-app.com`
  (d10xl.com is NOT auto-official).
- 3-day window from FIRST-SEEN date (links carry no date; dating comes
  from tracker first-seen). Drop date = earliest tracker-assigned date.
- Amounts are "reported" — Moon Active publishes none. Tracker amounts
  are shown only when the trackers agree; conflicts = HOLD.
- Single-source = HOLD. Public tags: "official gift link" only — the
  words "tracker"/"corroborated" NEVER appear publicly.
- NEVER invent links, codes, or amounts. NEVER put sample links on the
  live page.

## Push

`git -c credential.helper=/home/hatch/.github-credential-helper.sh push origin main`

Never persist credential.helper in repo config (the hatch-git wrapper
strips it and breaks pushes).
