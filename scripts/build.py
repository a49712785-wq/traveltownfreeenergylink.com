#!/usr/bin/env python3
"""Daily build for traveltownfreeenergylink.com — Seaside Teal & Sand.

Reads data/links.json, regenerates index.html by replacing ONLY the
dynamic regions (title month, meta description, hero, live badge, link
board, trustbar, Daily Energy Log, freshness stamps). Everything else —
CSS, claim steps, why-it-failed, energy numbers, sources, safety box,
FAQ, methodology strip, footer — is never touched, so the design cannot
drift.

Time model (owner, Dec 14 2026): ALL day logic is UTC. The audience is
Tier-1 (US/UK/EU), so the page never shows PKT. Drop dates are UTC
dates; the hero date follows the newest drop batch ("Fresh energy
links" once the new UTC day's first link lands, "Latest energy drops"
until then, never an empty today-block). Checked/updated stamps render
as <time datetime="...Z"> with UTC text for Google/no-JS, rewritten to
the visitor's local time by a small script. Reports to the owner stay
in PKT clock terms (sweep log is dual-stamped).

Expiry: a link is live while UTC today <= drop_date + 3 days; the
window ends 23:59 UTC on the expiry day. The build does NOT move
checked_at — only the sweep updates it when it actually re-checks
liveness, so a plain rebuild of unchanged data is byte-identical.

Run:  python3 scripts/build.py        (from the repo root)
Test: TT_NOW_UTC=2026-12-15T01:00:00Z python3 scripts/build.py
"""
import json
import math
import os
import re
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
EXPIRY_DAYS = 3

REPORT_DIV = ('<div style="text-align:right;margin:-6px 4px 12px;font-size:.75rem">'
              '<a href="/contact/" style="color:var(--mut)">Report broken link</a></div>')

STILL_INTRO = ('<p style="font-size:.93rem;color:var(--mut)">These links dropped in the last few '
               'days and are still inside their roughly 3-day window. Start with the newest. An '
               'unclaimed link can still pay out even if it looks old, as long as it is inside the '
               'window. We prune this list on day four.</p>')

STILL_NOTE = ('<p style="font-size:.93rem;color:var(--mut)">If a link here does nothing, the most '
              'likely reason is that you already claimed it. Each link works once per account. '
              'The other reasons are in the "why didn\'t it work" box below.</p>')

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
    return d.strftime("%B %d, %Y")          # December 02, 2026

def fmt_med(d):
    return d.strftime("%b %-d, %Y")         # Dec 2, 2026

def fmt_short(d):
    return d.strftime("%b %-d")             # Dec 2

def iso_z(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

def time_tag(dt):
    """<time> with UTC text; JS rewrites to visitor-local."""
    txt = dt.astimezone(UTC).strftime("%b %-d, %Y, %I:%M %p UTC")
    return f'<time datetime="{iso_z(dt)}" data-local>{txt}</time>'

def amt(l):
    """Amount as int or None — data stores ints; None means no reported amount."""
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

def expiry_date(drop_date):
    return datetime.strptime(drop_date, "%Y-%m-%d").date() + timedelta(days=EXPIRY_DAYS)

def is_live(link, today):
    try:
        return today <= expiry_date(link.get("drop_date", ""))
    except ValueError:
        return False

def hours_ago(checked, now):
    if not checked:
        return None
    h = int((now - checked).total_seconds() // 3600)
    if h <= 0:
        return "just now"
    return f"{h}h ago"

def hours_left(drop_date, now):
    """Hours until the end of the expiry day (drop + 3 days, 23:59 UTC)."""
    end = datetime.combine(expiry_date(drop_date), datetime.max.time()).replace(tzinfo=UTC)
    h = math.ceil((end - now).total_seconds() / 3600)
    return max(h, 0)

def card(l, now):
    drop = datetime.strptime(l["drop_date"], "%Y-%m-%d").date()
    checked = parse_dt(l.get("checked_at", ""))
    ago = hours_ago(checked, now)
    checked_pill = (f'<span class="pill ok">\u2713 checked {ago}</span>' if ago
                    else '<span class="pill ok">\u2713 checked</span>')
    url = l["url"].replace("&", "&amp;")
    reward = l.get("reward") or "Free Energy"
    a = amt(l)
    if a is not None:
        amt_html = f'{a} Energy <span>(reported)</span>'
    else:
        amt_html = 'Energy link <span>(amount not stated)</span>'
    hl = hours_left(l["drop_date"], now)
    exp_pill = (f'<span class="pill exp2">\u23f3 expires in ~{hl}h</span>' if hl > 0
                else '<span class="pill exp2">\u23f3 expires today</span>')
    return (f'<a class="gift" href="{url}" rel="nofollow noopener">\n'
            f'  <div class="top">\n'
            f'    <span class="bolt">\u26a1</span>\n'
            f'    <div><div class="reward">{reward}</div>\n'
            f'    <div class="amt">{amt_html}</div></div>\n'
            f'    <span class="collect">Claim \u2192</span>\n'
            f'  </div>\n'
            f'  <div class="meta">\n'
            f'    <span class="pill date">\U0001f4c5 {fmt_med(drop)}</span>\n'
            f'    {checked_pill}\n'
            f'    <span class="pill">via {l.get("channel", "Official")}</span>\n'
            f'    <span class="pill">src: official gift link</span>\n'
            f'    {exp_pill}\n'
            f'  </div>\n'
            f'</a>')


def build():
    data = json.loads(DATA.read_text())
    now = now_utc()
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")

    all_links = [l for d in data.get("days", []) for l in d.get("links", [])]
    live = sorted((l for l in all_links if is_live(l, today)),
                  key=lambda l: l.get("drop_date", ""), reverse=True)
    n_live = len(live)
    total = sum(amt(l) or 0 for l in live)
    batch_date = max((l["drop_date"] for l in live), default=None)
    batch = [l for l in live if l.get("drop_date") == batch_date] if batch_date else []
    batch_energy = sum(amt(l) or 0 for l in batch)
    batch_is_today = batch_date == today_str

    # ---- status log: real drop days only, derived from the buckets ----
    by_day = {}
    for l in all_links:
        by_day.setdefault(l["drop_date"], []).append(l)
    entries = []
    for dstr in sorted(by_day, reverse=True)[:30]:
        links = by_day[dstr]
        entries.append({
            "date": dstr,
            "new": len(links),
            "energy": sum(amt(l) or 0 for l in links),
            "amounts": [amt(l) for l in links if amt(l) is not None],
        })
    LOG.write_text(json.dumps({"entries": entries}, indent=2) + "\n")

    # ---- hero ----
    if n_live == 0:
        sub = "No live links right now. Check back after the next official drop."
        hero_date = today
    elif batch_is_today:
        s = "s" if len(batch) != 1 else ""
        b_energy = f" ({batch_energy} energy, reported)" if batch_energy else ""
        sub = (f"{len(batch)} new link{s} today{b_energy}. "
               f"{n_live} verified links live ({total} energy, reported).")
        hero_date = today
    else:
        b_energy = f" ({batch_energy} energy, reported)" if batch_energy else ""
        sub = (f"{n_live} verified links live ({total} energy, reported). Latest drops "
               f"{fmt_short(datetime.strptime(batch_date, '%Y-%m-%d').date())}{b_energy}.")
        hero_date = datetime.strptime(batch_date, "%Y-%m-%d").date()

    updated = parse_dt(data.get("updated", ""))
    upd_html = time_tag(updated) if updated else "not checked yet"
    hero = (f'<div class="hero">\n'
            f'<h1>Travel Town Free Energy Today</h1>\n'
            f'<p class="hero-date">\U0001f4c5 {fmt_long(hero_date)}</p>\n'
            f'<p class="bigtotal-line">\u26a1 <b>{total}</b> ENERGY STILL LIVE</p>\n'
            f'<p class="bigtotal-sub">{sub}</p>\n'
            f'<p class="hero-checked">Last checked {upd_html} \u00b7 checked around the clock</p>\n'
            f'</div>')

    # ---- board ----
    groups = {}
    for l in live:
        groups.setdefault(l["drop_date"], []).append(l)
    inner = ""
    if n_live > 0:
        inner += (f'<p style="font-size:1.05rem;font-weight:700;color:var(--ink)">'
                  f'\u26a1 {total} energy live right now (reported)</p>\n')
        if batch_is_today:
            inner += (f'<h3 class="subhead">\U0001f195 Fresh energy links: '
                      f'{fmt_short(today)}</h3>\n')
        else:
            inner += (f'<h3 class="subhead">Latest energy drops '
                      f'({fmt_short(datetime.strptime(batch_date, "%Y-%m-%d").date())})</h3>\n')
        inner += "\n".join(card(l, now) for l in groups[batch_date]) + "\n"
        older = [d for d in sorted(groups, reverse=True) if d != batch_date]
        inner += '<h3 class="subhead">Still active from earlier drops</h3>\n'
        if older:
            inner += STILL_INTRO + "\n"
            for dstr in older:
                inner += "\n".join(card(l, now) for l in groups[dstr]) + "\n"
            inner += STILL_NOTE + "\n"
        else:
            inner += '<p class="slim-note">No earlier links still active right now.</p>\n'
    else:
        inner += ('<div class="empty">Today\u2019s links are being checked right now.<br>'
                  'New verified links appear here as soon as they drop. Check back soon.</div>\n')
    board = '<div class="links">\n' + inner.rstrip("\n") + "\n" + REPORT_DIV + "\n</div>"

    trustbar = (f'<div class="trust-after">\n'
                f'<div class="trustbar">\u2713 Updated <b>{upd_html}</b> &nbsp;\u00b7&nbsp; <b>{n_live}</b> '
                f'links checked &nbsp;\u00b7&nbsp; <b>{n_live}</b> live<br>'
                f'<span style="font-size:.78rem">\U0001f516 Bookmark this page. New verified '
                f'links land here the moment they drop.</span></div>\n'
                f'<p class="method">Every link below was checked on Moon Active\'s official reward '
                f'host before publishing. <a href="/methodology/">How we verify \u2192</a></p>\n'
                f'<p class="method">Official Moon Active links only. No login, no signup, no codes '
                f'to type.</p>\n'
                f'</div>')

    log_lines = ""
    for e in entries[:7]:
        ds = fmt_short(datetime.strptime(e["date"], "%Y-%m-%d").date())
        amts = ", ".join(str(a) for a in e.get("amounts", []))
        tail = f": {e['energy']} energy ({amts})" if amts else ""
        log_lines += (f'<div class="logline"><b>{ds}:</b> {e["new"]} new link'
                      f'{"s" if e["new"] != 1 else ""}{tail}</div>\n')
    if not log_lines:
        log_lines = (f'<div class="logline"><b>{fmt_short(today)}:</b> Site launched. Link '
                     f'board opens empty; first sweep runs at the live step.</div>\n')

    # ---- replace regions in the live file (assert each anchor once) ----
    html = OUT.read_text()

    def sub_once(pat, repl, name):
        nonlocal html
        n = len(re.findall(pat, html, flags=re.S))
        assert n == 1, f"{name}: anchor found {n}x (expected 1)"
        html = re.sub(pat, repl, html, count=1, flags=re.S)

    # 1. title month (3x: <title>, og:title, twitter:title) — batch month
    n = len(re.findall(r"Travel Town Free Energy Links \| [A-Za-z]+ \d{4}", html))
    assert n == 3, f"title anchor found {n}x (expected 3)"
    html = re.sub(r"Travel Town Free Energy Links \| [A-Za-z]+ \d{4}",
                  f"Travel Town Free Energy Links | {hero_date.strftime('%B %Y')}", html)
    # 2. meta description (3x, same text) — no counts, no clock times
    meta = ("Claim today's Travel Town free energy links. Only official Moon Active "
            "links, checked around the clock. Tap Claim on your phone, no login needed.")
    m = len(re.findall(r"Claim today's Travel Town free energy links[^\"]*", html))
    assert m == 3, f"meta anchor found {m}x (expected 3)"
    html = re.sub(r"Claim today's Travel Town free energy links[^\"]*", meta, html)
    # 3. hero block
    sub_once(r'<!-- @HERO-START -->.*?<!-- @HERO-END -->',
             f'<!-- @HERO-START -->\n{hero}\n<!-- @HERO-END -->', "hero")
    # 4. live badge
    sub_once(r'<span class="live">\d+ LIVE</span>',
             f'<span class="live">{n_live} LIVE</span>', "live badge")
    # 5. board
    sub_once(r'<!-- @BOARD-START -->.*?<!-- @BOARD-END -->',
             f'<!-- @BOARD-START -->\n{board}\n<!-- @BOARD-END -->', "board")
    # 6. trustbar
    sub_once(r'<!-- @TRUST-START -->.*?<!-- @TRUST-END -->',
             f'<!-- @TRUST-START -->\n{trustbar}\n<!-- @TRUST-END -->', "trustbar")
    # 7. daily energy log lines
    sub_once(r'(<h2>📅 Daily Energy Log</h2>\n).*?(\n</div>\n<!-- @LOG-END -->)',
             lambda m: m.group(1) + log_lines.rstrip("\n") + m.group(2), "log")
    # 8. freshness stamps: og:updated_time + WebPage dateModified
    if updated:
        sub_once(r'<meta property="og:updated_time" content="[^"]*">',
                 f'<meta property="og:updated_time" content="{iso_z(updated)}">',
                 "og:updated_time")
        sub_once(r'"dateModified":"[^"]*"',
                 f'"dateModified":"{iso_z(updated)}"', "dateModified")
    # 9. local-time rewrite script (once, before </body>)
    if "data-local" not in html.split("</body>")[0].split("querySelectorAll")[-1]:
        pass
    if "time[data-local]" not in html:
        html = html.replace("</body>", REL_TIME_JS + "\n</body>", 1)

    OUT.write_text(html)

    # ---- sitemap: homepage lastmod follows the build (UTC date) ----
    sm = SITEMAP.read_text()
    home = r"(<loc>https://traveltownfreeenergylink\.com/</loc>)(?:<lastmod>[^<]*</lastmod>)?"
    assert len(re.findall(home, sm)) == 1, "sitemap homepage anchor"
    sm = re.sub(home, rf"\1<lastmod>{today_str}</lastmod>", sm)
    SITEMAP.write_text(sm)

    print(f"built {OUT} ({len(html)} bytes, {n_live} live links, {total} energy, "
          f"batch {batch_date} ({len(batch)} links), today {today_str})")
    return {"live": n_live, "total": total, "batch": batch_date}


if __name__ == "__main__":
    try:
        build()
    except AssertionError as e:
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
