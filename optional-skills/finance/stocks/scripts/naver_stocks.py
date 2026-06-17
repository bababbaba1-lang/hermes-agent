#!/usr/bin/env python3
"""
naver_stocks.py - Fetch Korean stock quotes from Naver Finance for the Hermes
Agent project. Built to be a `--script` injector for a daily KR market briefing
cron job: its stdout (a price table + JSON) is injected into the agent's prompt,
and the agent writes the analysis.

Why Naver instead of Yahoo: Yahoo Finance does not cover many Korean small/mid
caps. Naver covers the whole KRX (KOSPI + KOSDAQ) and only needs the 6-digit
code — no .KS/.KQ suffix guessing.

Zero external dependencies - Python stdlib only.

Usage:
    python3 naver_stocks.py                      # read ~/.hermes/kr_watchlist.txt
    python3 naver_stocks.py --file path\\to\\list # custom watchlist
    python3 naver_stocks.py 005930 000660 ...    # codes on the command line

Watchlist file format: one entry per line, "<code> <name>". The code may carry
a Yahoo suffix (e.g. "483650.KQ 달바글로벌") — it is stripped to the 6 digits.
Blank lines and lines starting with # are ignored.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
STOCK_URL = "https://m.stock.naver.com/api/stock/{code}/basic"
INDEX_URL = "https://m.stock.naver.com/api/index/{code}/basic"
KST = timezone(timedelta(hours=9))

MAX_RETRIES = 3
BACKOFF_BASE = 1.0
TIMEOUT = 15

# Naver direction codes: 1=상한, 2=상승, 3=보합, 4=하한, 5=하락
_UP = {"1", "2"}
_DOWN = {"4", "5"}


def _get_json(url):
    last = None
    for attempt in range(MAX_RETRIES):
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Referer": "https://m.stock.naver.com/",
            "Accept": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError,
                json.JSONDecodeError) as e:
            last = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(BACKOFF_BASE * (2 ** attempt))
    raise RuntimeError(f"{type(last).__name__}: {last}")


def _num(s):
    if s is None:
        return None
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _direction(payload):
    code = str((payload.get("compareToPreviousPrice") or {}).get("code", "3"))
    if code in _UP:
        return "up"
    if code in _DOWN:
        return "down"
    return "flat"


def fetch_quote(code, name=""):
    """Return a normalized quote dict for one 6-digit KRX code."""
    try:
        data = _get_json(STOCK_URL.format(code=code))
    except Exception as e:
        return {"code": code, "name": name, "ok": False, "error": str(e)}

    direction = _direction(data)
    change = _num(data.get("compareToPreviousClosePrice"))
    pct = _num(data.get("fluctuationsRatio"))
    # Naver gives magnitudes unsigned; apply sign from direction.
    if direction == "down":
        change = -abs(change) if change is not None else None
        pct = -abs(pct) if pct is not None else None
    elif direction == "up":
        change = abs(change) if change is not None else None
        pct = abs(pct) if pct is not None else None
    return {
        "code": code,
        "name": name or data.get("stockName") or code,
        "ok": True,
        "price": _num(data.get("closePrice")),
        "change": change,
        "pct": pct,
        "direction": direction,
    }


def fetch_index(code, label):
    try:
        data = _get_json(INDEX_URL.format(code=code))
    except Exception as e:
        return {"label": label, "ok": False, "error": str(e)}
    direction = _direction(data)
    pct = _num(data.get("fluctuationsRatio"))
    if direction == "down" and pct is not None:
        pct = -abs(pct)
    elif direction == "up" and pct is not None:
        pct = abs(pct)
    return {
        "label": label,
        "ok": True,
        "value": _num(data.get("closePrice")),
        "pct": pct,
        "direction": direction,
    }


def parse_watchlist(path):
    entries = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            raw_code = parts[0]
            m = re.search(r"\d{6}", raw_code)
            if not m:
                continue
            name = parts[1].strip() if len(parts) > 1 else ""
            entries.append((m.group(0), name))
    return entries


def render(indices, quotes):
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    lines = [f"한국 증시 시세 데이터 ({now})", ""]

    idx_bits = []
    for ix in indices:
        if ix["ok"]:
            idx_bits.append(f"{ix['label']} {ix['value']:,.2f} ({_pct(ix['pct'])})")
        else:
            idx_bits.append(f"{ix['label']} (데이터없음)")
    lines.append("지수: " + " | ".join(idx_bits))
    lines.append("")
    lines.append("종목 데이터 (종목명 코드 가격 등락 등락률):")
    for q in quotes:
        if not q["ok"] or q.get("price") is None:
            lines.append(f"- {q['name']}({q['code']}): (데이터없음)")
            continue
        lines.append(
            f"- {q['name']}({q['code']}): {q['price']:,.0f}원 "
            f"{_arrow(q['direction'])} {_pct(q['pct'])}"
        )
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(
        {"as_of": now, "indices": indices, "quotes": quotes},
        ensure_ascii=False, indent=2,
    ))
    lines.append("```")
    return "\n".join(lines)


def _pct(v):
    return f"{v:+.2f}%" if v is not None else "?%"


def _arrow(direction):
    return {"up": "▲", "down": "▼", "flat": "—"}.get(direction, "—")


def main():
    ap = argparse.ArgumentParser(description="Fetch Korean stock quotes from Naver.")
    default_file = os.path.join(
        os.path.expanduser("~"), ".hermes", "kr_watchlist.txt"
    )
    ap.add_argument("codes", nargs="*", help="6-digit KRX codes (overrides --file)")
    ap.add_argument("--file", default=default_file, help="Watchlist file path")
    ap.add_argument("--no-index", action="store_true", help="Skip KOSPI/KOSDAQ indices")
    args = ap.parse_args()

    if args.codes:
        entries = [(re.search(r"\d{6}", c).group(0), "")
                   for c in args.codes if re.search(r"\d{6}", c)]
    else:
        if not os.path.exists(args.file):
            print(f"naver_stocks: watchlist not found: {args.file}", file=sys.stderr)
            sys.exit(1)
        entries = parse_watchlist(args.file)

    if not entries:
        print("naver_stocks: no valid codes", file=sys.stderr)
        sys.exit(1)

    indices = []
    if not args.no_index:
        indices = [fetch_index("KOSPI", "코스피"), fetch_index("KOSDAQ", "코스닥")]

    quotes = []
    for code, name in entries:
        quotes.append(fetch_quote(code, name))
        time.sleep(0.1)  # be polite to Naver

    print(render(indices, quotes))


if __name__ == "__main__":
    main()
