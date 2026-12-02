#!/usr/bin/env python3
"""Daily build for traveltownfreeenergylink.com — Seaside Teal & Sand.

Reads data/links.json + data/status-log.json, regenerates index.html by
replacing ONLY the dynamic regions (title month, meta description, hero,
live badge, link board, trustbar, Daily Energy Log). Everything else —
CSS, claim steps, why-it-failed, energy numbers, sources, safety box,
FAQ, methodology strip, footer — is never touched, so the design cannot
drift.

Run:  python3 scripts/build.py        (from the repo root)
Design contract (owner pick, Dec 2 2026 — Option 1 Seaside Teal):
  - COMPACT HERO: short H1 + date pill + total on ONE line;
    last-checked line visible in the hero.
  - "Today's drops" empty = one slim seafoam line, never a big box.
  - Cards: teal bolt disc + coral Claim pill, amount (reported) + date
    + "checked Xh ago" + channel + "src: official gift link" +
    "expires in ~Xh" pill.
  - Public copy NEVER says "tracker"/"corroborated".

Expiry: a link is live while today <= drop_date + 3 days. The build does
NOT move checked_at — only the sweep updates it when it actually
re-checks liveness, so a plain rebuild of unchanged data is
byte-identical.
"""
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "links.json"
LOG = ROOT / "data" / "status-log.json"
OUT = ROOT / "index.html"
PKT = timezone(timedelta(hours=5))
EXPIRY_DAYS = 3

REPORT_DIV = ('<div style="text-align:right;margin:-6px 4px 12px;font-size:.75rem">'
              '<a href="/contact/" style="color:var(--mut)">Report broken link</a></div>')

AMOUNT_NOTE = ('<p class="amount-note">One honest note about the amounts: Moon Active does not '
               'publish how much energy each link gives. The numbers on these cards — 10, 15, 20, '
               'or 25, usually 20 — are reported amounts from the independent sources that list the links, '
               'and sources sometimes disagree. We show them to help you pick which link to tap '
               'first, not because the game states them.</p>')

STILL_INTRO = ('<p style="font-size:.93rem;color:var(--mut)">These links dropped in the last two '
               'days and are still inside their roughly 3-day window. Start with the newest — an '
               'unclaimed link can still pay out even if it looks old, as long as it is inside the '
               'window. We prune this list on day four.</p>')

STILL_NOTE = ('<p style="font-size:.93rem;color:var(--mut)">If a link here does nothing, the most '
              'likely reason is that you already claimed it — each link works once per account. '
              'The other reasons are in the "why didn\'t it work" box below.</p>')


def fmt_long(d):
    return d.strftime("%B %d, %Y")          # December 02, 2026

def fmt_med(d):
    return d.strftime("%b %-d, %Y")         # Dec 2, 2026

def fmt_short(d):
    return d.strftime("%b %-d")             # Dec 2

def fmt_time(dt):
    return dt.strftime("%I:%M %p PKT")      # 01:53 PM PKT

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
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=PKT) if dt.tzinfo is None else dt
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
    """Hours until the end of the expiry day (drop + 3 days, 23:59 PKT)."""
    end = datetime.combine(expiry_date(drop_date), datetime.max.time()).replace(tzinfo=PKT)
    h = math.ceil((end - now).total_seconds() / 3600)
    return max(h, 0)

def card(l, today, now):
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
        amt_html = f'{reward}'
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
    slog = json.loads(LOG.read_text())
    now = datetime.now(PKT)
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")

    all_links = [l for d in data.get("days", []) for l in d.get("links", [])]
    live = sorted((l for l in all_links if is_live(l, today)),
                  key=lambda l: l.get("drop_date", ""), reverse=True)
    n_live = len(live)
    total = sum(amt(l) or 0 for l in live)
    today_links = [l for l in live if l.get("drop_date") == today_str]
    today_energy = sum(amt(l) or 0 for l in today_links)
    last_drop = max((l["drop_date"] for l in live), default=None)

    # ---- status log: upsert today (update in place to keep key order) ----
    entries = {e["date"]: e for e in slog.get("entries", []) if e.get("date")}
    today_entry = entries.get(today_str, {"date": today_str})
    today_entry.update({
        "new": len(today_links),
        "live": n_live,
        "energy": total,
        "amounts": [amt(l) for l in today_links if amt(l) is not None],
        "last_drop": last_drop,
    })
    entries[today_str] = today_entry
    ordered = [entries[k] for k in sorted(entries, reverse=True)][:30]
    LOG.write_text(json.dumps({"entries": ordered}, indent=2) + "\n")

    # ---- hero ----
    if n_live == 0:
        sub = "No live links right now \u2014 check back after the next official drop."
    elif today_links:
        s = "s" if len(today_links) != 1 else ""
        sub = (f"{len(today_links)} new link{s} today ({today_energy} energy) "
               f"\u2014 {n_live} verified links live")
    else:
        sub = (f"{n_live} verified links from {fmt_short(datetime.strptime(last_drop, '%Y-%m-%d').date())} "
               f"\u2014 no new drops yet today")

    updated = parse_dt(data.get("updated", ""))
    upd_str = (f"{fmt_long(updated.date())} at {fmt_time(updated)}"
               if updated else "not checked yet")
    hero = (f'<div class="hero">\n'
            f'<h1>Travel Town Free Energy Today</h1>\n'
            f'<p class="hero-date">\U0001f4c5 {fmt_long(today)}</p>\n'
            f'<p class="bigtotal-line">\u26a1 <b>{total}</b> ENERGY STILL LIVE</p>\n'
            f'<p class="bigtotal-sub">{sub}</p>\n'
            f'<p class="hero-checked">Last checked {upd_str} \u00b7 checked 7\u00d7 a day</p>\n'
            f'</div>')

    # ---- board ----
    groups = {}
    for l in live:
        groups.setdefault(l["drop_date"], []).append(l)
    inner = ""
    if n_live > 0:
        inner += (f'<p style="font-size:1.05rem;font-weight:700;color:var(--ink)">'
                  f'\u26a1 {total} energy live today (reported)</p>\n')
    inner += '<h3 class="subhead">\U0001f195 Today\'s drops</h3>\n'
    if today_str in groups:
        inner += "\n".join(card(l, today, now) for l in groups[today_str]) + "\n"
        inner += AMOUNT_NOTE + "\n"
    else:
        inner += (f'<p class="slim-note">No new drops yet today ({fmt_short(today)}) '
                  f'\u2014 new links land here the moment they drop.</p>\n')
    older = [d for d in sorted(groups, reverse=True) if d != today_str]
    inner += '<h3 class="subhead">Still live from the last two days</h3>\n'
    if older:
        inner += STILL_INTRO + "\n"
        for dstr in older:
            inner += "\n".join(card(l, today, now) for l in groups[dstr]) + "\n"
        inner += STILL_NOTE + "\n"
    else:
        if n_live == 0:
            inner += ('<div class="empty">Today\u2019s links are being checked right now.<br>'
                      'New verified links appear here as soon as they drop. Check back soon.</div>\n')
        else:
            inner += '<p class="slim-note">No still-active links right now.</p>\n'
    board = '<div class="links">\n' + inner.rstrip("\n") + "\n" + REPORT_DIV + "\n</div>"

    trustbar = (f'<div class="trust-after">\n'
                f'<div class="trustbar">\u2713 Updated <b>{upd_str}</b> &nbsp;\u00b7&nbsp; <b>{n_live}</b> '
                f'links checked &nbsp;\u00b7&nbsp; <b>{n_live}</b> live<br>'
                f'<span style="font-size:.78rem">\U0001f516 Bookmark this page \u2014 new verified '
                f'links land here the moment they drop.</span></div>\n'
                f'<p class="method">Every link below was checked on Moon Active\'s official reward '
                f'host before publishing. <a href="/methodology/">How we verify \u2192</a></p>\n'
                f'<p class="method">Official Moon Active links only. No login, no signup, no codes '
                f'to type.</p>\n'
                f'</div>')

    log_lines = ""
    for e in ordered[:7]:
        ds = fmt_short(datetime.strptime(e["date"], "%Y-%m-%d").date())
        if e.get("new"):
            amts = ", ".join(str(a) for a in e.get("amounts", []))
            tail = f" \u2014 {e.get('energy', 0)} energy ({amts})" if amts else \
                f" \u2014 {e.get('energy', 0)} energy"
            log_lines += (f'<div class="logline"><b>{ds}:</b> {e["new"]} new link'
                          f'{"s" if e["new"] != 1 else ""}{tail}</div>\n')
        else:
            if e.get("live"):
                ld = e.get("last_drop")
                ld_s = fmt_short(datetime.strptime(ld, "%Y-%m-%d").date()) if ld else ""
                log_lines += (f'<div class="logline"><b>{ds}:</b> No new drops yet \u2014 '
                              f'{e["live"]} links from {ld_s} still live, re-verified '
                              f'\u2713 ({e.get("energy", 0)} energy)</div>\n')
            else:
                log_lines += (f'<div class="logline"><b>{ds}:</b> No new drops yet \u2014 '
                              f'no live links right now.</div>\n')
    if not log_lines:
        log_lines = (f'<div class="logline"><b>{fmt_short(today)}:</b> Site launched \u2014 link '
                     f'board opens empty; first sweep runs at the live step.</div>\n')

    # ---- replace regions in the live file (assert each anchor once) ----
    html = OUT.read_text()

    def sub_once(pat, repl, name):
        nonlocal html
        n = len(re.findall(pat, html, flags=re.S))
        assert n == 1, f"{name}: anchor found {n}x (expected 1)"
        html = re.sub(pat, repl, html, count=1, flags=re.S)

    # 1. title month (3x: <title>, og:title, twitter:title)
    n = len(re.findall(r"Travel Town Free Energy Links \| [A-Za-z]+ \d{4}", html))
    assert n == 3, f"title anchor found {n}x (expected 3)"
    html = re.sub(r"Travel Town Free Energy Links \| [A-Za-z]+ \d{4}",
                  f"Travel Town Free Energy Links | {today.strftime('%B %Y')}", html)
    # 2. meta description (2x: meta + og + twitter = 3x, same text)
    if n_live == 0:
        meta = ("Claim today's Travel Town free energy links \u2014 no links live yet. "
                "Only official Moon Active links, updated 7\u00d7 a day.")
    else:
        meta = (f"Claim today's Travel Town free energy links \u2014 {len(today_links)} new "
                f"links, {total} energy still live, checked {fmt_time(now)}. Only official "
                f"Moon Active links, updated 7\u00d7 a day.")
    m = len(re.findall("Claim today's Travel Town free energy links \u2014 [^\"]*?Only official Moon Active links, updated 7\u00d7 a day\\.", html))
    assert m == 3, f"meta anchor found {m}x (expected 3)"
    html = re.sub("Claim today's Travel Town free energy links \u2014 [^\"]*?Only official Moon Active links, updated 7\u00d7 a day\\.",
                  meta, html)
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

    OUT.write_text(html)
    print(f"built {OUT} ({len(html)} bytes, {n_live} live links, {total} energy, "
          f"{len(today_links)} new today)")
    return {"live": n_live, "total": total, "new_today": len(today_links)}


if __name__ == "__main__":
    try:
        build()
    except AssertionError as e:
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
