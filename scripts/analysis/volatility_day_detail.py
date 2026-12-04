"""하루치 전수 확인: 선정 1단계 통과 종목 전체의 TR%평균(14)(전일 기준)과 당일 TR%.

    python -m analysis.volatility_day_detail                 # 최신 거래일
    python -m analysis.volatility_day_detail --day 20261203
    python -m analysis.volatility_day_detail --threshold 10  # 기준선 (기본 10%)
"""
from __future__ import annotations

import argparse

import pandas as pd

from analysis.volatility_prediction import build_panel
from chart_cache import trading_days
from html_report import Report, report_link
from strategies import box_breakout as bb
from telegram_bot import escape_html, link_html, send_message


def day_table(day: str, p: dict) -> pd.DataFrame:
    pan = build_panel(day, day, p)
    t = pan.sort_values("trp_mean14", ascending=False).reset_index(drop=True)
    t["당일 순위"] = t["tr_pct"].rank(ascending=False, method="min").astype(int)
    t.index = range(1, len(t) + 1)
    t.index.name = "순위"
    return t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default=None)
    ap.add_argument("--threshold", type=float, default=10.0)
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    p = bb.load_params()
    day = a.day or trading_days("분봉")[-1]
    th = a.threshold
    t = day_table(day, p)
    n = len(t)
    sel = t[t["trp_mean14"] >= th]
    med = t["tr_pct"].median()
    p90 = t["tr_pct"].quantile(0.9)

    out = pd.DataFrame({
        "종목코드": t["종목코드"], "종목명": t["종목명"],
        "TR%평균(14)": t["trp_mean14"], "ATR%(14)": t["atr_pct"],
        "당일 TR%": t["tr_pct"], "당일고가%": t["high_pct"], "당일 순위": t["당일 순위"],
        "판정": ["선정" if v >= th else "" for v in t["trp_mean14"]],
    }, index=t.index)

    stats = {
        "선정 종목수": len(sel),
        "선정 당일 TR% 평균": sel["tr_pct"].mean(), "미선정 당일 TR% 평균": t[t["trp_mean14"] < th]["tr_pct"].mean(),
        "선정 당일고가% 평균": sel["high_pct"].mean(), "미선정 당일고가% 평균": t[t["trp_mean14"] < th]["high_pct"].mean(),
        "선정 중 중앙값 초과%": (sel["tr_pct"] > med).mean() * 100,
        "선정 중 상위10% 비율%": (sel["tr_pct"] >= p90).mean() * 100,
        "선정 중 상위10% 개수": int((sel["tr_pct"] >= p90).sum()),
        "당일 상위10% 전체 개수": int((t["tr_pct"] >= p90).sum()),
    }
    print(f"{day} 대상 {n}종목, TR%평균(14) ≥ {th}%: {len(sel)}종목")
    print(pd.Series(stats).round(2).to_string())
    pd.set_option("display.width", 200, "display.max_rows", 30)
    print(out.round(2).head(25).to_string())

    if a.no_report:
        return
    d = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    r = Report("변동성 하루치 전수 확인",
               subtitle=f"매매일 {d} · 선정 1단계 통과 {n}종목 · TR%평균(14) 큰 순서 · 기준선 {th:g}%")
    r.cards({"대상 종목": f"{n}", f"선정 (≥{th:g}%)": f"{len(sel)}",
             "선정 당일 TR%": f"{stats['선정 당일 TR% 평균']:.1f}%",
             "미선정 당일 TR%": f"{stats['미선정 당일 TR% 평균']:.1f}%",
             "선정 당일고가%": f"{stats['선정 당일고가% 평균']:.1f}%",
             "미선정 당일고가%": f"{stats['미선정 당일고가% 평균']:.1f}%",
             "당일 중앙값": f"{med:.1f}%",
             "선정 중 중앙값 초과": f"{stats['선정 중 중앙값 초과%']:.0f}%"})
    r.notes([
        "<b>TR%평균(14)</b>: 전일 장마감까지 14일 동안 날마다 (TR ÷ 그날 전일종가 × 100)을 구해 평균 — 예측값",
        "<b>ATR%(14)</b>: 14일 TR(원) 평균 ÷ 전일 종가 × 100 — 현재 기준 (비교용)",
        "<b>당일 TR%</b>: 매매일 (max(고가, 전일종가) − min(저가, 전일종가)) ÷ 전일종가 × 100 — 실제값",
        "<b>당일고가%</b>: 매매일 (고가 − 전일종가) ÷ 전일종가 × 100 — 장중 최대 상승폭 (음수면 종일 전일종가 아래)",
        f"<b>당일 순위</b>: {n}종목 중 당일 TR% 순위 (1 = 그날 가장 많이 움직임)",
        f"<b>선정</b>: TR%평균(14) ≥ {th:g}% (강조 표시된 행). 당일 상위 10% 기준선은 {p90:.1f}%, "
        f"선정 {len(sel)}종목 중 {stats['선정 중 상위10% 개수']}개가 그 안에 듦",
    ], title="표 보는 법")
    r.table(out, title=f"전체 {n}종목", digits=2, highlight_rows=tuple(sel.index))
    path = r.save(f"변동성전수{day}")
    print(f"리포트: {path}")
    text = (f"✅ 변동성 하루치 전수 확인 ({d})\n"
            f"대상 {n}종목 중 TR%평균(14) ≥ {th:g}%: {len(sel)}종목\n"
            f"당일 TR% 선정 {stats['선정 당일 TR% 평균']:.1f}% vs 미선정 {stats['미선정 당일 TR% 평균']:.1f}%\n"
            f"당일고가% 선정 {stats['선정 당일고가% 평균']:.1f}% vs 미선정 {stats['미선정 당일고가% 평균']:.1f}%\n"
            f"선정 중 중앙값 초과 {stats['선정 중 중앙값 초과%']:.0f}%, 상위10% {stats['선정 중 상위10% 개수']}개")
    send_message(f"{escape_html(text)}\n\n📄 {link_html(report_link(path), path.name)}", html=True)


if __name__ == "__main__":
    main()
