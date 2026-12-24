#!/usr/bin/env python3
"""Daily build for traveltownfreeenergylink.com — Seaside Teal & Sand.

Reads data/links.json, regenerates index.html by replacing ONLY the
dynamic regions (title, meta description, hero, intro, live badge,
link board + 7-day archive, trustbar, Daily Energy Log, freshness
stamps). Everything else — CSS, claim steps, why-it-failed, energy
numbers, sources, safety box, FAQ, methodology strip, footer — is
never touched, so the design cannot drift.

Time model (owner, Dec 14 2026): ALL day logic is UTC. Drop dates are
UTC dates. Expiry is drop instant + 72h (owner go, Dec 19 2026;
official help center: "links expire after 3 days"). Drop instant =
official post time, else tracker date 07:00 UTC, else first-seen.
The board groups live links Today / Yesterday / dated days, newest
first; expired links from the last 7 days sit in the archive marked
Expired. Cards carry amount anchor text, drop date, source channel
and expiry time; one board-level "Last checked" line carries the real
sweep time. dateModified = real time of the last new link, never the
build time (no fake freshness).

Run:  python3 scripts/build.py        (from the repo root)
Test: TT_NOW_UTC=2026-12-19T01:00:00Z python3 scripts/build.py
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "links.json"
LOG = ROOT / "data" / "status-log.json"
OUT = ROOT / "index.html"
SITEMAP = ROOT / "sitemap.xml"
UTC = timezone.utc
PKT_LEGACY = timezone(timedelta(hours=5))   # pre-UTC stamps were naive PKT
EXPIRY = timedelta(hours=72)
ARCHIVE_DAYS = 7

REPORT_DIV = ('<div style="text-align:right;margin:-6px 4px 12px;font-size:.75rem">'
              '<a href="/contact/" style="color:var(--mut)">Report broken link</a></div>')

EXTRA_CSS = """
.board-total{font-size:1.05rem;font-weight:700;color:var(--ink)}
.last-checked{font-size:.85rem;color:var(--mut);margin-bottom:2px}
.amounts-note{font-size:.85rem;color:var(--mut)}
.gift.expired{opacity:.62}
.gift.expired .bolt{filter:grayscale(1)}
.exp-tag{font-size:.72rem;font-weight:700;color:var(--red);background:var(--red-bg);border-radius:999px;padding:2px 8px;vertical-align:middle}
"""

REL_TIME_JS = """<script>
(function(){
  function fmt(d){
    var months=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    var h=d.getHours(), m=("0"+d.getMinutes()).slice(-2);
    var ap=h>=12?"PM":"AM"; h=h%12||12;
    return months[d.getMonth()]+" "+d.getDate()+", "+h+":"+m+" "+ap+" your time";
  }
  document.querySelectorAll("time[data-local]").forEach(function(el){
    var d=new Date(el.getAttribute("datetime"));
    if(!isNaN(d)) el.textContent=fmt(d);
  });
})();
</script>"""


def now_utc():
    override = os.environ.get("TT_NOW_UTC")
    if override:
        return datetime.fromisoformat(override.replace("Z", "+00:00")).astimezone(UTC)
    return datetime.now(UTC)


def fmt_long(d):
    return d.strftime("%B %-d, %Y")         # December 2, 2026

def fmt_med(d):
    return d.strftime("%b %-d, %Y")         # Dec 2, 2026

def fmt_short(d):
    return d.strftime("%b %-d")             # Dec 2

def fmt_exp(dt):
    return dt.strftime("%b %-d, %H:%M UTC")

def iso_z(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

def amt(l):
    """Amount as int or None — data stores ints; None means unstated."""
    a = l.get("amount")
    if isinstance(a, int):
        return a
    if a is None:
        return None
    m = re.search(r"\d+", str(a))
    return int(m.group()) if m else None

def parse_dt(s):
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=PKT_LEGACY)
        return dt.astimezone(UTC)
    except (ValueError, TypeError):
        return None

def drop_instant(link):
    """Official post time; else tracker date 07:00Z; else first-seen."""
    if any(str(s).startswith("browser:Official") for s in link.get("sources", [])):
        p = parse_dt(link.get("posted_at", ""))
        if p:
            return p
    fs = parse_dt(link.get("first_seen", ""))
    if link.get("tracker_date"):
        d = datetime.strptime(link["tracker_date"], "%Y-%m-%d").replace(tzinfo=UTC)
        di = d + timedelta(hours=7)
        # A tracker heading can never date a drop after we first saw the
        # link live (Dec 24 rollover: Dec 23 evening link re-dated Dec 24).
        if fs is None or di <= fs:
            return di
    if fs:
        return fs
    d = datetime.strptime(link["drop_date"], "%Y-%m-%d").replace(tzinfo=UTC)
    return d + timedelta(hours=7)

def expires_at(link):
    exp = parse_dt(link.get("expires_at", ""))
    return exp if exp else drop_instant(link) + EXPIRY

def is_live(link, now):
    return now < expires_at(link)

def card(l, now):
    url = l["url"].replace("&", "&amp;")
    a = amt(l)
    if l.get("reward") and l["reward"] != "Free Energy":
        label = l["reward"]
    elif a is not None:
        label = f"{a} Energy"
    else:
        label = "Energy gift"
    drop = fmt_short(datetime.strptime(l["drop_date"], "%Y-%m-%d").date())
    ch = l.get("channel", "Official")
    exp = expires_at(l)
    if is_live(l, now):
        meta = f"{drop} · {ch} · Expires {fmt_exp(exp)}"
        cls, tag = "gift", ""
    else:
        meta = f"{drop} · {ch} · Expired {fmt_exp(exp)}"
        cls, tag = "gift expired", ' <span class="exp-tag">Expired</span>'
    return (f'<a class="{cls}" href="{url}" rel="nofollow noopener">\n'
            f'  <div class="top">\n'
            f'    <span class="bolt">⚡</span>\n'
            f'    <div><div class="amt">{label}{tag}</div></div>\n'
            f'    <span class="collect">Claim →</span>\n'
            f'  </div>\n'
            f'  <div class="meta"><span>{meta}</span></div>\n'
            f'</a>')


def build():
    data = json.loads(DATA.read_text())
    now = now_utc()
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")
    window_start = today - timedelta(days=ARCHIVE_DAYS - 1)

    all_links = [l for d in data.get("days", []) for l in d.get("links", [])]
    window = [l for l in all_links
              if window_start <= datetime.strptime(l["drop_date"], "%Y-%m-%d").date() <= today]
    live = sorted((l for l in window if is_live(l, now)),
                  key=lambda l: (l["drop_date"], iso_z(expires_at(l))), reverse=True)
    archive = sorted((l for l in window if not is_live(l, now)),
                     key=lambda l: (l["drop_date"], iso_z(expires_at(l))), reverse=True)
    n_live = len(live)
    total = sum(amt(l) or 0 for l in live)
    batch_date = max((l["drop_date"] for l in live), default=None)
    batch = [l for l in live if l.get("drop_date") == batch_date] if batch_date else []
    batch_energy = sum(amt(l) or 0 for l in batch)
    batch_is_today = batch_date == today_str
    updated = parse_dt(data.get("updated", ""))
    date_modified = max((drop_instant(l) for l in live), default=None) or \
        max((drop_instant(l) for l in window), default=None) or updated or now

    # ---- status log: real drop days only, last 7 days ----
    by_day = {}
    for l in window:
        by_day.setdefault(l["drop_date"], []).append(l)
    entries = []
    for dstr in sorted(by_day, reverse=True)[:7]:
        links = by_day[dstr]
        known = [amt(l) for l in links if amt(l) is not None]
        entries.append({
            "date": dstr,
            "new": len(links),
            "energy": sum(known),
            "amounts": known,
            "unknown": len(links) - len(known),
        })
    LOG.write_text(json.dumps({"entries": entries}, indent=2) + "\n")

    # ---- hero ----
    if n_live == 0:
        sub = "No live links right now. Check back after the next official drop."
        hero_date = today
    elif batch_is_today:
        s = "s" if len(batch) != 1 else ""
        sub = (f"{len(batch)} new link{s} today ({batch_energy} energy). "
               f"{n_live} links live ({total} energy).")
        hero_date = today
    else:
        sub = (f"{n_live} links live ({total} energy). Latest drops "
               f"{fmt_short(datetime.strptime(batch_date, '%Y-%m-%d').date())} ({batch_energy} energy).")
        hero_date = datetime.strptime(batch_date, "%Y-%m-%d").date()
    hero = (f'<div class="hero">\n'
            f'<h1>Travel Town Free Energy Today</h1>\n'
            f'<p class="hero-date">📅 {fmt_long(hero_date)}</p>\n'
            f'<p class="bigtotal-line">⚡ <b>{total}</b> ENERGY STILL LIVE</p>\n'
            f'<p class="bigtotal-sub">{sub}</p>\n'
            f'</div>')

    # ---- intro (3 lines: new today, total live, claim step) ----
    if batch_is_today:
        intro_counts = f"{len(batch)} new links today ({batch_energy} energy), {n_live} links live ({total} energy) in total."
    elif n_live:
        intro_counts = (f"{n_live} links live ({total} energy). Latest drops "
                        f"{fmt_short(datetime.strptime(batch_date, '%Y-%m-%d').date())} ({batch_energy} energy).")
    else:
        intro_counts = "No live links right now."
    intro = (f'<div class="intro">\n<p>{intro_counts} Every link comes from '
             f"Travel Town's official channels and is checked on the official reward host "
             f"before listing. Tap a link on the phone where you play to claim.</p>\n</div>")

    # ---- board ----
    def day_groups(links):
        g = {}
        for l in links:
            g.setdefault(l["drop_date"], []).append(l)
        return [(d, g[d]) for d in sorted(g, reverse=True)]

    parts = []
    parts.append(f'<p class="board-total">⚡ {total} energy live right now</p>')
    if updated:
        parts.append(f'<p class="last-checked">Last checked: {updated.strftime("%b %-d, %Y, %H:%M UTC")}</p>')
    parts.append('<p class="amounts-note">Amounts come from the official post or the reward popup.</p>')
    if n_live > 0:
        yday = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        for dstr, ls in day_groups(live):
            if dstr == today_str:
                head = f"🆕 Today ({fmt_short(today)})"
            elif dstr == yday:
                head = f"Yesterday ({fmt_short(datetime.strptime(dstr, '%Y-%m-%d').date())})"
            else:
                head = fmt_short(datetime.strptime(dstr, "%Y-%m-%d").date())
            parts.append(f'<h3 class="subhead">{head}</h3>')
            parts.extend(card(l, now) for l in ls)
    else:
        parts.append('<div class="empty">Today’s links are being checked right now.<br>'
                     'New verified links appear here as soon as they drop. Check back soon.</div>')
    parts.append('<h3 class="subhead">Link archive: last 7 days</h3>')
    parts.append('<p class="slim-note">Expired links from the last 7 days, kept for reference. '
                 'They no longer pay out. Live links are in the board above.</p>')
    if archive:
        for dstr, ls in day_groups(archive):
            parts.append(f'<h3 class="subhead">{fmt_short(datetime.strptime(dstr, "%Y-%m-%d").date())}</h3>')
            parts.extend(card(l, now) for l in ls)
    else:
        parts.append('<p class="slim-note">No expired links in the last 7 days.</p>')
    board = '<div class="links">\n' + "\n".join(parts) + "\n" + REPORT_DIV + "\n</div>"

    trustbar = (f'<div class="trust-after">\n'
                f'<div class="trustbar">✓ <b>{n_live}</b> links live &nbsp;·&nbsp; '
                f'<b>{len(archive)}</b> links in the 7-day archive<br>'
                f'<span style="font-size:.78rem">🔖 Bookmark this page. New links are added '
                f'through the day as they are verified.</span></div>\n'
                f'<p class="method">Every link on this board was checked on Moon Active\'s '
                f'official reward host before publishing. <a href="/methodology/">How we verify →</a></p>\n'
                f'<p class="method">Official Moon Active links only. No login, no signup, no codes '
                f'to type.</p>\n'
                f'</div>')

    log_lines = ""
    for e in entries:
        ds = fmt_short(datetime.strptime(e["date"], "%Y-%m-%d").date())
        items = [str(a) for a in e["amounts"]]
        if e["unknown"]:
            items.append(f"{e['unknown']} amount not stated" if e["unknown"] == 1
                         else f"{e['unknown']} amounts not stated")
        tail = f": {e['energy']} energy ({', '.join(items)})" if items else ""
        log_lines += f'<div class="logline"><b>{ds}:</b> {e["new"]} links{tail}</div>\n'
    if not log_lines:
        log_lines = (f'<div class="logline"><b>{fmt_short(today)}:</b> Site launched. Link '
                     f'board opens empty; first sweep runs at the live step.</div>\n')

    # ---- replace regions in the live file (assert each anchor once) ----
    html = OUT.read_text()

    def sub_once(pat, repl, name):
        nonlocal html
        n = len(re.findall(pat, html, flags=re.S))
        assert n == 1, f"{name}: anchor found {n}x (expected 1)"
        html = re.sub(pat, repl if callable(repl) else (lambda m: repl), html, count=1, flags=re.S)

    # 1. title (3x) — dated pattern, no counts
    title = f"Travel Town Free Energy Links Today ({hero_date.strftime('%b %-d')}): New Gifts"
    tpat = r"Travel Town Free Energy Links (?:\| [A-Za-z]+ \d{4}|Today \([A-Za-z]+ \d{1,2}\): New Gifts)"
    n = len(re.findall(tpat, html))
    assert n == 3, f"title anchor found {n}x (expected 3)"
    html = re.sub(tpat, title, html)
    # 2. meta description (3x) — official channels, updated through the day
    meta = ("Today's Travel Town free energy links from the game's official channels, "
            "updated through the day. Tap a link on the phone where you play to claim. "
            "Official links only.")
    mpat = r"(?:Claim today's Travel Town free energy links|Today's Travel Town free energy links from the game's official channels)[^\"]*"
    m = len(re.findall(mpat, html))
    assert m == 3, f"meta anchor found {m}x (expected 3)"
    html = re.sub(mpat, meta, html)
    # 3. hero block
    sub_once(r'<!-- @HERO-START -->.*?<!-- @HERO-END -->',
             f'<!-- @HERO-START -->\n{hero}\n<!-- @HERO-END -->', "hero")
    # 4. intro
    sub_once(r'<div class="intro">.*?</div>', intro, "intro")
    # 5. live badge
    sub_once(r'<span class="live">\d+ LIVE</span>',
             f'<span class="live">{n_live} LIVE</span>', "live badge")
    # 6. board
    sub_once(r'<!-- @BOARD-START -->.*?<!-- @BOARD-END -->',
             f'<!-- @BOARD-START -->\n{board}\n<!-- @BOARD-END -->', "board")
    # 7. trustbar
    sub_once(r'<!-- @TRUST-START -->.*?<!-- @TRUST-END -->',
             f'<!-- @TRUST-START -->\n{trustbar}\n<!-- @TRUST-END -->', "trustbar")
    # 8. daily energy log lines
    sub_once(r'(<h2>📅 Daily Energy Log</h2>\n).*?(\n</div>\n<!-- @LOG-END -->)',
             lambda m: m.group(1) + log_lines.rstrip("\n") + m.group(2), "log")
    # 9. freshness stamps = real last-new-link time
    sub_once(r'<meta property="og:updated_time" content="[^"]*">',
             f'<meta property="og:updated_time" content="{iso_z(date_modified)}">',
             "og:updated_time")
    sub_once(r'"dateModified":"[^"]*"',
             f'"dateModified":"{iso_z(date_modified)}"', "dateModified")
    # 10. board CSS (once)
    if ".board-total{" not in html:
        html = html.replace("</style>", EXTRA_CSS + "</style>", 1)
    # 11. local-time rewrite script (once, before </body>)
    if "time[data-local]" not in html:
        html = html.replace("</body>", REL_TIME_JS + "\n</body>", 1)

    OUT.write_text(html)

    # ---- sitemap: homepage lastmod = dateModified date; subpages from git log ----
    sm = SITEMAP.read_text()
    home = r"(<loc>https://traveltownfreeenergylink\.com/</loc>)(?:<lastmod>[^<]*</lastmod>)?"
    assert len(re.findall(home, sm)) == 1, "sitemap homepage anchor"
    sm = re.sub(home, rf"\1<lastmod>{date_modified.strftime('%Y-%m-%d')}</lastmod>", sm)
    for loc in re.findall(r"<loc>https://traveltownfreeenergylink\.com/([^<]+)</loc>", sm):
        if not loc:
            continue
        rel = loc + "index.html"
        try:
            d = subprocess.run(["git", "log", "-1", "--format=%cs", "--", rel],
                               cwd=ROOT, capture_output=True, text=True, timeout=15).stdout.strip()
        except Exception:
            d = ""
        if re.match(r"\d{4}-\d{2}-\d{2}$", d or ""):
            pat = rf"(<loc>https://traveltownfreeenergylink\.com/{re.escape(loc)}</loc>)(?:<lastmod>[^<]*</lastmod>)?"
            sm = re.sub(pat, rf"\1<lastmod>{d}</lastmod>", sm)
    SITEMAP.write_text(sm)

    print(f"built {OUT} ({len(html)} bytes, {n_live} live links, {total} energy, "
          f"archive {len(archive)}, batch {batch_date} ({len(batch)} links), "
          f"dateModified {iso_z(date_modified)}, today {today_str})")
    return {"live": n_live, "total": total, "batch": batch_date}


if __name__ == "__main__":
    try:
        build()
    except AssertionError as e:
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
