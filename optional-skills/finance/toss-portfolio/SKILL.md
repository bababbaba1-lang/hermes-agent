---
name: toss-portfolio
description: Fetch Toss Securities (토스증권) account holdings as agent context for portfolio briefings.
version: 0.1.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Stocks, Finance, Portfolio, Toss, 토스증권, Investing]
    category: finance
    related_skills: [stocks, dcf-model, comps-analysis]
---

# Toss Portfolio Skill

Pulls your **Toss Securities (토스증권)** account holdings and emits them as
agent context — a human-readable portfolio summary plus a JSON block. Built to
power a daily "보유 포트폴리오 조언" automation: the script fetches the
mechanical data, the agent reasons over it. Python stdlib only — no pip
installs.

## When to Use

- Daily / scheduled portfolio review on your real Toss holdings
- "보유종목별 코멘트", rebalancing ideas, macro-event impact on your positions
- Any automation where the agent needs to know *what you actually hold*

## Prerequisites

Toss Securities Open API access (app key + secret, or a pre-issued token).
Toss has no single public retail REST API; the exact endpoints depend on the
program you were granted. You provide credentials and endpoints via env vars:

```
TOSS_APP_KEY=...          # issued app key (client_id)
TOSS_APP_SECRET=...       # issued app secret (client_secret)
TOSS_ACCOUNT_NO=...       # account to query (optional)
# OR, if you already have a bearer token:
TOSS_ACCESS_TOKEN=...
# Override endpoints if your docs differ:
TOSS_TOKEN_URL=https://openapi.tossinvest.com/oauth2/token
TOSS_HOLDINGS_URL=https://openapi.tossinvest.com/v1/account/balance
```

> ⚠️ The default URLs and JSON field names are **placeholders**. Two TODO blocks
> in `scripts/toss_holdings.py` (the token request shape and
> `normalize_holdings`) must be matched to your real Toss API docs. Use `--raw`
> to dump the actual response, then rename fields accordingly.

## How to Run

```
SCRIPT=~/.hermes/skills/finance/toss-portfolio/scripts/toss_holdings.py

python3 $SCRIPT --mock     # test the pipeline with fake holdings, no creds
python3 $SCRIPT --raw      # dump raw API response (for field mapping)
python3 $SCRIPT            # real holdings -> context + JSON on stdout
```

## Wire It Into a Daily Briefing

```bash
hermes cron create "10 8 * * 1-5" \
  "주입된 보유 포트폴리오를 분석하고, 오늘의 거시 이벤트(FOMC 등)와 엮어 \
   보유종목별 코멘트를 한국어로 작성. 끝에 투자자문 아님 면책 문구 추가." \
  --script ~/.hermes/skills/finance/toss-portfolio/scripts/toss_holdings.py \
  --skills "finance/stocks" \
  --name "보유 포트폴리오 조언" \
  --deliver slack
```

Pair it with a `finance/stocks` morning briefing for the full "박부장"-style
setup: market/VIX/screening at 08:00, portfolio advice at 08:10.

## Output

`stdout` is what the agent reads:

1. A Korean summary header (보유종목 수, 평가금액 합계, 평가손익)
2. One line per position (수량 / 평단 / 현재가 / 평가금액 / 손익%)
3. A disclaimer line
4. A fenced ```json``` block with the structured positions

Errors go to `stderr` so they never pollute the agent context.

## Notes

- Read-only: this skill never places orders.
- `--mock` returns AAPL / NVDA / 삼성전자 sample positions so you can verify the
  whole Hermes → Slack delivery path before touching real credentials.
- Not investment advice; for information only.
