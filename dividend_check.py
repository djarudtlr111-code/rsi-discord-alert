#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPIX · JEPI · JEPQ · SPYI 배당락일 주당배당금(원화 환산) 디스코드 알림 봇.

- 종목: GPIX, JEPI, JEPQ, SPYI
- 조건: 배당락일 당일(KST 기준) 해당 종목만 알림 (종목·배당락일당 1회)
- 내용: 주당 배당금 원화 환산 (Yahoo Finance KRW=X 환율 적용)
- 비밀값: DISCORD_WEBHOOK_URL 환경변수(GitHub Secret)에서만 읽는다.
"""

import argparse
import ipaddress
import json
import math
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

SYMBOLS = ["GPIX", "JEPI", "JEPQ", "SPYI"]
UA = "Mozilla/5.0"
KST = timezone(timedelta(hours=9))
ET = timezone(timedelta(hours=-5))
ROOT = Path(__file__).resolve().parent
DEFAULT_STATE = ROOT / "state" / "dividend_state.json"
DISCORD_HOSTS = {"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"}
WEBHOOK_USERNAME = "🇺🇸"
WEBHOOK_AVATAR_URL = "https://8pmk8y69yy-design.github.io/Pocheon-car/assets/avatar-us.png"


def fetch_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("compressed response")
        raw = resp.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("response too large")
    return json.loads(raw)


def fetch_usdkrw():
    data = fetch_json("https://query1.finance.yahoo.com/v8/finance/chart/KRW%3DX?interval=1d&range=5d")
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        raise ValueError("empty KRW=X result")
    closes = (((res[0].get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    vals = [float(c) for c in closes if c is not None and math.isfinite(c)]
    if not vals:
        raise ValueError("no valid KRW=X close")
    return vals[-1]


def fetch_latest_dividends(symbol):
    """Yahoo Finance에서 최근 배당 내역 [(ex_date_str, amount_usd), ...] 반환."""
    qsym = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{qsym}?interval=1d&range=3mo&events=div"
    data = fetch_json(url)
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        return []
    divs = ((res[0].get("events") or {}).get("dividends")) or {}
    out = []
    for item in divs.values():
        ts = item.get("date")
        amt = item.get("amount")
        if ts is None or amt is None or not math.isfinite(amt):
            continue
        ex_date = datetime.fromtimestamp(ts, ET).strftime("%Y-%m-%d")
        out.append((ex_date, float(amt)))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


def validate_webhook_url(url):
    p = urllib.parse.urlparse((url or "").strip())
    if p.scheme != "https" or not p.hostname:
        raise ValueError("invalid webhook url")
    host = p.hostname.lower()
    if host not in DISCORD_HOSTS:
        raise ValueError("untrusted webhook host")
    try:
        ipaddress.ip_address(host)
        raise ValueError("ip host not allowed")
    except ValueError as e:
        if "not allowed" in str(e):
            raise
    if not p.path.startswith("/api/webhooks/"):
        raise ValueError("invalid webhook path")
    return p.geturl()


def post_discord(webhook_url, payload):
    url = validate_webhook_url(webhook_url)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "DividendDiscordBot/1.0",
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        if resp.status not in (200, 204):
            raise RuntimeError(f"discord http {resp.status}")


def build_payload(hits, usdkrw, today_kst):
    lines = []
    for h in hits:
        krw = round(h["amount_usd"] * usdkrw)
        lines.append(f"• **{h['symbol']}** — 주당 약 **{krw:,}원**")
    embed = {
        "title": f"💰 오늘 배당락일 알림 · {today_kst}",
        "description": "\n".join(lines),
        "color": 0x2ECC71,
        "footer": {"text": f"적용 환율 1달러 = {usdkrw:,.1f}원 기준"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return {
        "username": WEBHOOK_USERNAME,
        "avatar_url": WEBHOOK_AVATAR_URL,
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--state", default=str(DEFAULT_STATE))
    args = ap.parse_args()

    state_path = Path(args.state)
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    if not isinstance(state, dict):
        state = {}
    alerted = state.get("alerted") if isinstance(state.get("alerted"), dict) else {}

    today_kst = datetime.now(KST).strftime("%Y-%m-%d")
    usdkrw = fetch_usdkrw()

    hits = []
    for sym in SYMBOLS:
        divs = fetch_latest_dividends(sym)
        if not divs:
            continue
        for ex_date, amt in divs:
            if ex_date == today_kst:
                key = f"{sym}:{ex_date}"
                if key not in alerted:
                    hits.append({"symbol": sym, "ex_date": ex_date, "amount_usd": amt, "key": key})

    if args.dry_run:
        print(f"today_kst={today_kst} usdkrw={usdkrw:.2f} hits={len(hits)}")
        for sym in SYMBOLS:
            divs = fetch_latest_dividends(sym)
            latest = divs[0] if divs else None
            if latest:
                krw = round(latest[1] * usdkrw)
                print(f"  {sym}: latest ex_date={latest[0]} usd=${latest[1]:.4f} krw={krw:,}원")
        return 0

    if not hits:
        print(f"no ex-dividend today ({today_kst})")
        return 0

    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        print("DISCORD_WEBHOOK_URL is not set", file=sys.stderr)
        return 2

    payload = build_payload(hits, usdkrw, today_kst)
    post_discord(webhook, payload)

    for h in hits:
        alerted[h["key"]] = today_kst
    # Keep last 60 entries
    if len(alerted) > 60:
        keys = sorted(alerted.keys())[-60:]
        alerted = {k: alerted[k] for k in keys}
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"alerted": alerted, "updated_at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, state_path)
    print(f"sent {len(hits)} dividend alert(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
