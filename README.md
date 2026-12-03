# stock_claude

주식 차트 분석 / 자동매매 프로그램.

## 폴더 구조

```
stock_claude/
├── scripts/        파이썬 코드
│   ├── settings.py     config 폴더 설정값/비밀값 읽기
│   ├── chart_cache/    차트 데이터 캐시
│   └── telegram_bot/   텔레그램 알림
├── config/         설정값, API 키
│   ├── settings.json          일반 설정 (원본 데이터 경로, 텔레그램 on/off 등)
│   ├── secrets.example.json   API 키 템플릿
│   └── secrets.json           실제 API 키·텔레그램 토큰·기본 경로 (git 제외)
├── cache/          캐시 파일 (자동 생성)
└── .venv/          파이썬 가상환경
```

## 환경

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
echo "$PWD/scripts" > .venv/lib/python3.13/site-packages/stock_claude_scripts.pth   # scripts 폴더를 import 경로에 등록
cp config/secrets.example.json config/secrets.json   # 값 채우기
```

## 경로 설정

PC마다 다른 경로는 `config/secrets.json`(git 제외)의 `paths`에만 둔다.

```json
"paths": { "chart_source_dir": "/Volumes/외장SSD이름/.../데이터/차트수집" }
```

`config/settings.json`의 상대경로(`cache` 등)는 프로젝트 폴더(stock_claude) 기준이다.

## 차트 데이터 캐시 (`chart_cache`)

원본 SQLite 차트 DB를 Parquet 캐시(`cache/`)로 변환해서 빠르게 읽는다.

- 원본: `secrets.json`의 `paths.chart_source_dir` (매일 데이터가 쌓이는 bbTrader_claude 차트수집 폴더)
- 2017-11 ~ 2025-07 과거 데이터는 예전 백업(spTraderV2)에서 한 번 변환해 캐시에 넣어 두었다.
  백업 폴더는 더 이상 읽지 않으며, 원본에서 사라진 날짜도 캐시에는 그대로 남는다.
  **`cache/` 폴더를 지우면 과거 데이터는 최신 폴더만으로는 복구되지 않으니 주의** (백업 폴더에서 다시 변환해야 함).
- 캐시: `cache/일봉/YYYYMM.parquet`, `cache/분봉/YYYY/YYYYMMDD.parquet`, `cache/manifest.json`
- **하루 첫 실행 때** 원본 DB 파일의 변경(mtime/size)을 확인하고, 새로 생기거나 행수가 바뀐 테이블만 다시 변환
- 원본 폴더가 연결돼 있지 않으면 건너뛰고 기존 캐시를 그대로 사용

### 명령줄

```bash
.venv/bin/python -m chart_cache            # 오늘 첫 실행이면 최신화
.venv/bin/python -m chart_cache --force    # 오늘 이미 확인했어도 다시 확인 (장 마감 후 당일 데이터 반영 등)
.venv/bin/python -m chart_cache --status   # 캐시 현황
```

### 코드에서 사용

```python
from chart_cache import load_daily, load_minute, trading_days, update_cache

daily = load_daily("20250101", "20251231", codes=["005930"])          # 일봉
minute = load_minute("20261201", codes="005930", add_datetime=True)   # 분봉 하루치
minute = load_minute("20261101", "20261130", codes=["005930", "000660"])
days = trading_days()                                                  # 분봉 거래일 목록
```

데이터 로딩 함수는 호출될 때 자동으로 "오늘 첫 실행이면 최신화"를 수행한다 (`auto_update=False`로 끌 수 있음).

컬럼
- 일봉: 일자(datetime), 종목코드, 종목명, 시가, 고가, 저가, 종가, 거래량, 거래대금(백만)
- 분봉: 일자(datetime), 종목코드, 종목명, 시간("HH:MM:SS"), 시가, 고가, 저가, 종가, 거래량 (+ 일시 옵션)

## 텔레그램 알림 (`telegram_bot`)

1. 텔레그램에서 **@BotFather** → `/newbot` → 봇 이름 입력 → 토큰 받기
2. `config/secrets.json`의 `telegram.bot_token`에 토큰 입력
3. 만든 봇과 대화방을 열고 아무 메시지나 보낸 뒤 chat_id 확인:
   ```bash
   .venv/bin/python -m telegram_bot --find-chat-id
   ```
4. 나온 숫자를 `telegram.chat_id`에 입력하고 테스트:
   ```bash
   .venv/bin/python -m telegram_bot --test
   ```

코드에서 사용:

```python
from telegram_bot import send_message, send_photo, send_document

send_message("매수 체결: 005930 10주 @ 71,000")
send_photo("chart.png", caption="005930 일봉")
send_document("trades.csv")
```

- 전송에 실패해도 예외 없이 `False`를 반환 (알림 때문에 매매가 멈추지 않도록)
- `config/settings.json`의 `telegram.enabled`를 `false`로 하면 전송하지 않음
