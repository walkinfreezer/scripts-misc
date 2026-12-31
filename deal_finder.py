#!/usr/bin/env python3
"""eBay UK deal notifier (Python 3.8+, no packages needed).

python deal_finder.py             run once
python deal_finder.py --loop 10   run every 10 minutes
python deal_finder.py --test      send a test alert
"""
import base64, json, os, re, statistics, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state.json"
API = "https://api.ebay.com"


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def request(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get_token():
    key = f"{os.environ['EBAY_APP_ID']}:{os.environ['EBAY_CERT_ID']}"
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    return request(API + "/identity/v1/oauth2/token", body, {
        "Authorization": "Basic " + base64.b64encode(key.encode()).decode(),
        "Content-Type": "application/x-www-form-urlencoded"})["access_token"]


def norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def relevant(title, s, cfg):
    low = title.lower()
    if any(re.search(rf"\b{re.escape(w.lower())}\b", low)
           for w in cfg["exclude"] + s.get("exclude", [])):
        return False
    return all(norm(w) in norm(title) for w in s["q"].split())


def search(token, s, cfg, buying, sort=None, extra=""):
    params = {"q": s["q"], "limit": 200,
              "filter": f"buyingOptions:{{{buying}}},itemLocationCountry:GB,"
                        f"conditionIds:{{{cfg['conditions']}}}{extra}"}
    if sort:
        params["sort"] = sort
    if s.get("category"):
        params["category_ids"] = s["category"]
    data = request(API + "/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(params),
                   headers={"Authorization": "Bearer " + token,
                            "X-EBAY-C-MARKETPLACE-ID": "EBAY_GB",
                            "X-EBAY-C-ENDUSERCTX": "contextualLocation=country%3DGB"})
    # itemGroupType / itemGroupHref mark multi-choice listings, so skip those
    return [i for i in data.get("itemSummaries", [])
            if not i.get("itemGroupType") and not i.get("itemGroupHref")
            and relevant(i["title"], s, cfg)]


def total_price(item, auction):
    """Returns (price including postage, postage_unknown) or None."""
    p = (item.get("currentBidPrice") if auction else None) or item.get("price")
    if not p or p.get("currency") != "GBP":
        return None
    ship = (item.get("shippingOptions") or [{}])[0].get("shippingCost")
    return float(p["value"]) + float(ship["value"] if ship else 0), ship is None


def average_price(token, s, cfg, state):
    if s.get("avg_price"):
        return s["avg_price"]
    key = json.dumps([s, cfg["asking_to_sold"], cfg["conditions"], cfg["exclude"]])
    cached = state["avg"].get(key)
    if cached and time.time() - cached[1] < 86400:
        return cached[0]
    found = (total_price(i, False) for i in search(token, s, cfg, "FIXED_PRICE"))
    prices = [p[0] for p in found if p and p[0] >= s.get("min_price", 0)]
    if len(prices) < 8:
        return None
    value = statistics.median(prices) * cfg["asking_to_sold"]
    state["avg"][key] = [value, time.time()]
    return value


def find_deals(token, s, cfg, state):
    avg = average_price(token, s, cfg, state)
    if not avg:
        print(f"{s['q']}: too few listings to price it, add an avg_price")
        return []
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    since = (now - timedelta(hours=cfg["new_within_hours"])).strftime(fmt)
    until = (now + timedelta(minutes=cfg["ending_within_minutes"])).strftime(fmt)
    deals = []
    for kind, buying, sort, extra in (
            ("NEW", "FIXED_PRICE", "newlyListed", f",itemStartDate:[{since}..]"),
            ("ENDING", "AUCTION", "endingSoonest", f",itemEndDate:[..{until}]")):
        auction = kind == "ENDING"
        for item in search(token, s, cfg, buying, sort, extra):
            key = f"{kind}:{item['itemId']}"
            price = total_price(item, auction)
            if key in state["seen"] or not price:
                continue
            total, unknown = price
            if total > avg * cfg["max_ratio"]:
                continue
            # A very cheap Buy It Now is usually an accessory or a scam
            if not auction and total < max(s.get("min_price", 0), avg * cfg["suspicious_ratio"]):
                continue
            title = (f"{'Auction ending' if auction else 'New'}: £{total:.0f}"
                     f" ({total / avg:.0%} of £{avg:.0f})")
            msg = f"{item['title']}\n{item.get('condition', '')}"
            if auction and item.get("itemEndDate"):
                end = datetime.fromisoformat(item["itemEndDate"].replace("Z", "+00:00"))
                left = int((end - now).total_seconds() // 60)
                msg += f" | {item.get('bidCount', 0)} bids | ends in {left} min"
            if unknown:
                msg += " | check postage"
            deals.append((total / avg, key, title, msg, item.get("itemWebUrl")))
    return deals


def notify(title, message, url=None):
    print(f"{title} | {message} | {url or ''}")
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        body = {"topic": topic, "title": title, "message": message}
        if url:
            body["click"] = url
        request("https://ntfy.sh/", json.dumps(body).encode(), {"Content-Type": "application/json"})


def run():
    cfg = json.loads((ROOT / "searches.json").read_text(encoding="utf-8"))
    state = json.loads(STATE.read_text()) if STATE.exists() else {"seen": {}, "avg": {}}
    token = get_token()
    deals, failed = [], 0
    for s in cfg["searches"]:
        try:
            deals += find_deals(token, s, cfg, state)
        except Exception as e:
            failed += 1
            print(f"{s['q']}: {e}")
    sent = 0
    for _, key, title, msg, url in sorted(deals, key=lambda d: d[0]):
        if sent >= cfg["max_alerts_per_run"]:
            break
        if key in state["seen"]:
            continue
        try:
            notify(title, msg, url)
        except Exception as e:
            print(f"Alert failed: {e}")
            break
        state["seen"][key] = time.time()
        sent += 1
        time.sleep(1)
    cutoff = time.time() - 40 * 86400
    state["seen"] = {k: v for k, v in state["seen"].items() if v > cutoff}
    STATE.write_text(json.dumps(state))
    print(f"{sent} alert(s) sent")
    if failed == len(cfg["searches"]):
        raise SystemExit("Every search failed")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    load_env()
    if "--test" in sys.argv:
        notify("Test alert", "Your deal notifier can reach you.")
    elif "--loop" in sys.argv:
        after = sys.argv[sys.argv.index("--loop") + 1:]
        minutes = int(after[0]) if after else 10
        while True:
            try:
                run()
            except (Exception, SystemExit) as e:
                print(f"Run failed: {e}")
            time.sleep(minutes * 60)
    else:
        run()
