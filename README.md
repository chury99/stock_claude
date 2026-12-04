# stock_claude

주식 차트 분석 / 자동매매 프로그램.

## 폴더 구조

```
stock_claude/
├── scripts/        파이썬 코드
│   ├── settings.py     config 폴더 설정값/비밀값 읽기
│   ├── chart_cache/    차트 데이터 캐시
│   ├── telegram_bot/   텔레그램 알림
│   ├── strategies/     매매 전략 (box_breakout: 박스권 돌파)
│   ├── backtest/       백테스트 실행기·비교 실행기·리포트
│   ├── analysis/       전략 구성 요소 검증 (종목 선정 변동성 예측력 등)
│   └── html_report/    HTML 리포트 공통 양식
├── config/         설정값, API 키
│   ├── settings.json              일반 설정 (캐시, 텔레그램 on/off 등)
│   ├── strategy_box_breakout.json 박스권 돌파 전략 파라미터
│   ├── secrets.example.json       API 키 템플릿
│   └── secrets.json               실제 API 키·텔레그램 토큰·경로 (git 제외)
├── cache/          캐시 파일 (자동 생성, git 제외)
├── results/        백테스트 결과 CSV (git 제외)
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
"paths": {
  "chart_source_dir": "/Volumes/외장SSD이름/.../데이터/차트수집",
  "report_dir": "/리포트를/저장할/폴더",
  "report_url": "http://웹서버주소/리포트폴더"
}
```

- `chart_source_dir`: 원본 차트 DB 폴더
- `report_dir`: HTML 리포트 저장 폴더 / `report_url`: 그 폴더를 웹에서 여는 주소 (텔레그램 링크용)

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

## 박스권 돌파 전략 (`strategies/box_breakout`)

파라미터: `config/strategy_box_breakout.json`

### 1) 대상 종목 선정

매매일 **전날 장 마감까지의 일봉**만 사용한다 (당일 정보 사용 안 함).

| 단계 | 조건 |
|---|---|
| 0 | 전일 일봉 전체 (코스피·코스닥·ETF 등) |
| 1 | 종목명으로 ETF·ETN·스팩 등 제외 (`exclude_name_keywords`) |
| 2 | TR%평균(14) 계산 가능 = 14거래일 이상 거래 (신규 상장 제외) |
| 3 | 전일 종가 1,000원 이상 |
| 4 | 최근 20일 평균 거래대금 50억 원 이상 |
| 5 | TR%평균(14) 10% 이상 전부 선정 (개수 제한 없음, `min_metric` 10 / `top_n` 0) |

- TR = max(고가, 전일 종가) − min(저가, 전일 종가)
- **TR% = TR ÷ 그날 전일 종가 × 100**, **TR%평균(14) = 최근 14일 TR%의 단순평균**
  (예전 기준 ATR% = 14일 TR(원) 평균 ÷ 전일 종가 보다 당일 변동성 예측이 좋아서 변경, `metric` "trp_mean")
- 하루 대상 종목 수는 날마다 다름 (최근 3개월 평균 약 83종목). 포트폴리오는 자금을 20칸(`portfolio.slots`)으로 나눠 매수 1건당 1칸 사용 가정
- 매매일에 거래가 없거나(거래정지 등) 직전 2일 분봉이 없는 종목은 매매에서 빠진다

예시: 2026-12-03 매매일 (2026-12-02 장 마감 기준)

| 단계 | 조건 | 남은 종목 |
|---|---|---|
| 0 | 전일 일봉 전체 | 4,324 |
| 1 | ETF·ETN·스팩 등 종목명 제외 | 2,742 |
| 2 | TR%평균(14) 계산 가능 (14거래일 이상 거래) | 2,735 |
| 3 | 전일 종가 1,000원 이상 | 2,615 |
| 4 | 20일 평균 거래대금 50억 원 이상 | 391 |
| 5 | TR%평균(14) 10% 이상 선정 | 121 (1위 한진칼우 21.0%) |

코드에서 단계별 남은 종목 수: `strategies.box_breakout.selection_funnel(전일지표, 파라미터)`

### 2) 박스권 (피벗 기반 지지·저항 구간, `box.method` "pivot")

직전 2거래일 3분봉만 사용한다 (당일 데이터 사용 안 함).

| 단계 | 내용 | 설정 |
|---|---|---|
| 1 | 피벗 고점 = 좌우 3봉보다 높은 봉, 피벗 저점 = 좌우 3봉보다 낮은 봉 | `pivot_bars` 3 |
| 2 | 가격 차이가 1×ATR(직전 2일 3분봉 TR 평균) 안인 피벗끼리 한 구간(띠)으로 묶음 | `zone_atr_mult` 1.0 |
| 3 | 터치 2회 이상(서로 5봉 = 15분 이상 떨어짐) 구간만 사용 | `min_touches` 2, `touch_gap_bars` 5 |
| 4 | 저항 구간: 첫 터치 이후 종가가 윗단을 넘은 적 없음 / 지지 구간: 첫 터치 이후 종가가 아랫단 밑으로 간 적 없음 | |
| 5 | **지지→저항**: 마지막 종가가 지지 구간 아래로 이탈해 있고 이탈 후 윗단을 되찾은 적 없으면, 그 지지 구간도 저항 후보 | `flip_support` true |
| 6 | 마지막 종가 바로 위의 저항 구간, 바로 아래의 지지 구간 선택 (지지→저항인데 지지 구간이 없으면 이탈 후 최저가를 지지로) | `require_support` true |
| 7 | 박스 폭 = (저항 윗단 − 지지 아랫단) ÷ 지지 아랫단 × 100 이 **4% 이상 10% 이하** | `min_width_pct` 4, `max_width_pct` 10 |

- **매수 기준선 = 저항 구간 윗단** (꼬리까지 확실히 넘어야 돌파)
- 최소 폭 4%: 좁은 박스일수록 성과가 나빠서 추가 (최근 3개월 거래당 폭 ≤1% −0.92% … >5% −0.24%).
  0·2·3·4·5% 비교에서 4% 이후 개선이 거의 없어 4%로 고정
- 예전 방식(기간 최고가 = 저항, 최저가 = 지지, 최고가 ±1% 터치 2회)은 `box.method` "range"로 쓸 수 있음

### 3) ~ 5) 매수·매도

- 매수: 3분봉 완성 시 종가가 저항선 돌파 → 그 종가로 매수 (09:03~15:00, 종목당 하루 1회)
- 매도: 매수 후 고가 − 2×ATR(3분봉, 14개 단순이동평균) 이하로 종가 마감 시 트레일 매도 /
  매수가 −3% 이하 손절 / 그 외 15:30 종가 청산 (오버나잇 없음)
- 장중 지지→저항 매수(`entry.intraday_flip`, 기본 꺼짐): 당일 지지 구간 아래로 종가 마감한 뒤 지지 구간 윗단을 종가로
  다시 넘으면 매수. 최근 3개월 거래당 −0.24% → −0.31%로 나빠져 쓰지 않음 (새로 생긴 매수 235건 중 179건 손실)

### 백테스트

```bash
.venv/bin/python -m backtest.box_breakout_bt                          # 최근 3개월 (기본)
.venv/bin/python -m backtest.box_breakout_bt --all                    # 전체 기간
.venv/bin/python -m backtest.box_breakout_bt --set box.max_width_pct=8
.venv/bin/python -m backtest.sweep --title "비교 제목" --case "exit.stop_loss_pct=2" --case "exit.stop_loss_pct=4"
```

끝나면 HTML 리포트를 `secrets.json`의 `paths.report_dir`에 저장하고, 텔레그램으로 요약과 리포트 링크를 보낸다 (`--no-report`로 생략).

리포트 구성: 핵심 지표 카드(누적·MDD·승률·일평균 대상 종목 등) → 전략 규칙 → 누적 수익률 →
일별 대상 종목 수·일별 매매 종목 수·일별 최대 동시 보유 종목 수 그래프 → 연도별·매도 사유별·거래 통계 → 거래 내역 → 거래 예시 차트(3분봉)

텔레그램 요약 형식 (3줄 + 리포트 링크, 파일 첨부 없음):

```
총거래 N건, 일평균 N건, 승률 N%
거래당 N%, 수익 N%, 손실 N%
누적 N%, MDD N%
```

## 분석 (`analysis`)

```bash
.venv/bin/python -m analysis.volatility_prediction                   # 선정 지표의 당일 변동성 예측력 (최근 3개월)
.venv/bin/python -m analysis.volatility_day_detail --day 20261203    # 하루치 전수 표 (TR%평균(14)·당일 TR%·당일고가%)
.venv/bin/python -m analysis.box_method_compare                      # 박스권 방식(기존 vs 피벗) 같은 종목·같은 날 차트 비교
.venv/bin/python -m analysis.intraday_flip_compare                   # 장중 지지→저항 추가 전후, 나빠진 매매 차트 비교
```

- 선정 1단계(종목명 → 지표 계산 가능 → 가격 → 거래대금) 통과 종목 전체로 검증
- 최근 3개월 결과: TR%평균(14)와 당일 TR%의 순위상관 0.64 (ATR%(14)는 0.60) → 선정 지표로 채택

## HTML 리포트 (`html_report`)

- 파일 이름: `YYYYMMDD_HHMM_저항돌파_<버전>.html` (전략 백테스트 기본 리포트)
- 버전업 없이 만드는 리포트(비교·분석): `YYYYMMDD_HHMM_저항돌파_<버전>_<내용>.html`
  (예: `..._v3_트레일폭비교.html`, `..._v3_변동성전수20261203.html`)
- 코드: `Report.save()` / `Report.save("내용")`
- 버전은 `html_report.REPORT_VERSION`. 리포트 구성이나 전략 기준을 바꾸면 올리고 이력을 한 줄 추가

| 버전 | 변경 |
|---|---|
| v1 | 거래 예시 차트 (3분봉 캔들, 저항선·지지선·매수·매도·트레일·손절선) |
| v2 | 트레일 선(고가 − 2ATR)을 매수~매도 전 구간에 표시, 파일 이름에서 '백테스트' 제거 |
| v3 | 종목 선정을 TR%평균(14) ≥ 10%로 변경, 일별 대상·매매 종목 수 그래프, 파일 이름 `저항돌파` 형식 |
| v4 | 박스권을 피벗 기반 지지·저항 구간으로 판단, 차트에 구간 띠·피벗(●) 표시 |
| v5 | 지지 이탈 시 지지 구간을 저항으로(지지→저항), 저항 종류별 성과 표, 박스 폭 최소 4% |

## 현재 검증 결과 (최근 3개월 2026-09-04 ~ 2026-12-03, 리포트 v5)

| 단계 | 거래수 | 승률 | 거래당 | 누적 / MDD |
|---|---|---|---|---|
| v3 기존 박스 (최고가·최저가) | 173 | 24.3% | −0.79% | −6.6% / −6.3% |
| v4 피벗 구간 | 1,473 | 28.4% | −0.43% | (하루 20칸 초과로 왜곡) |
| v5 + 지지→저항 + 최소 폭 4% | 801 | 33.0% | −0.24% | −9.3% / −12.1% |

남은 과제: 장 시작 갭 상승·급등봉 매수 처리, 동시 보유 20종목 제한(동시 보유 20 초과일 5일, 하루 매수 20건 초과일 11일)
