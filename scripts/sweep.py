#!/usr/bin/env python3
"""Daily sweep for traveltownfreeenergylink.com.

NEW PUBLISH RULE (owner go, Dec 19 2026): a link publishes when it is
seen on ONE official channel (Facebook, X, Instagram, WhatsApp channel,
Trading Group, push, email) OR discovered on a tracker page, AND it
resolves on an official host. Tracker discovery + official-host
resolution replaces the old 2-source rule.

LIVENESS ORACLE (verified Dec 2 + re-verified Dec 19 2026):
  - travel-town-app.com/<base> -> 200 + final URL carrying
    c=<base>_<SUFFIX> means the code is real. 404 means bogus/refused.
  - The api getLink URL returns the identical 200 placeholder image
    for real, bogus (ZZZZZZZZ_WA) and refused (Xt2iy60W_EMAIL) codes,
    so it proves NOTHING and is never used as a resolution test.
  - Resolution is case-sensitive on the host; codes are matched
    case-insensitively by base, and resolution uses the canonical
    case (from the suffixed form when known).
  - Expired codes still resolve; expiry is time-based: drop instant
    + 72h (official help center: "links expire after 3 days").

DATING:
  - drop instant = official post time when known; else the
    tracker-assigned date at 07:00 UTC; else our first-seen instant.
  - STALE TRACKER HEADINGS (owner rule, Dec 19 2026): if a tracker's
    newest day heading is older than the fetch date (UTC), that
    tracker's dates are stale for this run: ignore them for dating
    and date its links by first-seen instead. Logged per tracker.
    Guard (Dec 19 flood fix): a stale tracker's raw section dates
    still bound the 7-day backfill window — a code sitting under a
    heading older than the window is an old drop, never revived as
    a first-seen "today" link. First-seen dating applies only to
    codes whose raw heading is inside the window (or undated).
  - BACKFILL: any resolving code with a drop date inside the 7-day
    archive window publishes; already-expired ones land in the
    archive (build marks them Expired). Holds exist only for codes
    that fail resolution; retested each sweep, dropped after 7 days.

AMOUNTS (Moon Active publishes none):
  - Official post amount first; else a tracker amount; if trackers
    disagree, publish with amount null ("Energy gift") rather than
    holding a verified link. Non-energy rewards keep their label.

Run:  python3 scripts/sweep.py            (dry run — prints only)
      python3 scripts/sweep.py --run       (publish: rebuild + git push)
      python3 scripts/sweep.py --add --code <CODE> [--amount N]
             [--channel Facebook] [--source "Official Facebook post"]
             [--source-url URL] [--posted-at 2026-12-19T08:51Z]
             (browser-found official link; full code or 8-char base)
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "links.json"
GOAL = Path.home() / "workspace" / "goals" / "travel-town-free-energy-daily-site" / "hidden_files"
SNAPS = GOAL / "snapshots"
COLLOG = GOAL / "collection.log"
PKT = timezone(timedelta(hours=5))   # owner-facing log clock only
UTC = timezone.utc

def now_utc():
    return datetime.now(UTC)

def iso_z(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

def parse_dt(s):
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except (ValueError, TypeError):
        return None

EXPIRY = timedelta(hours=72)
ARCHIVE_DAYS = 7
BRANCH = "main"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

TRACKERS = {
    "allloot": "https://allloot.com/travel-town-free-energy/",
    "gamingroute": "https://gamingroute.com/travel-town-free-energy-links/",
    "thetechbasket": "https://thetechbasket.com/travel-town-free-energy/",
    "rollspingifts": "https://rollspingifts.com/travel-town-free-energy/",
    "gamexlite": "https://gamexlite.com/travel-town-free-energy-links/",
    "mobilegamecentral": "https://mobilegamecentral.com/freebies/free-travel-town-energy-links-updated-daily/",
    "appgamer": "https://www.appgamer.com/travel-town-free-energy-links",
    "supercheats": "https://www.supercheats.com/travel-town-codes",
    "updatecrazy": "https://updatecrazy.com/travel-town-free-energy-links/",
}
API = "https://api.traveltowngame.net/public/rewardLinks/getLink/{}"
SHORT = "https://travel-town-app.com/{}"
SUFFIXES = {"_WA", "_TWI", "_INS", "_FCB", "_TRADING", "_PUSH", "_EMAIL"}
SUFFIX_CHANNEL = {"_FCB": "Facebook", "_WA": "WhatsApp", "_INS": "Instagram",
                  "_TWI": "X", "_TRADING": "Trading Group", "_PUSH": "Push",
                  "_EMAIL": "Email"}
MONTHS = {m: i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"])}
MONTHS_AB = {m[:3]: i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"])}

# ---------------------------------------------------------------- helpers
def curl(url, timeout=40):
    r = subprocess.run(["curl", "-sL", "--max-time", str(timeout),
                        "-A", UA, "-w", "\nHTTP:%{http_code}", url],
                       capture_output=True, text=True, timeout=timeout + 15)
    out = r.stdout
    m = re.search(r"HTTP:(\d+)$", out)
    code = int(m.group(1)) if m else 0
    body = out[:m.start()] if m else out
    return body, code

def log(line):
    try:
        GOAL.mkdir(parents=True, exist_ok=True)
        with open(COLLOG, "a") as f:
            n = now_utc()
            f.write(f"{n.astimezone(PKT).strftime('%Y-%m-%d %H:%M PKT')} ({n.strftime('%H:%M')}Z) {line}\n")
    except Exception as e:
        print(f"  [log failed: {e}]")

def base_of(code):
    """'93VoHhhy_WA' -> '93VoHhhy'; '93VoHhhy' -> '93VoHhhy'."""
    code = code.strip()
    for suf in SUFFIXES:
        if code.endswith(suf):
            return code[: -len(suf)]
    return code

def union_key(code):
    return base_of(code).lower()

def prefer_canonical(existing, new):
    """Suffixed form beats bare; its case is authoritative."""
    if existing is None:
        return new
    if "_" not in existing and "_" in new:
        return new
    return existing

def parse_month_day(text, today):
    """'December 1, 2026' / 'Dec 1, 2026' / 'december-1-2026' -> date."""
    text = re.sub(r"\s+", " ", text.replace("\xa0", " "))
    m = re.search(r"([A-Za-z]+)[\s\-](\d{1,2})(?!\d)(?:,?\s*(\d{4}))?", text)
    if not m:
        return None
    mon = MONTHS.get(m.group(1).capitalize()) or MONTHS_AB.get(m.group(1).capitalize()[:3])
    if not mon:
        return None
    yr = int(m.group(3)) if m.group(3) else today.year
    if not m.group(3) and mon == 12 and today.month == 1:
        yr -= 1
    if not m.group(3) and mon == 1 and today.month == 12:
        yr += 1
    try:
        d = datetime(yr, mon, int(m.group(2))).date()
    except ValueError:
        return None
    if d > today:
        return None  # a future date is never a drop heading (e.g. "December 2026")
    return d

def short_code_from_url(url):
    """Extract the full code from an api getLink URL or a short link."""
    m = re.search(r"getLink/([A-Za-z0-9]+_[A-Z]+)", url or "")
    if m:
        return m.group(1)
    m = re.search(r"travel-town-app\.com/([A-Za-z0-9]{8})", url or "")
    return m.group(1) if m else None

def resolve_short(base):
    """LIVENESS ORACLE. GET the short link with the canonical-case base;
    OK only on 200 + final URL carrying c=<base>_<SUFFIX> (base compared
    case-insensitively). Returns (ok, full_code_or_None)."""
    try:
        r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w",
                            "%{http_code} %{url_effective}", "--max-time", "15",
                            "-A", UA, "-L", SHORT.format(base)],
                           capture_output=True, text=True, timeout=25)
    except Exception:
        return False, None
    out = r.stdout.strip()
    m = re.match(r"(\d{3}) (.*)", out)
    if not m or m.group(1) != "200":
        return False, None
    cm = re.search(r"[?&]c=([A-Za-z0-9]+_[A-Z]+)", m.group(2))
    if not cm or base_of(cm.group(1)).lower() != base.lower():
        return False, None
    return True, cm.group(1)

def resolve_many(bases):
    """Parallel resolution tests (each takes seconds; sequential is too slow)."""
    uniq = sorted(set(bases))
    out = {}
    if not uniq:
        return out
    with ThreadPoolExecutor(max_workers=12) as ex:
        for base, res in zip(uniq, ex.map(resolve_short, uniq)):
            out[base] = res
    return out

def channel_of(full):
    for suf, ch in SUFFIX_CHANNEL.items():
        if full.endswith(suf):
            return ch
    return "Official"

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

def refresh_dates(link):
    """Recompute drop_date + expires_at from the drop instant."""
    di = drop_instant(link)
    link["drop_date"] = di.strftime("%Y-%m-%d")
    link["expires_at"] = iso_z(di + EXPIRY)
    return di

# ---------------------------------------------------------------- parsers
# Each returns ({base: {"code", "amount", "reward", "date"}}, newest_heading)
def parse_allloot(html, today):
    out, newest = {}, None
    blocks = re.split(r'(?=<h3)', html)
    cur = None
    for blk in blocks:
        hm = re.search(r"<h3[^>]*>(.*?)</h3>", blk, re.S)
        if hm:
            cur = parse_month_day(re.sub(r"<[^>]+>", " ", hm.group(1)), today)
            if cur and (newest is None or cur > newest):
                newest = cur
        for m in re.finditer(r"getLink/([A-Za-z0-9]+_[A-Z]+)", blk):
            code = m.group(1)
            seg = blk[:m.start()]
            am = re.findall(r"<strong>(\d+)\s*Energy</strong>", seg, re.I)
            amount = int(am[-1]) if am else None
            out.setdefault(base_of(code), {"code": code, "amount": amount,
                                           "reward": None, "date": cur})
    return out, newest

def parse_gamingroute(html, today):
    out, newest = {}, None
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        if "Official link" in row or "<th" in row:
            continue
        if "Expired" in row and "Active" not in row:
            continue
        code = short_code_from_url(row)
        if not code:
            continue
        txt = re.sub(r"<[^>]+>", " ", row)
        date = parse_month_day(txt, today)
        if date and (newest is None or date > newest):
            newest = date
        out.setdefault(base_of(code), {"code": code, "amount": None,
                                       "reward": None, "date": date})
    return out, newest

def parse_thetechbasket(html, today):
    out, newest = {}, None
    blocks = re.split(r'(?=<h3)', html)
    cur = None
    for blk in blocks:
        hm = re.search(r'<h3[^>]*id="([^"]+)"', blk)
        if hm:
            cur = parse_month_day(hm.group(1).replace("-", " "), today)
            if cur and (newest is None or cur > newest):
                newest = cur
        for m in re.finditer(r'<a href="([^"]*getLink/([A-Za-z0-9]+_[A-Z]+))"[^>]*>([^<]*)</a>', blk):
            code = m.group(2)
            label = m.group(3)
            am = re.search(r"(\d+)\s*Energy", label, re.I)
            amount = int(am.group(1)) if am else None
            reward = None if (am or "Energy" in label) else label.strip() or None
            out.setdefault(base_of(code), {"code": code, "amount": amount,
                                           "reward": reward, "date": cur})
    return out, newest

def parse_rollspingifts(html, today):
    out, newest = {}, None
    for det in re.findall(r'<details[^>]*class="[^"]*dayp[^"]*"[^>]*>(.*?)</details>', html, re.S):
        sm = re.search(r"<summary[^>]*>(.*?)</summary>", det, re.S)
        summary = re.sub(r"<[^>]+>", " ", sm.group(1)).strip() if sm else ""
        summary = re.sub(r"\s+", " ", summary.replace("\xa0", " "))
        if summary.lower().startswith("today"):
            date = today
        elif summary.lower().startswith("yesterday"):
            date = today - timedelta(days=1)
        else:
            date = parse_month_day(summary, today)
        if date and (newest is None or date > newest):
            newest = date
        for m in re.finditer(r'travel-town-app\.com/([A-Za-z0-9]{8})', det):
            base = m.group(1)
            if base in out:
                continue
            d = date
            if d is None:
                em = re.search(r'data-exp="(\d+)"', det)
                if em:
                    ts = int(em.group(1))
                    if ts > 10 ** 12:
                        ts //= 1000
                    exp = datetime.fromtimestamp(ts, tz=UTC).date()
                    d = exp - timedelta(days=3)
            out[base] = {"code": None, "amount": None, "reward": None, "date": d}
    return out, newest

def parse_generic(html, today):
    """GameXlite / Mobile Game Central: dated h2/h3 sections, short-link
    or getLink codes, amounts from nearby 'N Energy' text."""
    out, newest = {}, None
    blocks = re.split(r'(?=<h[23][\s>])', html)
    cur = None
    for blk in blocks:
        hm = re.search(r"<h[23][^>]*>(.*?)</h[23]>", blk, re.S)
        if hm:
            htxt = re.sub(r"<[^>]+>", " ", hm.group(1))
            htxt = re.sub(r"\s+", " ", htxt.replace("\xa0", " ")).strip()
            low = htxt.lower()
            if low.startswith("today"):
                cur = today
            elif low.startswith("yesterday"):
                cur = today - timedelta(days=1)
            else:
                d = parse_month_day(htxt, today)
                if d:
                    cur = d
            if cur and (newest is None or cur > newest):
                newest = cur
        for m in re.finditer(r"getLink/([A-Za-z0-9]+_[A-Z]+)|travel-town-app\.com/([A-Za-z0-9]{8})", blk):
            code = m.group(1) or m.group(2)
            base = base_of(code)
            if len(base) != 8 or ("_" in code and not any(code.endswith(s) for s in SUFFIXES)):
                continue
            if base in out:
                continue
            seg = blk[:m.start()]
            am = re.findall(r"(\d+)\s*(?:Free\s+)?Energy", seg, re.I)
            amount = int(am[-1]) if am else None
            out[base] = {"code": code if "_" in code else None,
                         "amount": amount, "reward": None, "date": cur}
    return out, newest

def parse_dated_list(html, today):
    """AppGamer / SuperCheats: h3 date sections, getLink anchors whose
    label carries the amount. Added Dec 31, 2026 after their Dec 30
    WhatsApp links were missing from every existing discovery source."""
    out, newest = {}, None
    blocks = re.split(r'(?=<h3[\s>])', html)
    cur = None
    for blk in blocks:
        hm = re.search(r"<h3[^>]*>(.*?)</h3>", blk, re.S)
        if hm:
            htxt = re.sub(r"<[^>]+>", " ", hm.group(1))
            d = parse_month_day(htxt, today)
            if d:
                cur = d
                if newest is None or cur > newest:
                    newest = cur
        for m in re.finditer(r'<a[^>]+href="[^"]*getLink/([A-Za-z0-9]+_[A-Z]+)"[^>]*>(.*?)</a>', blk, re.S):
            code = m.group(1)
            label = re.sub(r"<[^>]+>", " ", m.group(2))
            am = re.search(r"(\d+)\s*(?:free\s+)?energy", label, re.I)
            amount = int(am.group(1)) if am else None
            reward = None if (am or "energy" in label.lower()) else label.strip() or None
            out.setdefault(base_of(code), {"code": code, "amount": amount,
                                           "reward": reward, "date": cur})
    return out, newest

def parse_updatecrazy(html, today):
    """UpdateCrazy cards: data-u="<code>" with amount + date in the card.
    Carried all 7 Dec 30, 2026 links first; fetchable from this machine
    while AppGamer/SuperCheats return 403 to curl."""
    out, newest = {}, None
    for m in re.finditer(r'data-u="([A-Za-z0-9]+_[A-Z]+)"', html):
        code = m.group(1)
        seg = html[m.start():m.start() + 600]
        txt = re.sub(r"<[^>]+>", " ", seg)
        am = re.search(r"(\d+)\s*energy", txt, re.I)
        amount = int(am.group(1)) if am else None
        date = parse_month_day(txt, today)
        if date and (newest is None or date > newest):
            newest = date
        out.setdefault(base_of(code), {"code": code, "amount": amount,
                                       "reward": None, "date": date})
    return out, newest

PARSERS = {"allloot": parse_allloot,
           "gamingroute": parse_gamingroute, "thetechbasket": parse_thetechbasket,
           "rollspingifts": parse_rollspingifts,
           "gamexlite": parse_generic, "mobilegamecentral": parse_generic,
           "appgamer": parse_dated_list, "supercheats": parse_dated_list,
           "updatecrazy": parse_updatecrazy}

# ---------------------------------------------------------------- sweep
def sweep(run):
    now = now_utc()
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")
    window_start = today - timedelta(days=ARCHIVE_DAYS - 1)
    data = json.loads(DATA.read_text())
    snap_dir = SNAPS / now.strftime("%Y%m%d-%H%M")
    if run:
        snap_dir.mkdir(parents=True, exist_ok=True)

    # known links (live buckets + expired history), keyed by union key
    known = {}
    for d in data.get("days", []):
        for l in d.get("links", []):
            known[union_key(l["code"])] = l
    for l in data.get("expired", []):
        known.setdefault(union_key(l["code"]), l)
    for l in known.values():
        if "first_seen" not in l:
            l["first_seen"] = l.get("posted_at") or iso_z(now)
        if "tracker_date" not in l:
            l["tracker_date"] = None if any(
                str(s).startswith("browser:Official") for s in l.get("sources", [])) else l.get("drop_date")
        refresh_dates(l)
    old_holds = {union_key(h["code"]): h for h in data.get("holds", [])}

    parsed = {}
    for name, url in TRACKERS.items():
        try:
            body, code = curl(url)
        except Exception as e:
            print(f"  {name}: FETCH FAILED ({e})")
            log(f"tt sweep: {name} fetch failed ({e})")
            continue
        if code != 200 or len(body) < 5000:
            print(f"  {name}: HTTP {code} / {len(body)} bytes — skipped")
            log(f"tt sweep: {name} HTTP {code} ({len(body)} bytes)")
            continue
        if run:
            (snap_dir / f"{name}.html").write_text(body)
        try:
            got, newest = PARSERS[name](body, today)
        except Exception as e:
            print(f"  {name}: parse error ({e})")
            continue
        if name == "mobilegamecentral":
            # MGC stamps "30 free energy" on every link (template filler,
            # verified 2026-12-20: uniform 30 across hundreds of codes
            # whose real amounts are 10/15/20/25) — not per-link data.
            # Keep MGC for discovery/dates; its amounts never enter the
            # amount union, so they cannot fake a disagreement.
            for v in got.values():
                v["amount"] = None
        stale = newest is not None and newest < today
        for v in got.values():
            v["stale"] = stale
        if stale:
            # STALE HEADING RULE: dates untrusted for dating (first-seen
            # instead), but raw section dates still bound the backfill
            # window in the pre-filter below.
            print(f"  {name}: STALE heading (newest {newest}) — dating by first-seen")
            log(f"tt sweep: {name} stale heading (newest {newest} < {today_str}) — tracker dates ignored for dating, first-seen dating; raw dates still bound backfill window")
        parsed[name] = got
        print(f"  {name}: {len(got)} codes "
              f"({sum(1 for v in got.values() if v['date'] == today)} today)")

    # union by case-insensitive base
    by_base = {}
    for name, got in parsed.items():
        for base, info in got.items():
            if len(base) != 8:
                continue
            if info["code"] and "_" in info["code"] and not any(
                    info["code"].endswith(s) for s in SUFFIXES):
                continue
            key = base.lower()
            slot = by_base.setdefault(key, {"trackers": set(), "amounts": set(),
                                            "rewards": set(), "dates": set(),
                                            "raw_dates": set(),
                                            "canonical": None, "listed_base": base})
            slot["trackers"].add(name)
            if info["amount"] is not None:
                slot["amounts"].add(info["amount"])
            if info["reward"]:
                slot["rewards"].add(info["reward"])
            if info["date"]:
                slot["raw_dates"].add(info["date"])
                if not info.get("stale"):
                    slot["dates"].add(info["date"])
            if info["code"]:
                slot["canonical"] = prefer_canonical(slot["canonical"], info["code"])
    # retest resolution-failed holds even if no tracker lists them now
    for key, h in old_holds.items():
        fs = parse_dt(h.get("first_seen", ""))
        if fs and fs.date() >= window_start and key not in by_base:
            by_base[key] = {"trackers": set(h.get("detail", [])), "amounts": set(),
                            "rewards": set(), "dates": set(), "raw_dates": set(),
                            "canonical": h["code"] if "_" in h["code"] else None,
                            "listed_base": base_of(h["code"])}

    new_links, held, skipped = [], [], []
    # window pre-filter: candidates dated outside the 7-day archive
    # window can never publish; skip them without a resolution test
    for key in list(by_base):
        if key in known:
            continue
        slot = by_base[key]
        if slot["raw_dates"]:
            # raw section dates (stale trackers included) bound the
            # backfill window: an old-heading code is an old drop
            prov = min(slot["raw_dates"])
        elif key in old_holds:
            fs = parse_dt(old_holds[key].get("first_seen", ""))
            prov = fs.date() if fs else today
        else:
            prov = today
        if prov < window_start:
            skipped.append((slot["canonical"] or slot["listed_base"],
                            f"drop {prov} outside 7-day archive window"))
            del by_base[key]
    # pre-resolve every unknown candidate in parallel
    to_resolve = {}
    for key, slot in by_base.items():
        if key not in known:
            to_resolve[key] = base_of(slot["canonical"]) if slot["canonical"] else slot["listed_base"]
    print(f"  resolving {len(to_resolve)} candidates...", flush=True)
    resolved = resolve_many(to_resolve.values())
    # ORACLE HEALTH (Dec 31, 2026): the short-link host started failing
    # every code from this machine, including already-live ones, which
    # silently held real Dec 30 links. Probe known live codes first;
    # if all fail, the oracle route is blocked, not the codes.
    live_probe = [l for l in known.values()
                  if parse_dt(l.get("expires_at", "")) and now < parse_dt(l["expires_at"])][:3]
    probe = resolve_many([base_of(l["code"]) for l in live_probe]) if live_probe else {}
    oracle_blocked = bool(live_probe) and not any(ok for ok, _ in probe.values())
    if oracle_blocked:
        print("  ALERT: short-link oracle blocked — known live codes also fail; "
              "using 2-source discovery fallback for suffixed candidates")
        log("tt sweep: ALERT short-link oracle blocked (known live codes fail) — 2-source fallback active")
    for key, slot in sorted(by_base.items()):
        if key in known:
            # already-live check first: merge, never hold
            l = known[key]
            merged = sorted(set(l.get("sources", [])) | slot["trackers"])
            l["sources"] = merged
            if l.get("amount") is None and len(slot["amounts"]) == 1:
                l["amount"] = next(iter(slot["amounts"]))
            if (not l.get("reward") or l["reward"] == "Free Energy") and len(slot["rewards"]) == 1:
                l["reward"] = next(iter(slot["rewards"]))
            if not l.get("tracker_date") and slot["dates"] and not any(
                    str(s).startswith("browser:Official") for s in l.get("sources", [])):
                l["tracker_date"] = min(slot["dates"]).strftime("%Y-%m-%d")
                refresh_dates(l)
            continue
        canon_base = to_resolve[key]
        ok, full = resolved.get(canon_base, (False, None))
        if (not ok and oracle_blocked and slot["canonical"]
                and len(slot["trackers"]) >= 2
                and slot["trackers"] & {"appgamer", "supercheats", "updatecrazy"}):
            # Fallback only while the oracle is provably blocked and two
            # independent discovery sources carry the same suffixed code.
            ok, full = True, slot["canonical"]
            print(f"  fallback publish {full} via {sorted(slot['trackers'])} (oracle blocked)")
            log(f"tt sweep: fallback publish {full} via {sorted(slot['trackers'])} (oracle blocked)")
        if not ok:
            held.append((canon_base, "resolution-failed", sorted(slot["trackers"])))
            continue
        fs = None
        if key in old_holds:
            fs = parse_dt(old_holds[key].get("first_seen", ""))
        tracker_date = min(slot["dates"]).strftime("%Y-%m-%d") if slot["dates"] else None
        link = {
            "code": full,
            "amount": next(iter(slot["amounts"])) if len(slot["amounts"]) == 1 else None,
            "channel": channel_of(full),
            "posted_at": iso_z(now),
            "first_seen": iso_z(fs) if fs else iso_z(now),
            "tracker_date": tracker_date,
            "checked_at": iso_z(now),
            "last_status": "ok",
            "reward": next(iter(slot["rewards"])) if len(slot["rewards"]) == 1 else "Free Energy",
            "source": "official gift link", "url": API.format(full),
            "source_url": TRACKERS[sorted(slot["trackers"])[0]] if slot["trackers"] else "",
            "sources": sorted(slot["trackers"]),
        }
        if link["reward"] != "Free Energy":
            link["amount"] = None
        di = refresh_dates(link)
        if di.date() < window_start:
            skipped.append((full, f"drop {link['drop_date']} outside 7-day archive window"))
            continue
        known[key] = link
        new_links.append(link)

    # re-verify live links (liveness + checked_at refresh)
    rechecked, dead = 0, []
    live_now = [l for l in known.values() if now < parse_dt(l["expires_at"])]
    re_resolved = resolve_many([base_of(l["code"]) for l in live_now])
    for l in live_now:
        ok, _ = re_resolved.get(base_of(l["code"]), (False, None))
        rechecked += 1
        if ok:
            l["checked_at"] = iso_z(now)
            l["last_status"] = "ok"
        elif oracle_blocked:
            pass  # check route blocked; status unknown, never "dead"
        else:
            l["last_status"] = "dead"
            dead.append(l["code"])

    # restructure: 7-day window links -> day buckets; older -> expired[]
    window_links = [l for l in known.values()
                    if datetime.strptime(l["drop_date"], "%Y-%m-%d").date() >= window_start]
    older_links = [l for l in known.values()
                   if datetime.strptime(l["drop_date"], "%Y-%m-%d").date() < window_start]
    pruned = [l for l in older_links
              if any(l is x for d in data.get("days", []) for x in d.get("links", []))]
    buckets = {}
    for l in window_links:
        buckets.setdefault(l["drop_date"], []).append(l)
    data["days"] = [{"date": dstr, "links": sorted(ls, key=lambda x: (x["expires_at"], x["code"]), reverse=True)}
                    for dstr, ls in sorted(buckets.items(), reverse=True)]
    seen_old = set()
    expired_out = []
    for l in sorted(older_links, key=lambda x: x["drop_date"], reverse=True):
        k = union_key(l["code"])
        if k in seen_old:
            continue
        seen_old.add(k)
        expired_out.append(l)
    data["expired"] = expired_out

    # holds: resolution failures only, retested, dropped after 7 days
    holds_out = []
    for base, why, detail in held:
        key = base.lower()
        h = old_holds.get(key, {"code": base, "first_seen": iso_z(now)})
        h.update({"code": base, "reason": why, "detail": [str(x) for x in detail],
                  "last_seen": today_str, "last_tested": iso_z(now)})
        fs = parse_dt(h.get("first_seen", ""))
        if fs and fs.date() < window_start:
            skipped.append((base, "hold dropped after 7 days"))
            continue
        holds_out.append(h)
    data["holds"] = holds_out
    data["updated"] = iso_z(now)

    n_live = sum(1 for l in window_links if now < parse_dt(l["expires_at"]))
    n_arch = len(window_links) - n_live
    print(f"  new: {len(new_links)}  held: {len(holds_out)}  skipped: {len(skipped)}  "
          f"pruned: {len(pruned)}  rechecked: {rechecked}  dead: {len(dead)}  "
          f"live: {n_live}  archive: {n_arch}")
    for l in new_links:
        print(f"    + {l['code']}  {l['amount'] if l['amount'] is not None else '—'} energy  "
              f"via {l['channel']}  drop {l['drop_date']}  {l['sources']}")
    for h in holds_out:
        print(f"    HOLD {h['code']}: {h['reason']} {h['detail']}")
    for base, why in skipped:
        print(f"    skip {base}: {why}")
    if dead:
        print(f"    DEAD (still listed, window-live): {dead}")

    log(f"tt sweep: +{len(new_links)} new, {len(holds_out)} held, {len(skipped)} skipped, "
        f"{len(pruned)} pruned, {len(dead)} dead, {n_live} live")
    if len(new_links) > 25:
        print(f"  WARNING: {len(new_links)} new links in one sweep is far above the "
              f"normal daily drop rate — verify before trusting this batch")
        log(f"tt sweep: WARNING {len(new_links)} new links in one sweep — batch needs verification")

    if not run:
        print("  DRY RUN — no files written, no push.")
        return {"new": new_links, "held": holds_out, "live": n_live}

    DATA.write_text(json.dumps(data, indent=2) + "\n")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
    st = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                        capture_output=True, text=True, check=True).stdout
    if not st.strip():
        print("  no changes to commit")
        return {"new": new_links, "held": holds_out, "live": n_live}
    today_links = [l for l in new_links if l["drop_date"] == today_str]
    msg = (f"tt: +{len(new_links)} links ({sum(l['amount'] or 0 for l in new_links)} energy) "
           f"— {len(today_links)} today, {n_live} live")
    subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True)
    subprocess.run(["git", "-c", "credential.helper=/home/hatch/.github-credential-helper.sh",
                    "push", "origin", BRANCH], cwd=ROOT, check=True)
    st2 = subprocess.run(["git", "status", "-sb"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    print("  pushed. " + st2.splitlines()[0])
    return {"new": new_links, "held": holds_out, "live": n_live}


def add(args):
    """Browser-found official link: --code (full or 8-char base)."""
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--code", required=True)
    p.add_argument("--amount", type=int, default=None)
    p.add_argument("--channel", default="Official")
    p.add_argument("--source", default="Official post")
    p.add_argument("--source-url", default="")
    p.add_argument("--posted-at", default=None)  # ISO instant or YYYY-MM-DD
    a = p.parse_args(args)
    now = now_utc()
    today = now.date()
    window_start = today - timedelta(days=ARCHIVE_DAYS - 1)
    base = base_of(a.code)
    ok, full = resolve_short(base)
    if not ok:
        print(f"  {base}: short link dead — NOT added (404 / no c= param)")
        return
    data = json.loads(DATA.read_text())
    if any(union_key(l["code"]) == union_key(full)
           for d in data.get("days", []) for l in d.get("links", [])):
        print(f"  {full}: already live — not duplicated")
        return
    if a.posted_at:
        post = parse_dt(a.posted_at)
        if post is None:
            post = now
    else:
        post = now
    drop = post.strftime("%Y-%m-%d")
    if post.date() < window_start:
        print(f"  {full}: drop {drop} outside 7-day archive window — NOT added")
        return
    entry = {"code": full, "amount": a.amount, "channel": a.channel,
             "drop_date": drop, "posted_at": iso_z(post),
             "first_seen": iso_z(now), "tracker_date": None,
             "checked_at": iso_z(now),
             "last_status": "ok", "reward": "Free Energy",
             "source": "official gift link", "url": API.format(full),
             "source_url": a.source_url, "sources": ["browser:" + a.source]}
    refresh_dates(entry)
    bucket = next((d for d in data["days"] if d["date"] == drop), None)
    if bucket is None:
        bucket = {"date": drop, "links": []}
        data["days"].append(bucket)
    bucket["links"].append(entry)
    data["days"].sort(key=lambda d: d["date"], reverse=True)
    data["updated"] = iso_z(now)
    DATA.write_text(json.dumps(data, indent=2) + "\n")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
    subprocess.run(["git", "commit", "-m", f"tt: add {full} (browser-found)"], cwd=ROOT, check=True)
    subprocess.run(["git", "-c", "credential.helper=/home/hatch/.github-credential-helper.sh",
                    "push", "origin", BRANCH], cwd=ROOT, check=True)
    print(f"  added {full} ({a.amount} energy, drop {drop}) and pushed")


if __name__ == "__main__":
    if "--add" in sys.argv:
        add([x for x in sys.argv[1:] if x != "--add"])
    else:
        sweep(run="--run" in sys.argv)
