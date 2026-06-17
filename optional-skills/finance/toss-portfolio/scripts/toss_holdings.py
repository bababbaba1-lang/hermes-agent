#!/usr/bin/env python3
"""
toss_holdings.py - Fetch your Toss Securities (토스증권) account holdings and
emit them as agent context for the Hermes Agent project.

Designed to be used as a Hermes `--script` injector:

    hermes cron create "10 8 * * 1-5" \
      "주입된 보유 포트폴리오를 분석하고 보유종목별 코멘트를 한국어로 작성." \
      --script ~/.hermes/scripts/toss_holdings.py \
      --skills "finance/stocks" \
      --deliver slack

The script's stdout becomes the agent's context. It prints a human-readable
portfolio summary (for the LLM to reason over) followed by a machine-readable
JSON block.

Zero external dependencies - Python stdlib only.

------------------------------------------------------------------------------
AUTH (fill in with your real Toss Securities API credentials)
------------------------------------------------------------------------------
Toss Securities does not expose a single public retail REST API; the exact
endpoints/scopes depend on the program you were granted access to (Toss
Securities Open API / partner API). This script is structured so you only have
to drop in three things, all via environment variables:

    TOSS_APP_KEY        - issued app key (a.k.a. client_id)
    TOSS_APP_SECRET     - issued app secret (a.k.a. client_secret)
    TOSS_ACCOUNT_NO     - the account number to query (optional if the token
                          is already scoped to one account)

Optionally, if you already hold a bearer token you can skip the OAuth step:

    TOSS_ACCESS_TOKEN   - a pre-issued OAuth access token

Then fill in the two TODO blocks below (token URL + holdings URL + the JSON
field names your account endpoint returns). Run with --mock first to verify
the whole Hermes pipeline before wiring real credentials.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants - REPLACE the two base URLs with your granted Toss API endpoints.
# ---------------------------------------------------------------------------

USER_AGENT = "Mozilla/5.0 (compatible; HermesAgent/1.0)"

# TODO: replace with the OAuth token endpoint from your Toss API docs.
TOSS_TOKEN_URL = os.environ.get(
    "TOSS_TOKEN_URL", "https://openapi.tossinvest.com/oauth2/token"
)
# TODO: replace with the account-balance / holdings endpoint from your docs.
TOSS_HOLDINGS_URL = os.environ.get(
    "TOSS_HOLDINGS_URL", "https://openapi.tossinvest.com/v1/account/balance"
)

MAX_RETRIES = 3
BACKOFF_BASE = 1.5  # seconds
TIMEOUT = 20  # seconds


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def _request(url, *, method="GET", headers=None, data=None):
    """Single HTTP request with retry + exponential backoff. Returns parsed JSON."""
    headers = dict(headers or {})
    headers.setdefault("User-Agent", USER_AGENT)
    headers.setdefault("Accept", "application/json")
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        else:
            body = data.encode("utf-8") if isinstance(data, str) else data

    last_err = None
    for attempt in range(MAX_RETRIES):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")
            except Exception:
                pass
            last_err = f"HTTP {e.code} for {url}: {detail[:300]}"
            # 4xx (except 429) won't fix themselves - stop early.
            if 400 <= e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = f"{type(e).__name__} for {url}: {e}"
        if attempt < MAX_RETRIES - 1:
            time.sleep(BACKOFF_BASE * (2**attempt))
    raise RuntimeError(last_err or f"request failed: {url}")


# ---------------------------------------------------------------------------
# Toss API
# ---------------------------------------------------------------------------


def get_access_token():
    """Return a bearer token. Prefers TOSS_ACCESS_TOKEN, else does OAuth."""
    token = os.environ.get("TOSS_ACCESS_TOKEN")
    if token:
        return token

    app_key = os.environ.get("TOSS_APP_KEY")
    app_secret = os.environ.get("TOSS_APP_SECRET")
    if not (app_key and app_secret):
        raise SystemExit(
            "Missing credentials: set TOSS_ACCESS_TOKEN, or both TOSS_APP_KEY "
            "and TOSS_APP_SECRET. (Run with --mock to test without credentials.)"
        )

    # ---- TODO: match your Toss API's token request shape. -----------------
    # Common OAuth2 client_credentials form; adjust field names if your docs
    # differ (some Korean broker APIs use appkey/appsecret/grant_type).
    payload = {
        "grant_type": "client_credentials",
        "appkey": app_key,
        "appsecret": app_secret,
    }
    resp = _request(TOSS_TOKEN_URL, method="POST", data=payload)
    token = resp.get("access_token") or resp.get("accessToken")
    if not token:
        raise RuntimeError(f"No access_token in token response: {resp}")
    return token


def fetch_holdings(token):
    """Fetch raw holdings JSON from the Toss account endpoint."""
    headers = {"Authorization": f"Bearer {token}"}
    account_no = os.environ.get("TOSS_ACCOUNT_NO")
    url = TOSS_HOLDINGS_URL
    if account_no:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}account={account_no}"
    return _request(url, headers=headers)


def normalize_holdings(raw):
    """
    Map the Toss response into a flat list of positions.

    TODO: adjust the field names below to match YOUR endpoint's JSON. The keys
    on the right (e.g. "ticker", "qty") are guesses - print the raw response
    once and rename accordingly.
    """
    # Many account endpoints nest the list under a key. Try common ones.
    items = (
        raw.get("holdings")
        or raw.get("positions")
        or raw.get("output")
        or raw.get("data")
        or (raw if isinstance(raw, list) else [])
    )
    positions = []
    for it in items:
        positions.append(
            {
                "symbol": it.get("ticker") or it.get("symbol") or it.get("pdno"),
                "name": it.get("name") or it.get("prdt_name"),
                "quantity": _num(it.get("qty") or it.get("quantity") or it.get("hldg_qty")),
                "avg_price": _num(it.get("avgPrice") or it.get("avg_price") or it.get("pchs_avg_pric")),
                "current_price": _num(it.get("price") or it.get("current_price") or it.get("prpr")),
                "market": it.get("market") or it.get("excg") or "KR",
            }
        )
    return [p for p in positions if p["symbol"]]


def _num(v):
    if v is None:
        return None
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Mock data (for testing the Hermes pipeline without real credentials)
# ---------------------------------------------------------------------------


def mock_holdings():
    return [
        {"symbol": "AAPL", "name": "Apple", "quantity": 10, "avg_price": 180.0, "current_price": 299.54, "market": "US"},
        {"symbol": "NVDA", "name": "NVIDIA", "quantity": 5, "avg_price": 120.0, "current_price": 208.77, "market": "US"},
        {"symbol": "005930", "name": "삼성전자", "quantity": 50, "avg_price": 68000.0, "current_price": 81000.0, "market": "KR"},
    ]


# ---------------------------------------------------------------------------
# Output - human-readable context + JSON block
# ---------------------------------------------------------------------------


def enrich(positions):
    for p in positions:
        q, avg, cur = p.get("quantity"), p.get("avg_price"), p.get("current_price")
        if q is not None and cur is not None:
            p["market_value"] = round(q * cur, 2)
        if q is not None and avg is not None and cur is not None and avg:
            p["pnl"] = round(q * (cur - avg), 2)
            p["pnl_pct"] = round((cur - avg) / avg * 100, 2)
    return positions


def render(positions):
    positions = enrich(positions)
    total_value = sum(p.get("market_value") or 0 for p in positions)
    total_pnl = sum(p.get("pnl") or 0 for p in positions)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = []
    lines.append(f"# 보유 포트폴리오 ({now})")
    lines.append(f"보유종목 {len(positions)}개 · 평가금액 합계 {total_value:,.0f} · 평가손익 {total_pnl:+,.0f}")
    lines.append("")
    for p in positions:
        mv = p.get("market_value")
        pct = p.get("pnl_pct")
        lines.append(
            f"- {p['symbol']} [{p['market']}] {p.get('name') or ''} "
            f"| 수량 {p.get('quantity')} | 평단 {p.get('avg_price')} | 현재가 {p.get('current_price')}"
            + (f" | 평가금액 {mv:,.0f}" if mv is not None else "")
            + (f" | 손익 {pct:+.2f}%" if pct is not None else "")
        )
    lines.append("")
    lines.append("본 데이터는 정보 제공용이며 투자 자문이 아닙니다.")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(
        {"as_of": now, "total_value": total_value, "total_pnl": total_pnl, "positions": positions},
        ensure_ascii=False, indent=2,
    ))
    lines.append("```")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Fetch Toss Securities holdings as agent context.")
    ap.add_argument("--mock", action="store_true", help="Use mock data (no credentials needed).")
    ap.add_argument("--raw", action="store_true", help="Print the raw API response and exit (for mapping fields).")
    args = ap.parse_args()

    if args.mock:
        print(render(mock_holdings()))
        return

    try:
        token = get_access_token()
        raw = fetch_holdings(token)
    except SystemExit:
        raise
    except Exception as e:
        # Fail loud but to stderr so the agent context isn't polluted.
        print(f"toss_holdings: ERROR fetching holdings: {e}", file=sys.stderr)
        sys.exit(1)

    if args.raw:
        print(json.dumps(raw, ensure_ascii=False, indent=2))
        return

    print(render(normalize_holdings(raw)))


if __name__ == "__main__":
    main()
