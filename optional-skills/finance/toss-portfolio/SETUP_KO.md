# 모닝 브리핑 + 포트폴리오 조언 셋업 가이드 (한국어)

스크린샷의 "박부장" 봇처럼, 매일 아침 Slack에 **시장 브리핑**과 **보유 포트폴리오 조언**을
띄우는 자동화를 만드는 방법입니다. 아래 명령은 **Hermes가 설치된 본인 컴퓨터/서버**에서
실행하세요. (네트워크가 차단된 클라우드 세션이 아니라 실제 환경에서)

---

## 0. 사전 준비

```bash
pip install hermes-agent
hermes setup            # 모델 API 키 등 기본 설정
```

## 1. Slack 연결

1. https://api.slack.com/apps 에서 앱 생성 → Bot Token(`xoxb-`)과 App Token(`xapp-`) 발급
2. 봇을 브리핑 받을 채널에 초대
3. Hermes의 `.env` (보통 `~/.hermes/.env`)에 추가:

```
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_HOME_CHANNEL=C0XXXXXXX   # 브리핑 받을 채널 ID (--deliver slack 의 기본 도착지)
```

> 채널 ID는 Slack에서 채널명 우클릭 → "채널 세부정보 보기" 하단에서 확인.

## 2. 주식 스킬 설치

```bash
hermes skill install finance/stocks          # 시장 데이터 (Yahoo, 무료)
hermes skill install finance/toss-portfolio  # 토스증권 보유내역 (선택)
```

## 3. 모닝 브리핑 등록 (토스 키 없이 바로 됨)

평일(월~금) 오전 8시, 시장/VIX/관심종목을 Slack으로:

```bash
hermes cron create "0 8 * * 1-5" \
  "오늘 시장 브리핑을 한국어로 작성. stocks 스킬로 VIX와 관심종목
   (JPM, AAPL, NVDA, GOOGL, AMZN, AVGO, UNH, JNJ) 현재가를 조회하고
   종목별로 간단 코멘트. 끝에 '본 결과는 정보 제공용이며 투자 자문이 아닙니다' 추가." \
  --skill finance/stocks \
  --name "모닝 브리핑" \
  --deliver slack
```

## 4. 보유 포트폴리오 조언 등록 (토스 API 연동 시)

먼저 `scripts/toss_holdings.py`를 `~/.hermes/scripts/`로 복사하고 토스 키를 `.env`에 설정
(자세한 건 `optional-skills/finance/toss-portfolio/SKILL.md` 참고). 그 다음:

```bash
hermes cron create "10 8 * * 1-5" \
  "주입된 보유 포트폴리오를 분석하고, 오늘의 거시 이벤트(FOMC 등)와 엮어
   보유종목별 코멘트를 한국어로 작성. 끝에 투자 자문 아님 면책 문구 추가." \
  --script ~/.hermes/scripts/toss_holdings.py \
  --skill finance/stocks \
  --name "보유 포트폴리오 조언" \
  --deliver slack
```

> 토스 키가 아직 없으면 `--script` 대신 `--mock`으로 먼저 테스트:
> `python3 ~/.hermes/scripts/toss_holdings.py --mock`

---

## 자주 쓰는 관리 명령

```bash
hermes cron list              # 등록된 작업 보기
hermes cron run <job_id>      # 지금 즉시 한 번 실행 (테스트용)
hermes cron pause <job_id>    # 일시정지
hermes cron resume <job_id>   # 재개
hermes cron remove <job_id>   # 삭제
```

## 메모

- `--skill`은 **반복** 사용입니다 (`--skill a --skill b`). `--skills "a,b"` 아님.
- `--deliver slack`은 `.env`의 `SLACK_HOME_CHANNEL`로 보냅니다. 특정 채널로 보내려면
  `--deliver slack:C0XXXXXXX` 형식도 가능.
- 스케줄은 cron 표현식(`0 8 * * 1-5`) 또는 사람이 읽는 형식(`every 1h`, `30m`) 둘 다 됩니다.
- 스케줄러가 돌고 있어야 작업이 실행됩니다: `hermes cron status`로 확인.
