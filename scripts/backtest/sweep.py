"""파라미터 조합별 백테스트 비교.

    (기본 최근 3개월, --all 전체 기간, --start/--end 직접 지정)
    python -m backtest.sweep --case "exit.trail_atr_mult=2" --case "exit.trail_atr_mult=4" ...
    한 --case 안에 여러 파라미터는 공백으로 구분: --case "exit.atr_source=daily exit.trail_atr_mult=1"

결과: results/box_breakout/sweep_<실행시각>.csv + HTML 리포트 + 텔레그램 알림 (--no-report 로 생략)
    --title "트레일 폭 비교" 로 리포트 제목 지정, --label 로 조합별 이름 지정 (--case 와 같은 순서)
"""
from __future__ import annotations

import argparse
import datetime as dt

import pandas as pd

from backtest.box_breakout_bt import RESULTS_DIR, add_period_args, resolve_period, run
from backtest.report import portfolio, trade_stats
from strategies import box_breakout as bb


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", action="append", required=True)
    add_period_args(ap)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--title", default="파라미터 비교")
    ap.add_argument("--label", action="append", default=[], help="조합 이름 (--case 순서대로)")
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    labels = a.label + a.case[len(a.label):]
    start, end = resolve_period(a)

    rows, curves = [], {}
    for case, label in zip(a.case, labels):
        ov = dict(kv.split("=", 1) for kv in case.split())
        trades, daily, _ = run(start, end, ov, a.workers, save=False, verbose=False)
        ts, pf = trade_stats(trades), portfolio(daily)
        reasons = trades["매도사유"].value_counts(normalize=True).mul(100) if len(trades) else {}
        curves[label] = daily
        row = {"조합": label, "일평균 대상": daily["후보"].mean(), "일평균 박스권": daily["박스"].mean(),
               "일평균 매수": daily["매수"].mean(), **{k: ts.get(k) for k in ["거래수", "승률%", "평균수익률%", "평균이익%", "평균손실%",
                                                     "Profit Factor", "평균보유봉수"]},
               **{k: pf.get(k) for k in ["누적수익률%", "연환산(CAGR)%", "MDD%", "샤프(연)", "거래일수"]},
               **{f"{r}%": reasons.get(r, 0.0) for r in ["트레일", "손절", "장마감"]}}
        rows.append(row)
        print(f"[완료] {label}: 거래 {row['거래수']}, 평균 {row['평균수익률%']:.2f}%, 누적 {row['누적수익률%']:.1f}%",
              flush=True)

    df = pd.DataFrame(rows).set_index("조합")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"sweep_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    df.to_csv(out, encoding="utf-8-sig")
    pd.set_option("display.width", 250)
    print("\n" + df.round(2).to_string())
    print(f"\n저장: {out}")
    if not a.no_report:
        from backtest.box_breakout_html import sweep_report
        path = sweep_report(df, curves, bb.load_params(), a.title)
        print(f"리포트: {path}")


if __name__ == "__main__":
    main()
