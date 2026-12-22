# RSI 34 이하 디스코드 알림 봇

`QQQ` · `VOO` · `DIA` · `SOXX` · `EWY` 5종목의 **60분봉 · 240분봉 · 일봉 · 주봉 · 월봉** RSI(14)를
GitHub Actions로 **5분마다** 확인해서, 하나라도 **34.0 이하**에 닿으면 디스코드 채널로 알림을 보내는 봇입니다.
GitHub **Public 저장소**에서는 Actions 사용 시간이 무제한 무료라 크레딧이 들지 않습니다.

기존 Pickle 예약 작업(`scheduled-actions/📉-soxx-qqq-rsi-34-이하-알림/check.sh`)과 같은
Yahoo Finance 차트 데이터와 같은 RSI 계산식을 씁니다.

## 감시 규칙

| 항목 | 내용 |
|---|---|
| 종목 | `QQQ`(나스닥100) · `VOO`(S&P500) · `DIA`(다우존스) · `SOXX`(반도체 ETF) · `EWY`(한국 지수 ETF) |
| 봉 | 60분봉 · 240분봉(60분봉 4개 묶음) · 일봉 · 주봉 · 월봉 |
| 지표 | RSI(14), Wilder 방식 |
| 조건 | RSI ≤ 34.0 (터치 포함) |
| 중복 방지 | 한국 날짜(KST) 기준 같은 종목·봉은 **하루 1회만** 알림. 날짜가 바뀌면 초기화 |
| 데이터 | Yahoo Finance `https://query1.finance.yahoo.com/v8/finance/chart/{종목}?interval=...&range=...&includePrePost=true` — 60분봉·240분봉은 **프리·애프터마켓 봉 포함** 기준(일·주·월봉은 정규장 종가 그대로) |
| 주기 | GitHub Actions cron `*/5 * * * *` (UTC 기준 5분 간격) + 수동 실행(`workflow_dispatch`) |

## 파일

```
check.py                       RSI 계산 + 디스코드 웹후크 전송
.github/workflows/rsi-alert.yml  5분 간격 실행 워크플로
SETUP_GUIDE.md                 저장소 만들고 3분 만에 켜는 방법 (사장님용)
state/rsi_state.json           실행 중 자동 생성 (Actions cache로 보존, .gitignore 처리)
```

## 처음 켤 때 필요한 것 (3가지)

1. **저장소를 Public으로** 만든다 (예: `rsi-discord-alert`).
2. 저장소 → **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `DISCORD_WEBHOOK_URL`
   - Secret: 디스코드 채널의 웹후크 주소 (`https://discord.com/api/webhooks/...`)
   - 웹후크 주소는 코드·커밋·README 어디에도 적지 않는다. Secret에만 넣는다.
3. **Actions** 탭 → `RSI Discord Alert` → **Run workflow** 로 한 번 실행.
   - `test` 칸에 체크하고 실행하면 현재 5종목 RSI 스냅샷이 담긴 테스트 메시지를 보낸다.
   - 체크 없이 실행하면 실제 감시 1회 (새로 34 이하가 된 종목이 있을 때만 알림).

자세한 순서는 [SETUP_GUIDE.md](SETUP_GUIDE.md) 참고.

## 동작 방식

- `check.py`가 5종목 × 5봉 = 25개 RSI를 계산하고(60분봉·240분봉은 프리·애프터마켓 봉 포함), `state/rsi_state.json`의 `alerted_dates`에 없는
  항목 중 RSI ≤ 34.0 이면 한 통의 디스코드 임베드(종목·봉·RSI·현재가)로 알림을 보낸 뒤 기록에 남긴다.
- 상태 파일은 `actions/cache` (키 `rsi-state-<run_id>`, restore-keys `rsi-state-`)로 실행마다 복원·저장한다.
- 디스코드 전송에 실패하면 상태를 저장하지 않고 워크플로가 실패(빨간불)로 끝나므로, 다음 실행(5분 뒤)에서 다시 시도한다.
- 실행 로그의 Summary(작업 요약)에 25개 RSI 표가 남는다.
- GitHub은 **60일 동안 저장소 활동이 없으면** 예약 워크플로를 자동으로 끄기 때문에,
  매주 월요일 09:00 KST 실행에서 `.keepalive` 파일을 자동 커밋해 계속 켜져 있게 한다.
  (이 커밋이 실패하면 Settings → Actions → General → Workflow permissions를
  `Read and write permissions`로 바꿔 주면 된다.)

## 참고

- GitHub Actions 예약 실행은 서버 부하에 따라 실제 실행 시각이 몇 분 늦어질 수 있다 (5분 간격이 5~15분이 될 수 있음).
- 웹후크 주소가 새어 나가면 디스코드 채널 설정에서 웹후크를 삭제하고 새로 만들어 Secret 값만 바꾸면 된다.

## 로컬(PC)에서 직접 실행하기

GitHub 없이 PC에서 돌리고 싶을 때:

```bash
# 테스트 메시지 1건
DISCORD_WEBHOOK_URL='https://discord.com/api/webhooks/...' python3 check.py --test

# 감시 1회
DISCORD_WEBHOOK_URL='https://discord.com/api/webhooks/...' python3 check.py

# 전송 없이 현재 RSI만 보기
python3 check.py --dry-run
```

Windows 명령 프롬프트:

```bat
set DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
python check.py --test
python check.py
```

5분마다 반복하려면 `local/run_local.bat`(Windows) 또는 `local/run_local.sh`(Mac/Linux)를 실행한다.
웹후크 주소는 스크립트 파일이 아니라 PC 환경변수에만 넣는다.
