#!/usr/bin/env python3
"""Daily Drop Discord Alert for ETFs (0-credit GitHub Actions).

- SOXX, EWY: -5.0% or lower vs previous regular close
- QQQ, VOO, DIA: -3.0% or lower vs previous regular close
- Sends once per ticker per US trading date (same day duplicate suppressed).
"""
import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
STATE_PATH = os.path.join("state", "drop_sent.json")
WEBHOOK_USERNAME = "🇺🇸"
WEBHOOK_AVATAR_URL = "https://8pmk8y69yy-design.github.io/Pocheon-car/assets/avatar-us.png"

THRESHOLDS = {
    "QQQ": -3.0,
    "VOO": -3.0,
    "DIA": -3.0,
    "SOXX": -5.0,
    "EWY": -5.0,
}


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_daily_change(ticker: str) -> dict | None:
    # Daily chart gives reliable regular market previous close & latest regular/post price
    d_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=5d&interval=1d"
    d_data = fetch_json(d_url)
    res = (d_data.get("chart") or {}).get("result") or []
    if not res:
        return None
    meta = res[0].get("meta") or {}
    closes = ((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    valid_closes = [c for c in closes if c is not None]
    price = meta.get("regularMarketPrice")
    if price is None or len(valid_closes) < 2:
        return None

    # If regularMarketPrice matches last daily close (market closed), compare against valid_closes[-2]
    # If market is live/intraday, valid_closes[-1] may be intraday; previous settled close is valid_closes[-2]
    prev_close = valid_closes[-2]
    if prev_close <= 0:
        return None

    pct = (price - prev_close) / prev_close * 100.0
    mkt_time = meta.get("regularMarketTime")
    if mkt_time:
        trade_date = datetime.fromtimestamp(mkt_time, tz=timezone(timedelta(hours=-5))).strftime("%Y-%m-%d")
    else:
        trade_date = datetime.now(KST).strftime("%Y-%m-%d")

    return {
        "ticker": ticker,
        "price": float(price),
        "prev_close": float(prev_close),
        "pct": float(pct),
        "threshold": THRESHOLDS[ticker],
        "trade_date": trade_date,
    }


def load_state() -> dict:
    if not os.path.exists(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def post_discord(webhook_url: str, content: str) -> None:
    payload = json.dumps({
        "username": WEBHOOK_USERNAME,
        "avatar_url": WEBHOOK_AVATAR_URL,
        "content": content,
    }).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status not in (200, 204):
            raise RuntimeError(f"Discord HTTP {resp.status}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not args.dry_run and not webhook_url:
        print("DISCORD_WEBHOOK_URL is not set", file=sys.stderr)
        return 1

    state = load_state()
    hits = []

    for ticker, limit in THRESHOLDS.items():
        info = get_daily_change(ticker)
        if not info:
            print(f"{ticker}: no data")
            continue
        print(f"{ticker}: {info['price']:.2f} (전일 {info['prev_close']:.2f}, {info['pct']:+.2f}%, 기준 {limit:.1f}%) [{info['trade_date']}]")
        if info["pct"] <= limit:
            key = f"{info['trade_date']}:{ticker}"
            if not state.get(key):
                hits.append((key, info))

    if hits:
        lines = ["📉 **급락 기준 도달 알림**"]
        for _, h in hits:
            lines.append(
                f"• **{h['ticker']}** `{h['pct']:+.2f}%` (기준 {h['threshold']:.1f}% 이하) · 현재 `${h['price']:,.2f}` (전일 `${h['prev_close']:,.2f}`)"
            )
        msg = "\n".join(lines)
        if args.dry_run:
            print("[DRY RUN] Would send:\n" + msg)
        else:
            post_discord(webhook_url, msg)
            for key, _ in hits:
                state[key] = datetime.now(KST).isoformat()
            # Prune old keys (keep last 30)
            if len(state) > 30:
                for k in sorted(state.keys())[:-30]:
                    state.pop(k, None)
            save_state(state)
    else:
        print("No tickers reached drop threshold.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
