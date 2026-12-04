"""종목 선정 기준(전일 ATR%)의 변동성 예측력 검증.

선정 1단계(종목명 제외 → ATR 계산 가능 → 가격 → 거래대금)를 통과한 종목 전체를 대상으로,
매일 '전일까지의 예측 지표' 순위가 '당일 실제 변동성' 순위와 얼마나 맞는지 본다.

    python -m analysis.volatility_prediction            # 최근 3개월
    python -m analysis.volatility_prediction --all      # 전체 기간

실제 변동성
  당일 TR%      = max(고가, 전일종가) − min(저가, 전일종가)  ÷ 전일종가 × 100  (갭 포함)
  장중 변동폭%  = (고가 − 저가) ÷ 전일종가 × 100

예측 지표 (모두 전일 장마감 기준)
  ATR%(14)      = 14일 TR 평균(원) ÷ 전일 종가  ← 현재 전략 기준
  TR% 평균(14)  = 날마다 TR ÷ 그날 전일종가 로 % 환산 후 14일 평균 (주가 수준 변화에 덜 왜곡)
  ATR%(5)       = 5일 TR 평균(원) ÷ 전일 종가
  전일 TR%      = 전일 하루의 TR%
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from backtest.box_breakout_bt import add_period_args, resolve_period
from chart_cache import load_daily
from strategies import box_breakout as bb

PREDICTORS = {
    "atr_pct": "ATR%(14) ← 현재 기준",
    "trp_mean14": "TR% 평균(14)",
    "atr5_pct": "ATR%(5)",
    "trp_prev": "전일 TR%",
}
TARGETS = {"tr_pct": "당일 TR%", "range_pct_today": "장중 변동폭%"}


def build_panel(start: str, end: str, p: dict) -> pd.DataFrame:
    """(매매일, 종목)별 전일 예측 지표 + 당일 실제 변동성. 선정 1단계 통과 종목만."""
    daily = load_daily(pd.Timestamp(start) - pd.Timedelta(days=60), end,
                       columns=["일자", "종목코드", "종목명", "시가", "고가", "저가", "종가", "거래대금(백만)"])
    ind = bb.daily_indicators(daily, p)
    g = ind.groupby("종목코드", sort=False)
    pc = g["종가"].shift(1)
    tr = np.maximum(ind["고가"], pc) - np.minimum(ind["저가"], pc)
    ind["trp"] = tr / pc * 100
    ind["trp_mean14"] = ind.groupby("종목코드")["trp"].transform(lambda x: x.rolling(14).mean())
    ind["atr5_pct"] = tr.groupby(ind["종목코드"]).transform(lambda x: x.rolling(5).mean()) / ind["종가"] * 100
    ind["trp_prev"] = ind["trp"]
    ind["univ"] = bb.universe_mask(ind, p)

    # 전일 값 → 당일 행으로 이동
    cols = list(PREDICTORS) + ["univ"]
    prev = ind.groupby("종목코드", sort=False)[cols].shift(1)
    panel = ind[["일자", "종목코드", "종목명"]].copy()
    panel[cols] = prev
    panel["tr_pct"] = ind["trp"]
    panel["range_pct_today"] = (ind["고가"] - ind["저가"]) / pc * 100
    panel["high_pct"] = (ind["고가"] - pc) / pc * 100  # 당일 고가 등락률 (전일종가 대비)
    panel = panel[(panel["일자"] >= pd.Timestamp(start)) & (panel["일자"] <= pd.Timestamp(end))]
    panel = panel[panel["univ"].fillna(False).astype(bool)].dropna(subset=list(PREDICTORS) + list(TARGETS))
    return panel.reset_index(drop=True)


def daily_spearman(panel: pd.DataFrame, pred: str, target: str) -> pd.Series:
    return panel.groupby("일자").apply(
        lambda d: d[pred].rank().corr(d[target].rank()), include_groups=False)


def deciles(panel: pd.DataFrame, pred: str, target: str) -> pd.DataFrame:
    q = panel.groupby("일자")[pred].transform(lambda x: pd.qcut(x.rank(method="first"), 10, labels=False) + 1)
    t = panel.assign(분위=q).groupby("분위")[target].agg(["mean", "median", "count"])
    t.columns = ["실제 평균%", "실제 중앙값%", "표본수"]
    t.index = [f"{i}분위" + (" (ATR% 최상위)" if i == 10 else " (최하위)" if i == 1 else "") for i in t.index]
    return t


def top_n_stats(panel: pd.DataFrame, pred: str, target: str, n: int) -> dict:
    rows = []
    for _, d in panel.groupby("일자"):
        top = d.nlargest(n, pred)
        act_top = set(d.nlargest(n, target)["종목코드"])
        act_dec = set(d.nlargest(max(len(d) // 10, 1), target)["종목코드"])
        rows.append({"선정 평균": top[target].mean(), "전체 평균": d[target].mean(),
                     "전체 중앙값": d[target].median(),
                     "실제 상위N 적중": len(set(top["종목코드"]) & act_top) / n,
                     "실제 상위10% 적중": top["종목코드"].isin(act_dec).mean(),
                     "선정 중 실제 하위50%": (top[target] < d[target].median()).mean()})
    r = pd.DataFrame(rows).mean()
    return {"선정 종목 실제 평균%": r["선정 평균"], "전체 평균%": r["전체 평균"], "전체 중앙값%": r["전체 중앙값"],
            f"실제 상위{n} 적중률%": r["실제 상위N 적중"] * 100,
            "실제 상위10% 적중률%": r["실제 상위10% 적중"] * 100,
            "실제로는 중앙값 아래%": r["선정 중 실제 하위50%"] * 100}


def analyze(start: str, end: str, p: dict) -> dict:
    panel = build_panel(start, end, p)
    n = p["selection"]["top_n"]
    target = "tr_pct"
    comp = []
    for k, name in PREDICTORS.items():
        sp = daily_spearman(panel, k, target)
        comp.append({"예측 지표": name, "순위상관(평균)": sp.mean(), "상관>0 날%": (sp > 0).mean() * 100,
                     **{kk: vv for kk, vv in top_n_stats(panel, k, target, n).items()
                        if kk in ("선정 종목 실제 평균%", f"실제 상위{n} 적중률%", "실제 상위10% 적중률%")}})
    comp = pd.DataFrame(comp).set_index("예측 지표")
    sp_main = daily_spearman(panel, "atr_pct", target)
    monthly = pd.DataFrame({"순위상관": sp_main}).assign(월=lambda d: d.index.strftime("%Y-%m")).groupby("월").mean()
    return {
        "panel": panel, "n": n, "period": (panel["일자"].min(), panel["일자"].max()),
        "days": panel["일자"].nunique(), "avg_univ": panel.groupby("일자").size().mean(),
        "spearman_tr": sp_main, "spearman_range": daily_spearman(panel, "atr_pct", "range_pct_today"),
        "deciles": deciles(panel, "atr_pct", target),
        "deciles_range": deciles(panel, "atr_pct", "range_pct_today"),
        "top": top_n_stats(panel, "atr_pct", target, n),
        "compare": comp, "monthly": monthly,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="종목 선정 기준 변동성 예측력 검증")
    add_period_args(ap)
    ap.add_argument("--no-report", action="store_true")
    a = ap.parse_args()
    start, end = resolve_period(a)
    p = bb.load_params()
    r = analyze(start, end, p)
    pd.set_option("display.width", 220)
    print(f"기간 {r['period'][0]:%Y-%m-%d} ~ {r['period'][1]:%Y-%m-%d}, {r['days']}거래일, 일평균 {r['avg_univ']:.0f}종목")
    print(f"ATR% vs 당일 TR% 순위상관 평균 {r['spearman_tr'].mean():.3f} (양수인 날 {(r['spearman_tr'] > 0).mean():.0%})")
    print(f"ATR% vs 장중 변동폭% 순위상관 평균 {r['spearman_range'].mean():.3f}")
    print("\n[ATR% 10분위별 당일 TR%]\n" + r["deciles"].round(2).to_string())
    print("\n[상위 20종목]\n" + "\n".join(f"  {k}: {v:.2f}" for k, v in r["top"].items()))
    print("\n[예측 지표 비교]\n" + r["compare"].round(3).to_string())
    print("\n[월별 순위상관]\n" + r["monthly"].round(3).to_string())
    if not a.no_report:
        from analysis.volatility_prediction_html import report
        path = report(r, p)
        print(f"\n리포트: {path}")


if __name__ == "__main__":
    main()
