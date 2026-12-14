#!/usr/bin/env python3
"""Daily sweep for traveltownfreeenergylink.com.

Fetches the 4 tracker pages (AllLoot, GamingRoute, TheTechBasket,
RollSpinGifts — Rewavio dropped 2026-12-03 after 15h of HTTP 404),
liveness on the OFFICIAL SHORT-LINK host (travel-town-app.com), then
rebuilds + pushes via scripts/build.py.

CRITICAL LIVENESS FACT (verified by curl, Dec 2 2026):
  - The api URL api.traveltowngame.net/public/rewardLinks/getLink/<CODE>
    returns HTTP 200 + the same placeholder image for BOTH a real code
    and a bogus code (ZZZZZZZZ_WA). HTTP 200 on the api URL proves NOTHING.
  - The SHORT link is the real oracle:
      travel-town-app.com/<8-char-base>  -> 200, final URL carries
      c=<base>_<SUFFIX>   (real code)
      travel-town-app.com/ZZZZZZZZ      -> 404          (bogus)
  - Expiry is window-based, not liveness-based: even an EXPIRED Nov 26
    code still resolves 200 on the short link. The 3-day window
    (drop_date + 3) is what prunes.
  So: liveness = short-link GET, OK only on 200 + final URL containing
  c=<base>_<SUFFIX>. The resolved full code is the canonical code.
  Published href = the api URL (what the trackers publish).

DATING (links carry no date):
  - drop_date = earliest tracker-assigned date for that code.
  - If no tracker gives a date, first-seen (today).
  - BACKFILL GUARD: only today/yesterday drops publish. Links surface
    1-2 days late, so every sweep re-checks the previous 2 days too.

AMOUNTS (Moon Active publishes none):
  - Amounts come from the trackers (10/15/20/25, usually 20). Shown as
    "reported" on the card. If trackers disagree on the amount -> HOLD.
  - Non-energy chips (e.g. "Blue Piggy Bank") publish with NO amount and
    that label as the reward name.

Run:  python3 scripts/sweep.py            (dry run — prints only)
      python3 scripts/sweep.py --run       (publish: rebuild + git push)
      python3 scripts/sweep.py --add --code <CODE> [--amount N]
             [--channel Facebook] [--source "Official Facebook post"]
             [--source-url URL] [--posted-at YYYY-MM-DD]
             (browser-found official link; full code or 8-char base)
"""
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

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
EXPIRY_DAYS = 3
BRANCH = "main"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

TRACKERS = {
    "allloot": "https://allloot.com/travel-town-free-energy/",
    "gamingroute": "https://gamingroute.com/travel-town-free-energy-links/",
    "thetechbasket": "https://thetechbasket.com/travel-town-free-energy/",
    "rollspingifts": "https://rollspingifts.com/travel-town-free-energy/",
}
API = "https://api.traveltowngame.net/public/rewardLinks/getLink/{}"
SHORT = "https://travel-town-app.com/{}"
SUFFIXES = {"_WA", "_TWI", "_INS", "_FCB", "_TRADING", "_PUSH"}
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

def parse_month_day(text, today):
    """'December 1, 2026' / 'Dec 1, 2026' / 'december-1-2026' -> date."""
    text = re.sub(r"\s+", " ", text.replace("\xa0", " "))
    m = re.search(r"([A-Za-z]+)[\s\-](\d{1,2})(?:,?\s*(\d{4}))?", text)
    if not m:
        return None
    mon = MONTHS.get(m.group(1).capitalize()) or MONTHS_AB.get(m.group(1).capitalize()[:3])
    if not mon:
        return None
    yr = int(m.group(3)) if m.group(3) else today.year
    # year rollover: a December date seen in January belongs to last year
    if not m.group(3) and mon == 12 and today.month == 1:
        yr -= 1
    if not m.group(3) and mon == 1 and today.month == 12:
        yr += 1
    try:
        return datetime(yr, mon, int(m.group(2))).date()
    except ValueError:
        return None

def short_code_from_url(url):
    """Extract the full code from an api getLink URL or a short link."""
    m = re.search(r"getLink/([A-Za-z0-9]+_[A-Z]+)", url or "")
    if m:
        return m.group(1)
    m = re.search(r"travel-town-app\.com/([A-Za-z0-9]{8})", url or "")
    return m.group(1) if m else None

def resolve_short(base):
    """LIVENESS ORACLE. GET the short link; OK only on 200 + final URL
    carrying c=<base>_<SUFFIX>. Returns (ok, full_code_or_None)."""
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w",
                        "%{http_code} %{url_effective}", "--max-time", "25",
                        "-A", UA, "-L", SHORT.format(base)],
                       capture_output=True, text=True, timeout=40)
    out = r.stdout.strip()
    m = re.match(r"(\d{3}) (.*)", out)
    if not m or m.group(1) != "200":
        return False, None
    final = m.group(2)
    cm = re.search(r"[?&]c=([A-Za-z0-9]+_[A-Z]+)", final)
    if not cm or base_of(cm.group(1)) != base:
        return False, None
    return True, cm.group(1)

# ---------------------------------------------------------------- parsers
# Each returns: {base: {"code": full|None, "amount": int|None,
#                        "reward": str|None, "date": date|None}}
def parse_rewavio(html, today):
    out = {}
    for art in re.findall(r'<article[^>]*class="[^"]*reward-link-card[^"]*"[^>]*>(.*?)</article>', html, re.S):
        art = art.replace("\xa0", " ")
        code = short_code_from_url(art)
        if not code:
            continue
        m = re.search(r"Posted ([A-Za-z]+ \d{1,2}, \d{4})", art)
        date = parse_month_day(m.group(1), today) if m else None
        cm = re.search(r">(\d+)\s*energy<", art, re.I)
        amount = int(cm.group(1)) if cm else None
        reward = None
        chip = re.search(r"reward-chip__text\">([^<]+)<", art)
        if chip and not chip.group(1).strip().lower().endswith("energy"):
            reward = chip.group(1).strip()
        out.setdefault(base_of(code), {"code": code, "amount": amount,
                                       "reward": reward, "date": date})
    return out

def parse_allloot(html, today):
    out = {}
    # day-grouped <h3> headings; each block holds <strong>N Energy</strong> + api links
    blocks = re.split(r'(?=<h3)', html)
    cur = None
    for blk in blocks:
        hm = re.search(r"<h3[^>]*>(.*?)</h3>", blk, re.S)
        if hm:
            cur = parse_month_day(re.sub(r"<[^>]+>", " ", hm.group(1)), today)
        for m in re.finditer(r"getLink/([A-Za-z0-9]+_[A-Z]+)", blk):
            code = m.group(1)
            # amount: nearest preceding <strong>N Energy</strong> in this block
            seg = blk[:m.start()]
            am = re.findall(r"<strong>(\d+)\s*Energy</strong>", seg, re.I)
            amount = int(am[-1]) if am else None
            out.setdefault(base_of(code), {"code": code, "amount": amount,
                                           "reward": None, "date": cur})
    return out

def parse_gamingroute(html, today):
    out = {}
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
        out.setdefault(base_of(code), {"code": code, "amount": None,
                                       "reward": None, "date": date})
    return out

def parse_thetechbasket(html, today):
    out = {}
    blocks = re.split(r'(?=<h3)', html)
    cur = None
    for blk in blocks:
        hm = re.search(r'<h3[^>]*id="([^"]+)"', blk)
        if hm:
            cur = parse_month_day(hm.group(1).replace("-", " "), today)
        for m in re.finditer(r'<a href="([^"]*getLink/([A-Za-z0-9]+_[A-Z]+))"[^>]*>([^<]*)</a>', blk):
            code = m.group(2)
            label = m.group(3)
            am = re.search(r"(\d+)\s*Energy", label, re.I)
            amount = int(am.group(1)) if am else None
            reward = None if (am or "Energy" in label) else label.strip() or None
            out.setdefault(base_of(code), {"code": code, "amount": amount,
                                           "reward": reward, "date": cur})
    return out

def parse_rollspingifts(html, today):
    out = {}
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
        # each row: short link + optional data-exp (expiry timestamp, ms)
        for m in re.finditer(r'travel-town-app\.com/([A-Za-z0-9]{8})', det):
            base = m.group(1)
            if base in out:
                continue
            d = date
            if d is None:
                em = re.search(r'data-exp="(\d+)"', det)
                if em:
                    ts = int(em.group(1))
                    if ts > 10 ** 12:  # milliseconds
                        ts //= 1000
                    exp = datetime.fromtimestamp(ts, tz=UTC).date()
                    d = exp - timedelta(days=EXPIRY_DAYS)
            out[base] = {"code": None, "amount": None, "reward": None, "date": d}
    return out

PARSERS = {"allloot": parse_allloot,
           "gamingroute": parse_gamingroute, "thetechbasket": parse_thetechbasket,
           "rollspingifts": parse_rollspingifts}

# ---------------------------------------------------------------- sweep
def sweep(run):
    now = now_utc()
    today = now.date()
    today_str = today.strftime("%Y-%m-%d")
    data = json.loads(DATA.read_text())
    snap_dir = SNAPS / now.strftime("%Y%m%d-%H%M")
    if run:
        snap_dir.mkdir(parents=True, exist_ok=True)

    parsed = {}   # tracker -> {base: info}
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
            got = PARSERS[name](body, today)
        except Exception as e:
            print(f"  {name}: parse error ({e})")
            continue
        parsed[name] = got
        print(f"  {name}: {len(got)} codes "
              f"({sum(1 for v in got.values() if v['date'] == today)} today)")

    # union by base
    by_base = {}
    for name, got in parsed.items():
        for base, info in got.items():
            slot = by_base.setdefault(base, {"trackers": set(), "amounts": set(),
                                             "rewards": set(), "dates": set(),
                                             "codes": set()})
            slot["trackers"].add(name)
            if info["amount"] is not None:
                slot["amounts"].add(info["amount"])
            if info["reward"]:
                slot["rewards"].add(info["reward"])
            if info["date"]:
                slot["dates"].add(info["date"])
            if info["code"]:
                slot["codes"].add(info["code"])

    live_bases = {base_of(l["code"]) for d in data.get("days", [])
                  for l in d.get("links", [])}
    new_links, held, skipped = [], [], []
    for base, slot in sorted(by_base.items()):
        if len(slot["trackers"]) < 2:
            held.append((base, "single-source", sorted(slot["trackers"])))
            continue
        drop = min(slot["dates"]) if slot["dates"] else today
        if drop < today - timedelta(days=1):
            skipped.append((base, f"drop {drop} older than yesterday"))
            continue
        if base in live_bases:
            continue  # already live; re-verified below
        if len(slot["amounts"]) > 1:
            held.append((base, "amount conflict", sorted(slot["amounts"])))
            continue
        if len(slot["rewards"]) > 1:
            held.append((base, "reward conflict", sorted(slot["rewards"])))
            continue
        reward = next(iter(slot["rewards"])) if slot["rewards"] else "Free Energy"
        amount = next(iter(slot["amounts"])) if slot["amounts"] else None
        if reward != "Free Energy":
            amount = None
        # liveness oracle (also resolves the full code)
        ok, full = resolve_short(base)
        if not ok:
            skipped.append((base, "short link dead (404 / no c= param)"))
            continue
        channel = "Facebook" if full.endswith("_FCB") else \
                  "WhatsApp" if full.endswith("_WA") else \
                  "X" if full.endswith("_TWI") else \
                  "Instagram" if full.endswith("_INS") else \
                  "Trading Group" if full.endswith("_TRADING") else \
                  "Push" if full.endswith("_PUSH") else "Official"
        new_links.append({
            "code": full, "amount": amount, "channel": channel,
            "drop_date": drop.strftime("%Y-%m-%d"),
            "posted_at": iso_z(now),
            "checked_at": iso_z(now),
            "last_status": "ok", "reward": reward,
            "source": "official gift link", "url": API.format(full),
            "source_url": TRACKERS[sorted(slot["trackers"])[0]],
            "sources": sorted(slot["trackers"]),
        })

    # re-verify existing live links (liveness + checked_at refresh)
    rechecked, dead = 0, []
    for d in data.get("days", []):
        for l in d.get("links", []):
            drop = datetime.strptime(l["drop_date"], "%Y-%m-%d").date()
            if today - drop > timedelta(days=EXPIRY_DAYS):
                continue
            ok, _ = resolve_short(base_of(l["code"]))
            rechecked += 1
            if ok:
                l["checked_at"] = iso_z(now)
                l["last_status"] = "ok"
            else:
                l["last_status"] = "dead"
                dead.append(l["code"])

    # prune expired (drop + 3 < today) -> expired[]
    pruned = []
    kept_days = []
    for d in data.get("days", []):
        dd = datetime.strptime(d["date"], "%Y-%m-%d").date()
        if today - dd > timedelta(days=EXPIRY_DAYS):
            pruned.extend(d.get("links", []))
        else:
            kept_days.append(d)
    if pruned:
        data.setdefault("expired", []).extend(pruned)
        data["days"] = kept_days

    # insert new links into their drop-date buckets (UTC drop days)
    for l in new_links:
        bucket = next((d for d in data["days"] if d["date"] == l["drop_date"]), None)
        if bucket is None:
            bucket = {"date": l["drop_date"], "links": []}
            data["days"].append(bucket)
        bucket["links"].append(l)
    if new_links:
        data["days"].sort(key=lambda d: d["date"], reverse=True)

    # holds (single-source / conflicts) — refresh, keep first_seen
    old_holds = {base_of(h["code"]): h for h in data.get("holds", [])}
    holds_out = []
    for base, why, detail in held:
        h = old_holds.get(base, {"code": base, "first_seen": today_str})
        h.update({"reason": why, "detail": [str(x) for x in detail],
                  "last_seen": today_str})
        holds_out.append(h)
    data["holds"] = holds_out
    data["updated"] = iso_z(now)

    n_live = sum(1 for d in data["days"] for l in d["links"]
                 if today - datetime.strptime(l["drop_date"], "%Y-%m-%d").date()
                 <= timedelta(days=EXPIRY_DAYS))
    print(f"  new: {len(new_links)}  held: {len(held)}  skipped: {len(skipped)}  "
          f"pruned: {len(pruned)}  rechecked: {rechecked}  dead: {len(dead)}  live: {n_live}")
    for l in new_links:
        print(f"    + {l['code']}  {l['amount'] if l['amount'] is not None else '—'} energy  "
              f"via {l['channel']}  drop {l['drop_date']}  {l['sources']}")
    for base, why, detail in held:
        print(f"    HOLD {base}: {why} {detail}")
    for base, why in skipped:
        print(f"    skip {base}: {why}")
    if dead:
        print(f"    DEAD (still listed, window-live): {dead}")

    log(f"tt sweep: +{len(new_links)} new, {len(held)} held, {len(skipped)} skipped, "
        f"{len(pruned)} pruned, {len(dead)} dead, {n_live} live")

    if not run:
        print("  DRY RUN — no files written, no push.")
        return {"new": new_links, "held": held, "live": n_live}

    DATA.write_text(json.dumps(data, indent=2) + "\n")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    # commit + push via the durable credential helper (never in repo config)
    subprocess.run(["git", "add", "-A"], cwd=ROOT, check=True)
    st = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                        capture_output=True, text=True, check=True).stdout
    if not st.strip():
        print("  no changes to commit")
        return {"new": new_links, "held": held, "live": n_live}
    today_links = [l for l in new_links if l["drop_date"] == today_str]
    msg = (f"tt: +{len(new_links)} links ({sum(l['amount'] or 0 for l in new_links)} energy) "
           f"— {len(today_links)} today, {n_live} live")
    subprocess.run(["git", "commit", "-m", msg], cwd=ROOT, check=True)
    subprocess.run(["git", "-c", "credential.helper=/home/hatch/.github-credential-helper.sh",
                    "push", "origin", BRANCH], cwd=ROOT, check=True)
    st2 = subprocess.run(["git", "status", "-sb"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    print("  pushed. " + st2.splitlines()[0])
    return {"new": new_links, "held": held, "live": n_live}


def add(args):
    """Browser-found official link: --code (full or 8-char base)."""
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--code", required=True)
    p.add_argument("--amount", type=int, default=None)
    p.add_argument("--channel", default="Official")
    p.add_argument("--source", default="Official post")
    p.add_argument("--source-url", default="")
    p.add_argument("--posted-at", default=None)  # YYYY-MM-DD
    a = p.parse_args(args)
    now = now_utc()
    today = now.date()
    base = base_of(a.code)
    ok, full = resolve_short(base)
    if not ok:
        print(f"  {base}: short link dead — NOT added (404 / no c= param)")
        return
    data = json.loads(DATA.read_text())
    if any(base_of(l["code"]) == base for d in data.get("days", [])
           for l in d.get("links", [])):
        print(f"  {full}: already live — not duplicated")
        return
    if a.posted_at:
        _p = datetime.fromisoformat(a.posted_at.replace("Z", "+00:00"))
        if _p.tzinfo is None:
            _p = _p.replace(tzinfo=UTC)
        drop = _p.astimezone(UTC).strftime("%Y-%m-%d")
    else:
        drop = today.strftime("%Y-%m-%d")
    if today - datetime.strptime(drop, "%Y-%m-%d").date() > timedelta(days=1):
        print(f"  {full}: drop {drop} older than yesterday — backfill guard, NOT added")
        return
    entry = {"code": full, "amount": a.amount, "channel": a.channel,
             "drop_date": drop, "posted_at": iso_z(now),
             "checked_at": iso_z(now),
             "last_status": "ok", "reward": "Free Energy",
             "source": "official gift link", "url": API.format(full),
             "source_url": a.source_url, "sources": ["browser:" + a.source]}
    bucket = next((d for d in data["days"] if d["date"] == drop), None)
    if bucket is None:
        bucket = {"date": drop, "links": []}
        data["days"].append(bucket)
    bucket["links"].append(entry)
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
