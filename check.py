#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQQ · VOO · DIA · SOXX · EWY RSI 34 이하 디스코드 알림 봇.

기존 Pickle 예약 작업 `scheduled-actions/📉-soxx-qqq-rsi-34-이하-알림/check.sh` 와
같은 Yahoo Finance 정식 차트 데이터(query1.finance.yahoo.com/v8/finance/chart)와
같은 RSI(14, Wilder) 계산식을 쓴다.

  · 종목: QQQ(나스닥100) · VOO(S&P500) · DIA(다우존스) · SOXX(반도체 ETF) · EWY(한국 지수 ETF)
  · 봉:   60분봉 · 240분봉 · 일봉 · 주봉 · 월봉
  · 60분봉·240분봉은 프리·애프터마켓 봉 포함 (Yahoo Chart API includePrePost=true)
  · 기준: RSI(14) <= 34.0 (터치 포함)
  · 중복 방지: 한국 날짜(KST) 기준 같은 종목·봉은 하루 1회만 알림
  · 비밀값: DISCORD_WEBHOOK_URL 환경변수(또는 GitHub Repository Secret)에서만 읽는다.
            웹후크 주소는 코드·저장소 파일에 절대 쓰지 않는다.

사용법:
  DISCORD_WEBHOOK_URL=... python3 check.py         확인 후 새로 걸린 게 있으면 디스코드로 알림
  DISCORD_WEBHOOK_URL=... python3 check.py --test  현재 5종목 RSI 스냅샷으로 연결 테스트 메시지 1건 전송
  python3 check.py --dry-run                       네트워크 조회 + 콘솔 출력만 (전송·상태 저장 안 함)
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

SYMBOLS = [
    ("QQQ", "QQQ (나스닥100)"),
    ("VOO", "VOO (S&P500)"),
    ("DIA", "DIA (다우존스)"),
    ("SOXX", "SOXX (반도체 ETF)"),
    ("EWY", "EWY (한국 지수 ETF)"),
]

# (key, 라벨, Yahoo interval, Yahoo range, 60분봉에서 4개씩 묶어 240분봉으로 만들지)
TFS = [
    ("60m", "60분봉", "60m", "3mo", False),
    ("240m", "240분봉", "60m", "3mo", True),
    ("1d", "일봉", "1d", "6mo", False),
    ("1wk", "주봉", "1wk", "2y", False),
    ("1mo", "월봉", "1mo", "5y", False),
]

THRESHOLD = 34.0
RSI_PERIOD = 14
UA = "Mozilla/5.0"
KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
DEFAULT_STATE = ROOT / "state" / "rsi_state.json"
DISCORD_HOSTS = {"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"}
WEBHOOK_USERNAME = "🇺🇸"
WEBHOOK_AVATAR_URL = "https://8pmk8y69yy-design.github.io/Pocheon-car/assets/avatar-us.png"


# ---------------------------------------------------------------- Yahoo Finance

def fetch_closes(symbol, interval, rng, retries=2):
    """Yahoo Finance 차트 API에서 (타임스탬프, 종가) 목록을 가져온다.

    includePrePost=true 를 붙여 60분봉에 프리·애프터마켓 봉까지 받는다
    (240분봉은 이 60분봉을 묶어 계산하므로 함께 반영된다. 일·주·월봉은 영향 없음).
    """
    qsym = urllib.parse.quote(symbol, safe="")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{qsym}"
           f"?interval={interval}&range={rng}&includePrePost=true")
    last_err = None
    for attempt in range(retries + 1):
        try:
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
            data = json.loads(raw)
            res = (data.get("chart") or {}).get("result") or []
            if not res:
                raise ValueError(f"empty chart result for {symbol} {interval}")
            r0 = res[0]
            ts = r0.get("timestamp") or []
            q = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
            cs = q.get("close") or []
            bars = []
            for t, c in zip(ts, cs):
                if c is not None and math.isfinite(c):
                    bars.append((t, float(c)))
            if not bars:
                raise ValueError(f"no closes for {symbol} {interval}")
            return bars
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError) as err:
            last_err = err
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise ValueError(f"fetch failed for {symbol} {interval}/{rng}: {last_err}")


def resample_4h(bars):
    """60분봉을 4개씩 묶어 240분봉 종가로 만든다 (기존 check.sh와 동일)."""
    out = []
    for i in range(0, len(bars), 4):
        chunk = bars[i:i + 4]
        if chunk:
            out.append((chunk[-1][0], chunk[-1][1]))
    return out


def calc_rsi(closes, period=RSI_PERIOD):
    """Wilder RSI(14). 기존 check.sh와 같은 계산."""
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains) / period
    avg_l = sum(losses) / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


# ---------------------------------------------------------------- 스냅샷 계산

def collect_snapshot():
    """5종목 × 5봉의 RSI 스냅샷을 만든다. 계산 실패는 예외로 올린다."""
    snapshots = []
    for sym, label in SYMBOLS:
        bars_60m = fetch_closes(sym, "60m", "3mo")
        for tf_code, tf_label, api_iv, rng, do_4h in TFS:
            if do_4h:
                bars = resample_4h(bars_60m)
            elif tf_code == "60m":
                bars = bars_60m[-220:]
            else:
                bars = fetch_closes(sym, api_iv, rng)
            closes = [b[1] for b in bars]
            rsi = calc_rsi(closes, RSI_PERIOD)
            if rsi is None:
                raise ValueError(f"insufficient bars for {sym} {tf_code}")
            snapshots.append({
                "symbol": sym,
                "label": label,
                "tf_code": tf_code,
                "tf": tf_label,
                "rsi": rsi,
                "price": round(closes[-1], 2),
            })
    return snapshots


# ---------------------------------------------------------------- 디스코드 메시지

def _short_tf(tf_label):
    return (tf_label.replace("분봉", "분")
                    .replace("일봉", "일")
                    .replace("주봉", "주")
                    .replace("월봉", "월"))


def build_alert_payload(hits, today_kst):
    lines = []
    for h in hits:
        lines.append(
            f"• **{h['label']}** · {h['tf']} — RSI **{h['rsi']:.2f}** · ${h['price']:,.2f}"
        )
    embed = {
        "title": f"📉 RSI {THRESHOLD:g} 이하 감지 · {today_kst} (KST)",
        "description": "\n".join(lines) + "\n\n오늘(한국 날짜) 같은 종목·봉은 다시 알리지 않습니다.",
        "color": 0xE74C3C,
        "footer": {"text": "QQQ·VOO·DIA·SOXX·EWY · RSI(14) ≤ 34.0 · 5분마다 확인"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return {
        "username": WEBHOOK_USERNAME,
        "avatar_url": WEBHOOK_AVATAR_URL,
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def build_test_payload(snapshots, now_kst):
    fields = []
    for sym, label in SYMBOLS:
        rows = [s for s in snapshots if s["symbol"] == sym]
        if not rows:
            continue
        parts = []
        for r in rows:
            mark = "**" if r["rsi"] <= THRESHOLD else ""
            parts.append(f"{_short_tf(r['tf'])} {mark}{r['rsi']:.2f}{mark}")
        fields.append({
            "name": f"{label} · ${rows[0]['price']:,.2f}",
            "value": " · ".join(parts),
            "inline": False,
        })
    low = [s for s in snapshots if s["rsi"] <= THRESHOLD]
    embed = {
        "title": "✅ 디스코드 RSI 알림 봇 연결 완료",
        "description": (
            "QQQ·VOO·DIA·SOXX·EWY 5종목의 **60분봉 · 240분봉 · 일봉 · 주봉 · 월봉** RSI(14)를 "
            "확인해서 **34.0 이하**가 되면 이 채널로 알려드려요.\n"
            "같은 날(한국 날짜) 같은 종목·봉은 1번만 알리고, 날짜가 바뀌면 다시 알려드려요.\n\n"
            f"**{now_kst:%Y-%m-%d %H:%M} KST 현재 RSI**"
        ),
        "fields": fields,
        "color": 0xE74C3C if low else 0x2ECC71,
        "footer": {"text": "QQQ·VOO·DIA·SOXX·EWY RSI(14) ≤ 34.0 · 디스코드 웹후크 연결 테스트"},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return {
        "username": WEBHOOK_USERNAME,
        "avatar_url": WEBHOOK_AVATAR_URL,
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def post_discord(webhook_url, payload):
    """디스코드 웹후크로 메시지 1건을 보낸다. 성공하면 HTTP 상태 코드를 돌려준다."""
    parsed = urllib.parse.urlparse(webhook_url)
    if (parsed.scheme != "https" or parsed.hostname not in DISCORD_HOSTS
            or not parsed.path.startswith("/api/webhooks/")):
        raise ValueError("DISCORD_WEBHOOK_URL 형식이 올바르지 않습니다")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(webhook_url, data=data, method="POST", headers={
                "Content-Type": "application/json",
                "User-Agent": "rsi-discord-alert/1.0",
            })
            with urllib.request.urlopen(req, timeout=20) as resp:
                status = resp.status
                if status not in (200, 204):
                    raise ValueError(f"discord webhook returned HTTP {status}")
                return status
        except urllib.error.HTTPError as err:
            last_err = f"HTTP {err.code}: {err.reason}"
            if err.code in (400, 401, 403, 404):
                break  # 재시도해도 같을 오류
        except (urllib.error.URLError, TimeoutError) as err:
            last_err = err
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise ValueError(f"discord webhook send failed: {last_err}")


# ---------------------------------------------------------------- 상태 저장 / 요약

def load_state(path):
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    return {}


def save_state(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def print_snapshot(snapshots, now_kst):
    print(f"RSI snapshot @ {now_kst:%Y-%m-%d %H:%M} KST (threshold <= {THRESHOLD:g})")
    for sym, label in SYMBOLS:
        rows = [s for s in snapshots if s["symbol"] == sym]
        if not rows:
            continue
        vals = "  ".join(f"{_short_tf(r['tf'])}={r['rsi']:.2f}" for r in rows)
        flag = "  <-- LOW" if any(r["rsi"] <= THRESHOLD for r in rows) else ""
        print(f"  {sym:<4} ${rows[0]['price']:>9,.2f}  {vals}{flag}")


def write_step_summary(snapshots, new_hits, now_kst):
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    try:
        lines = [
            f"### RSI 스냅샷 · {now_kst:%Y-%m-%d %H:%M} KST",
            "",
            "| 종목 | 현재가 | 60분 | 240분 | 일 | 주 | 월 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for sym, label in SYMBOLS:
            rows = {r["tf_code"]: r for r in snapshots if r["symbol"] == sym}
            if not rows:
                continue
            def cell(code):
                r = rows.get(code)
                if not r:
                    return "-"
                v = f"{r['rsi']:.2f}"
                return f"**{v}** 🔴" if r["rsi"] <= THRESHOLD else v
            lines.append(
                f"| {label} | ${rows['60m']['price']:,.2f} | {cell('60m')} | {cell('240m')} | "
                f"{cell('1d')} | {cell('1wk')} | {cell('1mo')} |"
            )
        if new_hits:
            lines.append("")
            lines.append("**이번 실행에서 새로 감지된 항목**")
            for h in new_hits:
                lines.append(f"- {h['label']} · {h['tf']} — RSI {h['rsi']:.2f} · ${h['price']:,.2f}")
        else:
            lines.append("")
            lines.append("새로 감지된 항목 없음 — 디스코드 알림 없음")
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError as err:
        print(f"step summary write skipped: {err}", file=sys.stderr)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="RSI 34 이하 디스코드 알림 봇")
    ap.add_argument("--test", action="store_true",
                    help="현재 5종목 RSI 스냅샷으로 연결 테스트 메시지 1건 전송 (상태 변경 없음)")
    ap.add_argument("--dry-run", action="store_true",
                    help="디스코드로 보내거나 상태를 저장하지 않고 현재 스냅샷만 출력")
    ap.add_argument("--state", default=str(DEFAULT_STATE),
                    help="상태 파일 경로 (기본: state/rsi_state.json)")
    args = ap.parse_args()

    state_path = Path(args.state)
    now_kst = datetime.now(KST)
    today_kst = now_kst.strftime("%Y-%m-%d")

    state = load_state(state_path)
    alerted = state.get("alerted_dates") if isinstance(state.get("alerted_dates"), dict) else {}
    # 날짜가 바뀌면 자동 초기화 (한국 날짜 기준)
    alerted = {k: v for k, v in alerted.items() if v == today_kst}

    snapshots = collect_snapshot()

    new_hits = []
    for snap in snapshots:
        key = f"{snap['symbol']}:{snap['tf_code']}"
        if snap["rsi"] <= THRESHOLD and alerted.get(key) != today_kst:
            alerted[key] = today_kst
            new_hits.append({
                "symbol": snap["symbol"],
                "label": snap["label"],
                "tf": snap["tf"],
                "rsi": snap["rsi"],
                "price": snap["price"],
                "threshold": THRESHOLD,
                "date_kst": today_kst,
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })

    if args.dry_run:
        print_snapshot(snapshots, now_kst)
        print(json.dumps({
            "as_of_kst": now_kst.isoformat(timespec="seconds"),
            "threshold": THRESHOLD,
            "new_hits": new_hits,
            "snapshots": snapshots,
        }, ensure_ascii=False, indent=2))
        return 0

    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        print("DISCORD_WEBHOOK_URL secret/environment variable is not set.", file=sys.stderr)
        return 2

    if args.test:
        status = post_discord(webhook, build_test_payload(snapshots, now_kst))
        print_snapshot(snapshots, now_kst)
        print(f"test message sent to Discord (HTTP {status})")
        write_step_summary(snapshots, [], now_kst)
        return 0

    if new_hits:
        status = post_discord(webhook, build_alert_payload(new_hits, today_kst))
        print(f"alert sent: {len(new_hits)} new hit(s) (HTTP {status})")
    else:
        print("no new RSI <= 34 hits; nothing sent")

    print_snapshot(snapshots, now_kst)

    new_state = {
        "alerted_dates": {k: v for k, v in alerted.items() if v == today_kst},
        "last_snapshots": [
            {k: s[k] for k in ("symbol", "label", "tf", "rsi", "price")} for s in snapshots
        ],
        "last_run_kst": now_kst.isoformat(timespec="seconds"),
        "last_alert_kst": (now_kst.isoformat(timespec="seconds") if new_hits
                           else state.get("last_alert_kst")),
    }
    save_state(state_path, new_state)
    write_step_summary(snapshots, new_hits, now_kst)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as err:
        print(f"RSI check failed: {err}", file=sys.stderr)
        sys.exit(2)
