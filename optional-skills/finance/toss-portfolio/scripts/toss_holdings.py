#!/usr/bin/env python3
"""
toss_holdings.py - Fetch your Toss Securities (토스증권) account holdings via
the official Open API and emit them as agent context for the Hermes Agent
project.

Designed as a Hermes `--script` injector for a daily "보유 포트폴리오 조언"
cron job: its stdout (a Korean portfolio summary + JSON) is injected into the
agent's prompt, and the agent writes the advice.

Official API (https://openapi.tossinvest.com), spec v1.1.5:
  1. POST /oauth2/token        - OAuth2 client_credentials -> access_token
  2. GET  /api/v1/accounts     - account list -> accountSeq
  3. GET  /api/v1/holdings     - holdings (needs X-Tossinvest-Account header)

Zero external dependencies - Python stdlib only.

------------------------------------------------------------------------------
CREDENTIALS (set in ~/.hermes/.env)
------------------------------------------------------------------------------
  TOSS_APP_KEY        - issued API Key   (client_id,  tsck_live_...)
  TOSS_APP_SECRET     - issued Secret Key (client_secret, tssk_live_...)
  TOSS_ACCOUNT_SEQ    - optional. Override the accountSeq instead of
                        auto-selecting the first BROKERAGE account.

NOTE: Toss enforces an IP allowlist on the API key. Requests must come from an
allowed IP (register it in WTS -> 설정 -> Open API -> 허용 IP 관리). When you
move this to a VPS, add that server's IP there too.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

BASE = os.environ.get("TOSS_API_BASE", "https://openapi.tossinvest.com")
TOKEN_URL = BASE + "/oauth2/token"
ACCOUNTS_URL = BASE + "/api/v1/accounts"
HOLDINGS_URL = BASE + "/api/v1/holdings"
KST = timezone(timedelta(hours=9))

MAX_RETRIES = 3
BACKOFF_BASE = 1.5
TIMEOUT = 20
USER_AGENT = "HermesAgent/1.0 (+toss-portfolio)"


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _request(url, *, method="GET", headers=None, form=None):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", USER_AGENT)
    headers.setdefault("Accept", "application/json")
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    last = None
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
            last = f"HTTP {e.code} for {url}: {detail[:400]}"
            if 400 <= e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = f"{type(e).__name__} for {url}: {e}"
        if attempt < MAX_RETRIES - 1:
            time.sleep(BACKOFF_BASE * (2 ** attempt))
    raise RuntimeError(last or f"request failed: {url}")


# ---------------------------------------------------------------------------
# Toss API
# ---------------------------------------------------------------------------


def _load_dotenv():
    """Populate missing env vars from ~/.hermes/.env so the script also works
    when run standalone (hermes loads it automatically; plain `python` does not)."""
    path = os.path.join(os.path.expanduser("~"), ".hermes", ".env")
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key, val = key.strip(), val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except OSError:
        pass


def get_access_token():
    cid = os.environ.get("TOSS_APP_KEY")
    secret = os.environ.get("TOSS_APP_SECRET")
    if not (cid and secret):
        raise SystemExit(
            "Missing credentials: set TOSS_APP_KEY and TOSS_APP_SECRET in "
            "~/.hermes/.env. (Run with --mock to test without credentials.)"
        )
    resp = _request(TOKEN_URL, method="POST", form={
        "grant_type": "client_credentials",
        "client_id": cid,
        "client_secret": secret,
    })
    token = resp.get("access_token")
    if not token:
        raise RuntimeError(f"No access_token in response: {resp}")
    return token


def get_account_seq(token):
    override = os.environ.get("TOSS_ACCOUNT_SEQ")
    if override:
        return override
    resp = _request(ACCOUNTS_URL, headers={"Authorization": f"Bearer {token}"})
    accounts = resp.get("result") or []
    if not accounts:
        raise RuntimeError("No accounts returned (result is empty).")
    # Prefer BROKERAGE; fall back to the first account.
    for a in accounts:
        if a.get("accountType") == "BROKERAGE":
            return a.get("accountSeq")
    return accounts[0].get("accountSeq")


def get_holdings(token, account_seq):
    return _request(HOLDINGS_URL, headers={
        "Authorization": f"Bearer {token}",
        "X-Tossinvest-Account": str(account_seq),
    })


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _f(v):
    if v is None:
        return None
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _money(v, currency):
    n = _f(v)
    if n is None:
        return "-"
    if currency == "USD":
        return f"${n:,.2f}"
    return f"{n:,.0f}원"


def _pct(rate):
    n = _f(rate)
    return f"{n * 100:+.2f}%" if n is not None else "?%"


# ---------------------------------------------------------------------------
# Mock (for testing the pipeline without credentials / IP allowlist)
# ---------------------------------------------------------------------------


def mock_overview():
    return {
        "totalPurchaseAmount": {"krw": "6500000", "usd": None},
        "marketValue": {"amount": {"krw": "7200000", "usd": None}},
        "profitLoss": {"amount": {"krw": "700000", "usd": None}, "rate": "0.1077"},
        "dailyProfitLoss": {"amount": {"krw": "100000", "usd": None}, "rate": "0.0141"},
        "items": [
            {"symbol": "005930", "name": "삼성전자", "marketCountry": "KR",
             "currency": "KRW", "quantity": "100", "lastPrice": "72000",
             "averagePurchasePrice": "65000",
             "marketValue": {"amount": "7200000"},
             "profitLoss": {"amount": "700000", "rate": "0.1077"},
             "dailyProfitLoss": {"amount": "100000", "rate": "0.0141"}},
        ],
    }


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------


def render(overview):
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    items = overview.get("items") or []

    pl = overview.get("profitLoss") or {}
    daily = overview.get("dailyProfitLoss") or {}
    mv = (overview.get("marketValue") or {}).get("amount") or {}
    tot_krw = _f(mv.get("krw"))
    tot_usd = _f(mv.get("usd"))

    lines = [f"보유 포트폴리오 ({now})", ""]
    val_bits = []
    if tot_krw:
        val_bits.append(f"{tot_krw:,.0f}원")
    if tot_usd:
        val_bits.append(f"${tot_usd:,.2f}")
    lines.append("총 평가금액: " + (" + ".join(val_bits) if val_bits else "-"))
    lines.append(
        f"총 평가손익: {_money((pl.get('amount') or {}).get('krw'), 'KRW')} "
        f"({_pct(pl.get('rate'))}) · 일간 {_pct(daily.get('rate'))}"
    )
    lines.append(f"보유종목 수: {len(items)}")
    lines.append("")
    lines.append("보유종목 상세:")
    for it in items:
        cur = it.get("currency", "KRW")
        ipl = it.get("profitLoss") or {}
        idaily = it.get("dailyProfitLoss") or {}
        imv = (it.get("marketValue") or {}).get("amount")
        lines.append(
            f"- {it.get('name')}({it.get('symbol')}) [{it.get('marketCountry')}] "
            f"{_f(it.get('quantity')):g}주 | 평단 {_money(it.get('averagePurchasePrice'), cur)} "
            f"| 현재가 {_money(it.get('lastPrice'), cur)} "
            f"| 평가 {_money(imv, cur)} "
            f"| 손익 {_money(ipl.get('amount'), cur)} ({_pct(ipl.get('rate'))}) "
            f"| 일간 {_pct(idaily.get('rate'))}"
        )
    lines.append("")
    lines.append("본 데이터는 정보 제공용이며 투자 자문이 아닙니다.")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps({"as_of": now, "overview": overview}, ensure_ascii=False, indent=2))
    lines.append("```")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Fetch Toss Securities holdings.")
    ap.add_argument("--mock", action="store_true", help="Use mock data (no creds).")
    ap.add_argument("--raw", action="store_true", help="Print raw holdings JSON and exit.")
    args = ap.parse_args()

    if args.mock:
        print(render(mock_overview()))
        return

    _load_dotenv()
    try:
        token = get_access_token()
        account_seq = get_account_seq(token)
        resp = get_holdings(token, account_seq)
    except SystemExit:
        raise
    except Exception as e:
        print(f"toss_holdings: ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    if args.raw:
        print(json.dumps(resp, ensure_ascii=False, indent=2))
        return

    print(render(resp.get("result") or {}))


if __name__ == "__main__":
    main()
